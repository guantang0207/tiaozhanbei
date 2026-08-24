-- PostgreSQL 15+ migration for deterministic question ordering.
BEGIN;

ALTER TABLE questions ADD COLUMN IF NOT EXISTS position INTEGER NOT NULL DEFAULT 0;

WITH ranked AS (
    SELECT
        id,
        ROW_NUMBER() OVER (PARTITION BY task_id ORDER BY created_at, id) - 1 AS position
    FROM questions
    WHERE parent_question_id IS NULL
)
UPDATE questions AS question
SET position = ranked.position
FROM ranked
WHERE question.id = ranked.id;

UPDATE questions AS variant
SET position = parent.position
FROM questions AS parent
WHERE variant.parent_question_id = parent.id;

CREATE INDEX IF NOT EXISTS ix_questions_task_position
    ON questions(task_id, position);

CREATE TABLE IF NOT EXISTS schema_migrations (
    version VARCHAR(20) PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
INSERT INTO schema_migrations(version) VALUES ('006') ON CONFLICT (version) DO NOTHING;

COMMIT;
