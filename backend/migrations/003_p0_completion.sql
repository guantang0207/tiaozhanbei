-- PostgreSQL 15+ migration for the complete asynchronous pipeline and write idempotency.
BEGIN;

ALTER TABLE tasks ADD COLUMN IF NOT EXISTS algorithm_key VARCHAR(150);
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS source_job_id VARCHAR(36);
CREATE INDEX IF NOT EXISTS ix_tasks_source_job_id ON tasks (source_job_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_task_course_algorithm_key
    ON tasks (course_id, algorithm_key) WHERE algorithm_key IS NOT NULL;

ALTER TABLE questions ADD COLUMN IF NOT EXISTS algorithm_key VARCHAR(150);
ALTER TABLE questions ADD COLUMN IF NOT EXISTS source_job_id VARCHAR(36);
CREATE UNIQUE INDEX IF NOT EXISTS uq_question_course_algorithm_key
    ON questions (course_id, algorithm_key) WHERE algorithm_key IS NOT NULL;

ALTER TABLE submissions ADD COLUMN IF NOT EXISTS client_attempt_id VARCHAR(100);
CREATE UNIQUE INDEX IF NOT EXISTS uq_submission_attempt
    ON submissions (user_id, question_id, client_attempt_id)
    WHERE client_attempt_id IS NOT NULL;

ALTER TABLE study_plans ADD COLUMN IF NOT EXISTS source_job_id VARCHAR(36);
CREATE UNIQUE INDEX IF NOT EXISTS uq_study_plan_source_job
    ON study_plans (source_job_id) WHERE source_job_id IS NOT NULL;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_tasks_source_job') THEN
        ALTER TABLE tasks ADD CONSTRAINT fk_tasks_source_job
            FOREIGN KEY (source_job_id) REFERENCES algorithm_jobs(id) ON DELETE SET NULL;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_study_plans_source_job') THEN
        ALTER TABLE study_plans ADD CONSTRAINT fk_study_plans_source_job
            FOREIGN KEY (source_job_id) REFERENCES algorithm_jobs(id) ON DELETE SET NULL;
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS idempotency_records (
    id VARCHAR(36) PRIMARY KEY,
    user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    scope VARCHAR(160) NOT NULL,
    key VARCHAR(100) NOT NULL,
    request_hash VARCHAR(64) NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'processing',
    response_payload JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_idempotency_user_scope_key UNIQUE (user_id, scope, key)
);
CREATE INDEX IF NOT EXISTS ix_idempotency_records_user_id
    ON idempotency_records (user_id);

-- Snapshot only the exact fixed seed created by the old seed_course_content().
-- The temporary table prevents later deletes from broadening from a fake
-- question to every task belonging to the same course.
CREATE TEMP TABLE p0_legacy_seed_questions ON COMMIT DROP AS
SELECT id, course_id, task_id
FROM questions
WHERE question LIKE '关于“%”基础学习，第 % 题：哪种描述更合理？'
  AND explanation = '理解并能解释核心概念，是进入后续练习的基础。正式题目将在知识提取算法接入后生成。'
  AND source_job_id IS NULL;

DELETE FROM submissions
WHERE question_id IN (SELECT id FROM p0_legacy_seed_questions);
DELETE FROM wrong_answers
WHERE question_id IN (SELECT id FROM p0_legacy_seed_questions);

DELETE FROM knowledge_points AS point
USING courses AS course
WHERE point.course_id = course.id
  AND point.course_id IN (SELECT course_id FROM p0_legacy_seed_questions)
  AND point.name = course.name || '基础'
  AND point.algorithm_key IS NULL
  AND point.source_job_id IS NULL;

DELETE FROM tasks
WHERE course_id IN (SELECT course_id FROM p0_legacy_seed_questions)
  AND algorithm_key IS NULL
  AND source_job_id IS NULL
  AND (
      (position = 0 AND chapter = '第1章·基础概念') OR
      (position = 1 AND chapter = '第2章·核心原理') OR
      (position = 2 AND chapter = '第3章·实践应用') OR
      (position = 3 AND chapter = '第4章·综合提升')
  );

DELETE FROM questions
WHERE id IN (SELECT id FROM p0_legacy_seed_questions);

COMMIT;
