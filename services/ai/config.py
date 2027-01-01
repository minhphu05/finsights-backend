from __future__ import annotations

import os
from dataclasses import dataclass
from urllib.parse import urlparse


def _bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.casefold() in {"1", "true", "yes", "on"}


def _int(name: str, default: int, minimum: int, maximum: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}")
    return value


@dataclass(frozen=True)
class Settings:
    llm_base_url: str
    llm_model: str
    llm_api_key: str
    jwt_signing_key: str
    jwt_issuer: str
    mysql_host: str
    mysql_port: int
    mysql_database: str
    mysql_user: str
    mysql_password: str
    mysql_tls_ca_file: str
    mysql_tls_verify_identity: bool
    mysql_pool_size: int
    market_service_addr: str
    user_service_addr: str
    oracle_dsn: str
    oracle_user: str
    oracle_password: str
    oracle_wallet_dir: str
    oracle_wallet_password: str
    rag_enabled: bool
    vector_dimensions: int
    voyage_api_url: str
    voyage_api_key: str
    voyage_model: str
    max_history_messages: int
    max_tool_rounds: int
    max_tool_calls: int
    max_output_tokens: int
    max_requests_per_minute: int
    max_concurrent_turns: int
    llm_timeout_seconds: int
    turn_timeout_seconds: int

    @classmethod
    def from_env(cls) -> "Settings":
        base_url = os.getenv("AI_LLM_BASE_URL", "https://api.deepseek.com").rstrip("/")
        parsed = urlparse(base_url)
        if parsed.scheme not in {"https", "http"} or not parsed.netloc:
            raise ValueError("AI_LLM_BASE_URL must be an absolute HTTP(S) URL")
        vector_dimensions = _int("AI_VECTOR_DIMENSIONS", 1024, 1, 65535)
        if vector_dimensions != 1024:
            raise ValueError("AI_VECTOR_DIMENSIONS must match services/ai/sql/001_oracle_knowledge_chunks.sql (1024)")
        return cls(
            llm_base_url=base_url,
            llm_model=os.getenv("AI_LLM_MODEL", "deepseek-flash").strip(),
            llm_api_key=os.getenv("AI_LLM_API_KEY", "").strip(),
            jwt_signing_key=os.getenv("JWT_SIGNING_KEY", ""),
            jwt_issuer=os.getenv("JWT_ISSUER", "finsights-auth"),
            mysql_host=os.getenv("AI_MYSQL_HOST", "").strip(),
            mysql_port=_int("AI_MYSQL_PORT", 3306, 1, 65535),
            mysql_database=os.getenv("AI_MYSQL_DATABASE", "finsights_ai").strip(),
            mysql_user=os.getenv("AI_MYSQL_USER", "finsights_ai_app").strip(),
            mysql_password=os.getenv("AI_MYSQL_PASSWORD", ""),
            mysql_tls_ca_file=os.getenv("AI_MYSQL_TLS_CA_FILE", ""),
            mysql_tls_verify_identity=_bool("AI_MYSQL_TLS_VERIFY_IDENTITY", True),
            mysql_pool_size=_int("AI_MYSQL_POOL_SIZE", 2, 1, 5),
            market_service_addr=os.getenv("AI_MARKET_SERVICE_ADDR", "market-service:9093"),
            user_service_addr=os.getenv("AI_USER_SERVICE_ADDR", "user-service:9092"),
            oracle_dsn=os.getenv("AI_ORACLE_DSN", "").strip(),
            oracle_user=os.getenv("AI_ORACLE_USER", "").strip(),
            oracle_password=os.getenv("AI_ORACLE_PASSWORD", ""),
            oracle_wallet_dir=os.getenv("AI_ORACLE_WALLET_DIR", "").strip(),
            oracle_wallet_password=os.getenv("AI_ORACLE_WALLET_PASSWORD", ""),
            rag_enabled=_bool("AI_RAG_ENABLED"),
            vector_dimensions=vector_dimensions,
            voyage_api_url=os.getenv("AI_VOYAGE_API_URL", "https://api.voyageai.com/v1/embeddings").strip(),
            voyage_api_key=os.getenv("VOYAGE_API_KEY", "").strip(),
            voyage_model=os.getenv("AI_VOYAGE_MODEL", "voyage-4-lite").strip(),
            max_history_messages=_int("AI_MAX_HISTORY_MESSAGES", 12, 2, 40),
            max_tool_rounds=_int("AI_MAX_TOOL_ROUNDS", 3, 1, 5),
            max_tool_calls=_int("AI_MAX_TOOL_CALLS", 5, 1, 10),
            max_output_tokens=_int("AI_MAX_OUTPUT_TOKENS", 700, 64, 2048),
            max_requests_per_minute=_int("AI_MAX_REQUESTS_PER_MINUTE", 10, 1, 120),
            max_concurrent_turns=_int("AI_MAX_CONCURRENT_TURNS", 2, 1, 10),
            llm_timeout_seconds=_int("AI_LLM_TIMEOUT_SECONDS", 20, 5, 60),
            turn_timeout_seconds=_int("AI_TURN_TIMEOUT_SECONDS", 50, 10, 90),
        )

    @property
    def llm_ready(self) -> bool:
        return bool(self.llm_api_key and self.llm_model)

    @property
    def mysql_ready(self) -> bool:
        return bool(
            self.mysql_host
            and self.mysql_password
            and self.mysql_tls_ca_file
            and os.path.isfile(self.mysql_tls_ca_file)
        )

    @property
    def oracle_ready(self) -> bool:
        return bool(
            self.rag_enabled
            and self.oracle_dsn
            and self.oracle_user
            and self.oracle_password
            and self.oracle_wallet_dir
            and os.path.isdir(self.oracle_wallet_dir)
            and self.voyage_api_key
        )
