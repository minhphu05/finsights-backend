-- Oracle AI Database 23ai / Autonomous Database. Run once as the AI schema owner.
-- Keep the initial table small and use exact cosine scans. Add a vector index only
-- after measuring query latency and corpus size on the selected Autonomous workload.
CREATE TABLE ai_knowledge_chunks (
    chunk_id       VARCHAR2(36) PRIMARY KEY,
    source_type    VARCHAR2(32) NOT NULL,
    source_id      VARCHAR2(240) NOT NULL,
    title          VARCHAR2(500) NOT NULL,
    source_url     VARCHAR2(2000) NOT NULL,
    published_at   TIMESTAMP WITH TIME ZONE,
    chunk_number   NUMBER(8) NOT NULL,
    content_hash   CHAR(64) NOT NULL,
    chunk_text     CLOB NOT NULL,
    embedding      VECTOR(1024, FLOAT32) NOT NULL,
    metadata_json  CLOB CHECK (metadata_json IS JSON),
    is_active      NUMBER(1) DEFAULT 1 NOT NULL CHECK (is_active IN (0, 1)),
    created_at     TIMESTAMP WITH TIME ZONE DEFAULT SYSTIMESTAMP NOT NULL,
    updated_at     TIMESTAMP WITH TIME ZONE DEFAULT SYSTIMESTAMP NOT NULL,
    CONSTRAINT ai_knowledge_chunks_source_uq UNIQUE (source_type, source_id, chunk_number)
);

CREATE INDEX ai_knowledge_source_ix
    ON ai_knowledge_chunks (source_type, published_at, is_active);
