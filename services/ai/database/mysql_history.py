from __future__ import annotations

import uuid
from datetime import datetime, timezone
from threading import Lock
from typing import Any

from mysql.connector.pooling import MySQLConnectionPool

from ..config import Settings


def _utc_millis(value: datetime | None) -> int:
    if value is None:
        return 0
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return int(value.astimezone(timezone.utc).timestamp() * 1000)


class ChatHistoryStore:
    """Node 1 chat persistence; SQL is scoped by the authenticated account ID."""

    def __init__(self, settings: Settings):
        self._settings = settings
        self._pool: MySQLConnectionPool | None = None
        self._pool_lock = Lock()

    @property
    def ready(self) -> bool:
        return self._settings.mysql_ready

    def close(self) -> None:
        # Connector/Python pools close their connections when returned. The pool has
        # no public close method; the process exit closes its remaining sockets.
        self._pool = None

    def ping(self) -> bool:
        connection = self._connection()
        try:
            cursor = connection.cursor()
            cursor.execute("SELECT 1")
            healthy = cursor.fetchone()[0] == 1
            cursor.close()
            return healthy
        finally:
            connection.close()

    def _connection(self):
        if self._pool is None:
            with self._pool_lock:
                if self._pool is None:
                    if not self._settings.mysql_ready:
                        raise RuntimeError("AI chat history database is not configured")
                    settings = self._settings
                    self._pool = MySQLConnectionPool(
                        pool_name="finsights_ai_history",
                        pool_size=settings.mysql_pool_size,
                        host=settings.mysql_host,
                        port=settings.mysql_port,
                        database=settings.mysql_database,
                        user=settings.mysql_user,
                        password=settings.mysql_password,
                        connection_timeout=5,
                        autocommit=False,
                        ssl_ca=settings.mysql_tls_ca_file,
                        ssl_verify_cert=True,
                        ssl_verify_identity=settings.mysql_tls_verify_identity,
                    )
        if self._pool is None:
            raise RuntimeError("AI chat history database is not configured")
        return self._pool.get_connection()

    def start_turn(self, user_id: str, session_id: str | None, message: str,
                   history_limit: int) -> tuple[str, list[dict[str, str]]]:
        connection = self._connection()
        try:
            cursor = connection.cursor(dictionary=True)
            if session_id:
                cursor.execute(
                    "SELECT id FROM chat_sessions WHERE session_uid=%s AND user_uid=%s AND session_status='active' LIMIT 1",
                    (session_id, user_id),
                )
                session = cursor.fetchone()
                if not session:
                    raise LookupError("chat session not found")
                session_pk = int(session["id"])
                resolved_session_id = session_id
            else:
                resolved_session_id = str(uuid.uuid4())
                title = " ".join(message.split())[:240]
                cursor.execute(
                    "INSERT INTO chat_sessions (session_uid,user_uid,title,session_status,created_at,updated_at) "
                    "VALUES (%s,%s,%s,'active',UTC_TIMESTAMP(3),UTC_TIMESTAMP(3))",
                    (resolved_session_id, user_id, title),
                )
                session_pk = int(cursor.lastrowid)
            cursor.execute(
                "INSERT INTO chat_messages (message_uid,session_id,speaker,message_text,message_status,created_at) "
                "VALUES (%s,%s,'user',%s,'complete',UTC_TIMESTAMP(3))",
                (str(uuid.uuid4()), session_pk, message),
            )
            connection.commit()
            cursor.execute(
                "SELECT speaker,message_text FROM ("
                "SELECT id,speaker,message_text,created_at FROM chat_messages WHERE session_id=%s "
                "ORDER BY created_at DESC,id DESC LIMIT %s"
                ") recent ORDER BY created_at ASC,id ASC",
                (session_pk, history_limit),
            )
            messages = [{"role": row["speaker"], "content": row["message_text"]} for row in cursor.fetchall()]
            cursor.close()
            return resolved_session_id, messages
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def save_assistant(self, user_id: str, session_id: str, message: str, model_name: str,
                       prompt_tokens: int | None, completion_tokens: int | None) -> None:
        connection = self._connection()
        try:
            cursor = connection.cursor()
            cursor.execute(
                "SELECT id FROM chat_sessions WHERE session_uid=%s AND user_uid=%s AND session_status='active' LIMIT 1",
                (session_id, user_id),
            )
            row = cursor.fetchone()
            if not row:
                raise LookupError("chat session not found")
            session_pk = int(row[0])
            cursor.execute(
                "INSERT INTO chat_messages (message_uid,session_id,speaker,message_text,message_status,model_name,"
                "prompt_tokens,completion_tokens,created_at) VALUES (%s,%s,'assistant',%s,'complete',%s,%s,%s,UTC_TIMESTAMP(3))",
                (str(uuid.uuid4()), session_pk, message, model_name[:120], prompt_tokens, completion_tokens),
            )
            cursor.execute(
                "UPDATE chat_sessions SET model_provider=%s,updated_at=UTC_TIMESTAMP(3) WHERE id=%s AND user_uid=%s",
                (model_name.split("-", 1)[0][:48], session_pk, user_id),
            )
            connection.commit()
            cursor.close()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def save_failure(self, user_id: str, session_id: str, error_code: str) -> None:
        connection = self._connection()
        try:
            cursor = connection.cursor()
            cursor.execute(
                "SELECT id FROM chat_sessions WHERE session_uid=%s AND user_uid=%s AND session_status='active' LIMIT 1",
                (session_id, user_id),
            )
            row = cursor.fetchone()
            if row:
                cursor.execute(
                    "INSERT INTO chat_messages (message_uid,session_id,speaker,message_text,message_status,error_code,created_at) "
                    "VALUES (%s,%s,'assistant','This reply could not be completed.','failed',%s,UTC_TIMESTAMP(3))",
                    (str(uuid.uuid4()), int(row[0]), error_code[:64]),
                )
                cursor.execute(
                    "UPDATE chat_sessions SET updated_at=UTC_TIMESTAMP(3) WHERE id=%s AND user_uid=%s",
                    (int(row[0]), user_id),
                )
            connection.commit()
            cursor.close()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def list_sessions(self, user_id: str, limit: int, offset: int) -> list[dict[str, Any]]:
        connection = self._connection()
        try:
            cursor = connection.cursor(dictionary=True)
            cursor.execute(
                "SELECT session_uid,title,model_provider,updated_at FROM chat_sessions "
                "WHERE user_uid=%s AND session_status='active' ORDER BY updated_at DESC LIMIT %s OFFSET %s",
                (user_id, limit, offset),
            )
            result = [
                {"session_id": row["session_uid"], "title": row["title"] or "New chat",
                 "model_provider": row["model_provider"], "updated_at_unix_ms": _utc_millis(row["updated_at"])}
                for row in cursor.fetchall()
            ]
            cursor.close()
            return result
        finally:
            connection.close()

    def get_messages(self, user_id: str, session_id: str, limit: int) -> list[dict[str, Any]]:
        connection = self._connection()
        try:
            cursor = connection.cursor(dictionary=True)
            cursor.execute(
                "SELECT id FROM chat_sessions WHERE session_uid=%s AND user_uid=%s AND session_status='active' LIMIT 1",
                (session_id, user_id),
            )
            session = cursor.fetchone()
            if not session:
                raise LookupError("chat session not found")
            cursor.execute(
                "SELECT message_uid,speaker,message_text,message_status,model_name,created_at FROM ("
                "SELECT id,message_uid,speaker,message_text,message_status,model_name,created_at "
                "FROM chat_messages WHERE session_id=%s ORDER BY created_at DESC,id DESC LIMIT %s"
                ") recent ORDER BY created_at ASC,id ASC",
                (int(session["id"]), limit),
            )
            result = [
                {"message_id": row["message_uid"], "role": row["speaker"], "text": row["message_text"],
                 "status": row["message_status"], "model": row["model_name"],
                 "created_at_unix_ms": _utc_millis(row["created_at"])}
                for row in cursor.fetchall()
            ]
            cursor.close()
            return result
        finally:
            connection.close()

    def close_session(self, user_id: str, session_id: str) -> bool:
        connection = self._connection()
        try:
            cursor = connection.cursor()
            cursor.execute(
                "UPDATE chat_sessions SET session_status='closed',closed_at=UTC_TIMESTAMP(3),updated_at=UTC_TIMESTAMP(3) "
                "WHERE session_uid=%s AND user_uid=%s AND session_status='active'",
                (session_id, user_id),
            )
            changed = cursor.rowcount > 0
            connection.commit()
            cursor.close()
            return changed
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
