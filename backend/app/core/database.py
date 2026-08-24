from collections.abc import Generator
from contextlib import nullcontext

from sqlalchemy import Date, create_engine, inspect, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings


class Base(DeclarativeBase):
    pass


settings = get_settings()
connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
engine = create_engine(settings.database_url, pool_pre_ping=True, connect_args=connect_args)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)


def initialize_database() -> None:
    if not settings.auto_create_tables:
        return
    upgrade_local_sqlite_schema()
    Base.metadata.create_all(bind=engine)
    if not current_schema_exists(engine):
        raise RuntimeError("database schema is missing required 007 fields")
    record_schema_version("007")


def current_schema_exists(bind: Connection | Engine) -> bool:
    inspector = inspect(bind)
    if (
        not inspector.has_table("login_failures")
        or not inspector.has_table("tasks")
        or not inspector.has_table("submissions")
        or not inspector.has_table("questions")
    ):
        return False
    task_columns = {
        column["name"]: column for column in inspector.get_columns("tasks")
    }
    submission_columns = {
        column["name"]: column
        for column in inspector.get_columns("submissions")
    }
    question_columns = {
        column["name"]: column for column in inspector.get_columns("questions")
    }
    task_indexes = {
        (index["name"], tuple(index["column_names"]))
        for index in inspector.get_indexes("tasks")
    }
    question_indexes = {
        (index["name"], tuple(index["column_names"]))
        for index in inspector.get_indexes("questions")
    }
    required_columns = (
        task_columns.get("planned_for"),
        task_columns.get("round"),
        submission_columns.get("used_hint"),
        submission_columns.get("action"),
        question_columns.get("position"),
    )
    planned_index = (
        "ix_tasks_course_planned_for",
        ("course_id", "planned_for"),
    )
    question_position_index = (
        "ix_questions_task_position",
        ("task_id", "position"),
    )
    return all(
        column is not None
        and column["nullable"] is False
        and column["default"] is not None
        for column in required_columns
    ) and planned_index in task_indexes and question_position_index in question_indexes


def record_schema_version(version: str) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "version VARCHAR(20) PRIMARY KEY, "
                "applied_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP)"
            )
        )
        if engine.dialect.name == "sqlite":
            connection.execute(
                text("INSERT OR IGNORE INTO schema_migrations(version) VALUES (:version)"),
                {"version": version},
            )
        else:
            connection.execute(
                text(
                    "INSERT INTO schema_migrations(version) VALUES (:version) "
                    "ON CONFLICT (version) DO NOTHING"
                ),
                {"version": version},
            )


def _ensure_sqlite_planned_for(connection: Connection) -> None:
    columns = {
        column["name"]: column for column in inspect(connection).get_columns("tasks")
    }
    if "planned_for" not in columns:
        connection.execute(text("ALTER TABLE tasks ADD COLUMN planned_for DATE"))
        connection.execute(text("UPDATE tasks SET planned_for = date(created_at)"))
        columns = {
            column["name"]: column
            for column in inspect(connection).get_columns("tasks")
        }
    else:
        connection.execute(
            text(
                "UPDATE tasks SET planned_for = date(created_at) "
                "WHERE planned_for IS NULL"
            )
        )

    default = str(columns["planned_for"].get("default") or "").strip("() ").upper()
    if columns["planned_for"]["nullable"] or default != "CURRENT_DATE":
        from alembic.migration import MigrationContext
        from alembic.operations import Operations

        operations = Operations(MigrationContext.configure(connection))
        with operations.batch_alter_table("tasks", recreate="always") as batch:
            batch.alter_column(
                "planned_for",
                existing_type=Date(),
                nullable=False,
                server_default=text("CURRENT_DATE"),
            )


def upgrade_local_sqlite_schema(
    bind_connection: Connection | None = None,
    *,
    include_daily_practice: bool = True,
    include_question_position: bool = True,
) -> None:
    """Bring an existing zero-config database up to the current development schema."""

    bind = bind_connection if bind_connection is not None else engine
    if bind.dialect.name != "sqlite":
        return
    inspector = inspect(bind)
    additions = {
        "users": {
            "email": "VARCHAR(320)",
            "password_hash": "TEXT",
        },
        "materials": {
            "checksum_sha256": "VARCHAR(64) NOT NULL DEFAULT ''",
            "page_count": "INTEGER",
            "failure_reason": "TEXT",
            "processed_at": "DATETIME",
            "slot": "INTEGER",
        },
        "knowledge_points": {
            "algorithm_key": "VARCHAR(150)",
            "level": "INTEGER NOT NULL DEFAULT 0",
            "importance": "FLOAT NOT NULL DEFAULT 0.5",
            "difficulty": "INTEGER NOT NULL DEFAULT 1",
            "tags": "JSON NOT NULL DEFAULT '[]'",
            "version": "INTEGER NOT NULL DEFAULT 1",
            "is_active": "BOOLEAN NOT NULL DEFAULT 1",
            "source_job_id": "VARCHAR(36)",
        },
        "questions": {
            "difficulty": "INTEGER NOT NULL DEFAULT 1",
            "estimated_seconds": "INTEGER",
            "algorithm_key": "VARCHAR(150)",
            "variant_strategy": "VARCHAR(40)",
            "source_job_id": "VARCHAR(36)",
        },
        "tasks": {
            "algorithm_key": "VARCHAR(150)",
            "source_job_id": "VARCHAR(36)",
        },
        "submissions": {
            "client_attempt_id": "VARCHAR(100)",
            "counts_for_progress": "BOOLEAN NOT NULL DEFAULT 1",
        },
        "study_plans": {
            "source_job_id": "VARCHAR(36)",
        },
        "algorithm_jobs": {
            "stage": "VARCHAR(40) NOT NULL DEFAULT 'queued'",
            "progress": "INTEGER NOT NULL DEFAULT 0",
            "attempt_count": "INTEGER NOT NULL DEFAULT 0",
            "max_attempts": "INTEGER NOT NULL DEFAULT 3",
            "schema_version": "VARCHAR(20) NOT NULL DEFAULT '1.0'",
            "started_at": "DATETIME",
            "finished_at": "DATETIME",
            "error_code": "INTEGER",
            "active_dedup_key": "VARCHAR(200)",
            "available_at": "DATETIME",
            "lease_expires_at": "DATETIME",
            "heartbeat_at": "DATETIME",
            "worker_id": "VARCHAR(100)",
        },
    }
    if include_daily_practice:
        additions["tasks"]["round"] = "INTEGER NOT NULL DEFAULT 1"
        additions["submissions"].update(
            {
                "used_hint": "BOOLEAN NOT NULL DEFAULT 0",
                "action": "VARCHAR(20) NOT NULL DEFAULT 'submit'",
            }
        )
    if include_question_position:
        additions["questions"]["position"] = "INTEGER NOT NULL DEFAULT 0"
    question_position_added = False
    transaction = nullcontext(bind_connection) if bind_connection is not None else engine.begin()
    with transaction as connection:
        for table_name, table_additions in additions.items():
            if not inspector.has_table(table_name):
                continue
            existing = {column["name"] for column in inspector.get_columns(table_name)}
            for column_name, definition in table_additions.items():
                if column_name not in existing:
                    connection.execute(
                        text(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {definition}")
                    )
                    if table_name == "questions" and column_name == "position":
                        question_position_added = True

        if include_daily_practice and inspector.has_table("tasks"):
            _ensure_sqlite_planned_for(connection)

        if question_position_added:
            connection.execute(
                text(
                    "WITH ranked AS ("
                    "SELECT id, ROW_NUMBER() OVER ("
                    "PARTITION BY task_id ORDER BY created_at, id) - 1 AS position "
                    "FROM questions WHERE parent_question_id IS NULL"
                    ") UPDATE questions SET position = ("
                    "SELECT ranked.position FROM ranked WHERE ranked.id = questions.id"
                    ") WHERE id IN (SELECT id FROM ranked)"
                )
            )
            connection.execute(
                text(
                    "UPDATE questions AS variant SET position = COALESCE(("
                    "SELECT parent.position FROM questions AS parent "
                    "WHERE parent.id = variant.parent_question_id"
                    "), 0) WHERE variant.parent_question_id IS NOT NULL"
                )
            )

        indexes = (
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_users_email "
            "ON users (email) WHERE email IS NOT NULL",
            "CREATE INDEX IF NOT EXISTS ix_materials_checksum_sha256 "
            "ON materials (checksum_sha256)",
            "CREATE INDEX IF NOT EXISTS ix_knowledge_points_is_active "
            "ON knowledge_points (is_active)",
            "CREATE INDEX IF NOT EXISTS ix_knowledge_points_source_job_id "
            "ON knowledge_points (source_job_id)",
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_point_course_algorithm_key "
            "ON knowledge_points (course_id, algorithm_key) WHERE algorithm_key IS NOT NULL",
            "CREATE INDEX IF NOT EXISTS ix_questions_source_job_id ON questions (source_job_id)",
            "CREATE INDEX IF NOT EXISTS ix_tasks_source_job_id ON tasks (source_job_id)",
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_task_course_algorithm_key "
            "ON tasks (course_id, algorithm_key) WHERE algorithm_key IS NOT NULL",
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_question_course_algorithm_key "
            "ON questions (course_id, algorithm_key) WHERE algorithm_key IS NOT NULL",
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_submission_attempt "
            "ON submissions (user_id, question_id, client_attempt_id) "
            "WHERE client_attempt_id IS NOT NULL",
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_study_plan_source_job "
            "ON study_plans (source_job_id) WHERE source_job_id IS NOT NULL",
        )
        if include_daily_practice:
            indexes += (
                "CREATE INDEX IF NOT EXISTS ix_tasks_course_planned_for "
                "ON tasks (course_id, planned_for)",
            )
        if include_question_position:
            indexes += (
                "CREATE INDEX IF NOT EXISTS ix_questions_task_position "
                "ON questions (task_id, position)",
            )
        for statement in indexes:
            table_name = statement.split(" ON ", 1)[1].split(" ", 1)[0]
            if inspector.has_table(table_name):
                connection.execute(text(statement))

        if inspector.has_table("materials"):
            connection.execute(
                text(
                    "UPDATE materials SET slot = ("
                    "SELECT COUNT(*) FROM materials AS older "
                    "WHERE older.course_id = materials.course_id AND ("
                    "older.created_at < materials.created_at OR "
                    "(older.created_at = materials.created_at AND older.id <= materials.id))) "
                    "WHERE slot IS NULL"
                )
            )
            connection.execute(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_material_course_slot "
                    "ON materials(course_id, slot)"
                )
            )

        if inspector.has_table("algorithm_jobs"):
            connection.execute(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS ix_algorithm_jobs_active_dedup_key "
                    "ON algorithm_jobs(active_dedup_key) WHERE active_dedup_key IS NOT NULL"
                )
            )
            connection.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_algorithm_jobs_available_at "
                    "ON algorithm_jobs(available_at)"
                )
            )
            connection.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_algorithm_jobs_lease_expires_at "
                    "ON algorithm_jobs(lease_expires_at)"
                )
            )

        # Remove only the exact fixed seed generated by versions before the
        # real planning pipeline. Snapshot IDs first so deleting seed tasks
        # cannot broaden the operation to unrelated content in that course.
        if inspector.has_table("questions"):
            legacy_predicate = (
                "question LIKE '关于“%”基础学习，第 % 题：哪种描述更合理？' "
                "AND explanation = '理解并能解释核心概念，是进入后续练习的基础。"
                "正式题目将在知识提取算法接入后生成。' "
                "AND source_job_id IS NULL"
            )
            connection.execute(text("DROP TABLE IF EXISTS temp.p0_legacy_seed_questions"))
            connection.execute(
                text(
                    "CREATE TEMP TABLE p0_legacy_seed_questions AS "
                    "SELECT id, course_id, task_id FROM questions WHERE "
                    f"{legacy_predicate}"
                )
            )
            if inspector.has_table("submissions"):
                connection.execute(
                    text(
                        "DELETE FROM submissions WHERE question_id IN "
                        "(SELECT id FROM p0_legacy_seed_questions)"
                    )
                )
            if inspector.has_table("wrong_answers"):
                connection.execute(
                    text(
                        "DELETE FROM wrong_answers WHERE question_id IN "
                        "(SELECT id FROM p0_legacy_seed_questions)"
                    )
                )
            if inspector.has_table("knowledge_points") and inspector.has_table("courses"):
                connection.execute(
                    text(
                        "DELETE FROM knowledge_points WHERE course_id IN "
                        "(SELECT course_id FROM p0_legacy_seed_questions) "
                        "AND name = (SELECT name || '基础' FROM courses "
                        "WHERE courses.id = knowledge_points.course_id) "
                        "AND algorithm_key IS NULL AND source_job_id IS NULL"
                    )
                )
            if inspector.has_table("tasks"):
                connection.execute(
                    text(
                        "DELETE FROM tasks WHERE course_id IN "
                        "(SELECT course_id FROM p0_legacy_seed_questions) "
                        "AND algorithm_key IS NULL AND source_job_id IS NULL AND ("
                        "(position = 0 AND chapter = '第1章·基础概念') OR "
                        "(position = 1 AND chapter = '第2章·核心原理') OR "
                        "(position = 2 AND chapter = '第3章·实践应用') OR "
                        "(position = 3 AND chapter = '第4章·综合提升'))"
                    )
                )
            connection.execute(
                text("DELETE FROM questions WHERE id IN (SELECT id FROM p0_legacy_seed_questions)")
            )
            connection.execute(text("DROP TABLE p0_legacy_seed_questions"))


def get_db() -> Generator[Session, None, None]:
    with SessionLocal() as session:
        yield session
