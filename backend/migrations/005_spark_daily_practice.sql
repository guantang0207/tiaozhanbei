-- PostgreSQL 15+ migration for scheduled daily practice and submission outcomes.
BEGIN;

ALTER TABLE tasks ADD COLUMN IF NOT EXISTS planned_for DATE;
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS round INTEGER NOT NULL DEFAULT 1;
UPDATE tasks SET planned_for = created_at::date WHERE planned_for IS NULL;
UPDATE tasks SET round = 1 WHERE round IS NULL;
ALTER TABLE tasks ALTER COLUMN planned_for SET DEFAULT CURRENT_DATE;
ALTER TABLE tasks ALTER COLUMN planned_for SET NOT NULL;
ALTER TABLE tasks ALTER COLUMN round SET DEFAULT 1;
ALTER TABLE tasks ALTER COLUMN round SET NOT NULL;
CREATE INDEX IF NOT EXISTS ix_tasks_course_planned_for
    ON tasks(course_id, planned_for);

ALTER TABLE submissions ADD COLUMN IF NOT EXISTS used_hint BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE submissions ADD COLUMN IF NOT EXISTS action VARCHAR(20) NOT NULL DEFAULT 'submit';
UPDATE submissions SET used_hint = FALSE WHERE used_hint IS NULL;
UPDATE submissions SET action = 'submit' WHERE action IS NULL;
ALTER TABLE submissions ALTER COLUMN used_hint SET DEFAULT FALSE;
ALTER TABLE submissions ALTER COLUMN used_hint SET NOT NULL;
ALTER TABLE submissions ALTER COLUMN action SET DEFAULT 'submit';
ALTER TABLE submissions ALTER COLUMN action SET NOT NULL;

CREATE TABLE IF NOT EXISTS schema_migrations (
    version VARCHAR(20) PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
INSERT INTO schema_migrations(version) VALUES ('005') ON CONFLICT (version) DO NOTHING;

COMMIT;
