-- PostgreSQL 15+ migration for upload slots, task leases, structured failures and review history.
BEGIN;

ALTER TABLE materials ADD COLUMN IF NOT EXISTS slot INTEGER;
ALTER TABLE submissions ADD COLUMN IF NOT EXISTS counts_for_progress BOOLEAN NOT NULL DEFAULT TRUE;
WITH ranked AS (
    SELECT id, row_number() OVER (PARTITION BY course_id ORDER BY created_at, id) AS slot
    FROM materials
)
UPDATE materials SET slot = ranked.slot FROM ranked WHERE materials.id = ranked.id AND materials.slot IS NULL;
ALTER TABLE materials ALTER COLUMN slot SET NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_material_course_slot ON materials(course_id, slot);

ALTER TABLE algorithm_jobs ADD COLUMN IF NOT EXISTS error_code INTEGER;
ALTER TABLE algorithm_jobs ADD COLUMN IF NOT EXISTS active_dedup_key VARCHAR(200);
ALTER TABLE algorithm_jobs ADD COLUMN IF NOT EXISTS available_at TIMESTAMPTZ;
ALTER TABLE algorithm_jobs ADD COLUMN IF NOT EXISTS lease_expires_at TIMESTAMPTZ;
ALTER TABLE algorithm_jobs ADD COLUMN IF NOT EXISTS heartbeat_at TIMESTAMPTZ;
ALTER TABLE algorithm_jobs ADD COLUMN IF NOT EXISTS worker_id VARCHAR(100);
CREATE UNIQUE INDEX IF NOT EXISTS ix_algorithm_jobs_active_dedup_key
    ON algorithm_jobs(active_dedup_key) WHERE active_dedup_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_algorithm_jobs_available_at ON algorithm_jobs(available_at);
CREATE INDEX IF NOT EXISTS ix_algorithm_jobs_lease_expires_at ON algorithm_jobs(lease_expires_at);
CREATE INDEX IF NOT EXISTS ix_algorithm_jobs_worker_id ON algorithm_jobs(worker_id);

CREATE TABLE IF NOT EXISTS review_records (
    id VARCHAR(36) PRIMARY KEY,
    user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    course_id VARCHAR(36) NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
    question_id VARCHAR(36) NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    wrong_answer_id VARCHAR(36),
    client_attempt_id VARCHAR(100) NOT NULL,
    correct BOOLEAN NOT NULL,
    used_hint BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_review_user_attempt UNIQUE(user_id, client_attempt_id)
);
CREATE INDEX IF NOT EXISTS ix_review_records_user_id ON review_records(user_id);
CREATE INDEX IF NOT EXISTS ix_review_records_course_id ON review_records(course_id);
CREATE INDEX IF NOT EXISTS ix_review_records_question_id ON review_records(question_id);

CREATE TABLE IF NOT EXISTS worker_heartbeats (
    worker_id VARCHAR(100) PRIMARY KEY,
    status VARCHAR(20) NOT NULL DEFAULT 'running',
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_worker_heartbeats_last_seen_at ON worker_heartbeats(last_seen_at);

CREATE TABLE IF NOT EXISTS schema_migrations (
    version VARCHAR(20) PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
INSERT INTO schema_migrations(version) VALUES ('004') ON CONFLICT (version) DO NOTHING;

COMMIT;
