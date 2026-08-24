-- PostgreSQL 15+ migration for the upload -> split -> knowledge -> question pipeline.
-- Back up the database before applying. Run once in a transaction.

BEGIN;

ALTER TABLE materials ADD COLUMN IF NOT EXISTS checksum_sha256 VARCHAR(64);
ALTER TABLE materials ADD COLUMN IF NOT EXISTS page_count INTEGER;
ALTER TABLE materials ADD COLUMN IF NOT EXISTS failure_reason TEXT;
ALTER TABLE materials ADD COLUMN IF NOT EXISTS processed_at TIMESTAMPTZ;
UPDATE materials
SET checksum_sha256 = lpad(md5(id), 64, '0')
WHERE checksum_sha256 IS NULL;
ALTER TABLE materials ALTER COLUMN checksum_sha256 SET NOT NULL;
CREATE INDEX IF NOT EXISTS ix_materials_checksum_sha256 ON materials (checksum_sha256);

ALTER TABLE algorithm_jobs ADD COLUMN IF NOT EXISTS stage VARCHAR(40) NOT NULL DEFAULT 'queued';
ALTER TABLE algorithm_jobs ADD COLUMN IF NOT EXISTS progress INTEGER NOT NULL DEFAULT 0;
ALTER TABLE algorithm_jobs ADD COLUMN IF NOT EXISTS attempt_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE algorithm_jobs ADD COLUMN IF NOT EXISTS max_attempts INTEGER NOT NULL DEFAULT 3;
ALTER TABLE algorithm_jobs ADD COLUMN IF NOT EXISTS schema_version VARCHAR(20) NOT NULL DEFAULT '1.0';
ALTER TABLE algorithm_jobs ADD COLUMN IF NOT EXISTS started_at TIMESTAMPTZ;
ALTER TABLE algorithm_jobs ADD COLUMN IF NOT EXISTS finished_at TIMESTAMPTZ;

ALTER TABLE knowledge_points ADD COLUMN IF NOT EXISTS algorithm_key VARCHAR(150);
ALTER TABLE knowledge_points ADD COLUMN IF NOT EXISTS level INTEGER NOT NULL DEFAULT 0;
ALTER TABLE knowledge_points ADD COLUMN IF NOT EXISTS importance DOUBLE PRECISION NOT NULL DEFAULT 0.5;
ALTER TABLE knowledge_points ADD COLUMN IF NOT EXISTS difficulty INTEGER NOT NULL DEFAULT 1;
ALTER TABLE knowledge_points ADD COLUMN IF NOT EXISTS tags JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE knowledge_points ADD COLUMN IF NOT EXISTS version INTEGER NOT NULL DEFAULT 1;
ALTER TABLE knowledge_points ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE knowledge_points ADD COLUMN IF NOT EXISTS source_job_id VARCHAR(36);
CREATE INDEX IF NOT EXISTS ix_knowledge_points_is_active ON knowledge_points (is_active);
CREATE INDEX IF NOT EXISTS ix_knowledge_points_source_job_id ON knowledge_points (source_job_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_point_course_algorithm_key
    ON knowledge_points (course_id, algorithm_key)
    WHERE algorithm_key IS NOT NULL;

ALTER TABLE questions ADD COLUMN IF NOT EXISTS difficulty INTEGER NOT NULL DEFAULT 1;
ALTER TABLE questions ADD COLUMN IF NOT EXISTS estimated_seconds INTEGER;
ALTER TABLE questions ADD COLUMN IF NOT EXISTS algorithm_key VARCHAR(150);
ALTER TABLE questions ADD COLUMN IF NOT EXISTS variant_strategy VARCHAR(40);
ALTER TABLE questions ADD COLUMN IF NOT EXISTS source_job_id VARCHAR(36);
CREATE INDEX IF NOT EXISTS ix_questions_source_job_id ON questions (source_job_id);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_points_source_job') THEN
        ALTER TABLE knowledge_points ADD CONSTRAINT fk_points_source_job
            FOREIGN KEY (source_job_id) REFERENCES algorithm_jobs(id) ON DELETE SET NULL;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_questions_source_job') THEN
        ALTER TABLE questions ADD CONSTRAINT fk_questions_source_job
            FOREIGN KEY (source_job_id) REFERENCES algorithm_jobs(id) ON DELETE SET NULL;
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS source_chunks (
    id VARCHAR(36) PRIMARY KEY,
    job_id VARCHAR(36) REFERENCES algorithm_jobs(id) ON DELETE SET NULL,
    course_id VARCHAR(36) NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
    material_id VARCHAR(36) NOT NULL REFERENCES materials(id) ON DELETE CASCADE,
    external_key VARCHAR(150) NOT NULL,
    position INTEGER NOT NULL,
    content TEXT NOT NULL,
    page_start INTEGER,
    page_end INTEGER,
    heading_path JSONB NOT NULL DEFAULT '[]'::jsonb,
    char_count INTEGER NOT NULL,
    token_count INTEGER,
    content_hash VARCHAR(80),
    language VARCHAR(20) NOT NULL DEFAULT 'zh-CN',
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_chunk_job_external_key UNIQUE (job_id, external_key),
    CONSTRAINT ck_chunk_page_range CHECK (
        page_start IS NULL OR page_end IS NULL OR page_end >= page_start
    ),
    CONSTRAINT ck_chunk_position CHECK (position >= 0),
    CONSTRAINT ck_chunk_char_count CHECK (char_count > 0)
);
CREATE INDEX IF NOT EXISTS ix_source_chunks_job_id ON source_chunks (job_id);
CREATE INDEX IF NOT EXISTS ix_source_chunks_course_id ON source_chunks (course_id);
CREATE INDEX IF NOT EXISTS ix_source_chunks_material_id ON source_chunks (material_id);
CREATE INDEX IF NOT EXISTS ix_source_chunks_content_hash ON source_chunks (content_hash);
CREATE INDEX IF NOT EXISTS ix_source_chunks_is_active ON source_chunks (is_active);

CREATE TABLE IF NOT EXISTS knowledge_point_chunks (
    knowledge_point_id VARCHAR(36) NOT NULL REFERENCES knowledge_points(id) ON DELETE CASCADE,
    chunk_id VARCHAR(36) NOT NULL REFERENCES source_chunks(id) ON DELETE CASCADE,
    relevance DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    PRIMARY KEY (knowledge_point_id, chunk_id),
    CONSTRAINT ck_point_chunk_relevance CHECK (relevance >= 0 AND relevance <= 1)
);

CREATE TABLE IF NOT EXISTS knowledge_point_relations (
    id VARCHAR(36) PRIMARY KEY,
    course_id VARCHAR(36) NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
    source_id VARCHAR(36) NOT NULL REFERENCES knowledge_points(id) ON DELETE CASCADE,
    target_id VARCHAR(36) NOT NULL REFERENCES knowledge_points(id) ON DELETE CASCADE,
    type VARCHAR(40) NOT NULL,
    weight DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    description TEXT,
    source_job_id VARCHAR(36) REFERENCES algorithm_jobs(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_point_relation UNIQUE (source_id, target_id, type),
    CONSTRAINT ck_relation_not_self CHECK (source_id <> target_id),
    CONSTRAINT ck_relation_weight CHECK (weight >= 0 AND weight <= 1)
);
CREATE INDEX IF NOT EXISTS ix_point_relations_course_id ON knowledge_point_relations (course_id);
CREATE INDEX IF NOT EXISTS ix_point_relations_source_id ON knowledge_point_relations (source_id);
CREATE INDEX IF NOT EXISTS ix_point_relations_target_id ON knowledge_point_relations (target_id);

CREATE TABLE IF NOT EXISTS question_knowledge_points (
    question_id VARCHAR(36) NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    knowledge_point_id VARCHAR(36) NOT NULL REFERENCES knowledge_points(id) ON DELETE CASCADE,
    is_primary BOOLEAN NOT NULL DEFAULT FALSE,
    weight DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    PRIMARY KEY (question_id, knowledge_point_id),
    CONSTRAINT ck_question_point_weight CHECK (weight >= 0 AND weight <= 1)
);

CREATE TABLE IF NOT EXISTS question_source_chunks (
    question_id VARCHAR(36) NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    chunk_id VARCHAR(36) NOT NULL REFERENCES source_chunks(id) ON DELETE CASCADE,
    PRIMARY KEY (question_id, chunk_id)
);

COMMIT;
