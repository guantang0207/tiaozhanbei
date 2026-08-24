from __future__ import annotations

from pathlib import Path

from sqlalchemy import Connection, inspect, text

from app.core.database import Base, upgrade_local_sqlite_schema


LEGACY_MIGRATIONS = (
    "001_document_pipeline.sql",
    "002_session_auth.sql",
    "003_p0_completion.sql",
    "004_reliability_and_safety.sql",
    "005_spark_daily_practice.sql",
    "006_question_position.sql",
)
MIGRATIONS_THROUGH_004 = LEGACY_MIGRATIONS[:4]
VERSIONS_THROUGH_004 = ("001", "002", "003", "004")
CURRENT_VERSIONS = (*VERSIONS_THROUGH_004, "005", "006", "007")


def validate_migration_chain(directory: Path) -> None:
    actual = tuple(path.name for path in sorted(directory.glob("[0-9][0-9][0-9]_*.sql")))
    if actual != LEGACY_MIGRATIONS:
        raise RuntimeError(f"migration chain mismatch: expected {LEGACY_MIGRATIONS}, got {actual}")


def _without_transaction(sql: str) -> str:
    lines = [
        line
        for line in sql.splitlines()
        if line.strip().upper() not in {"BEGIN;", "COMMIT;"}
    ]
    return "\n".join(lines)


def _record_versions(connection: Connection, versions: tuple[str, ...]) -> None:
    connection.execute(
        text(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "version VARCHAR(20) PRIMARY KEY, "
            "applied_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP)"
        )
    )
    for version in versions:
        if connection.dialect.name == "sqlite":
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


def _apply_postgresql_migrations(
    connection: Connection,
    migrations_dir: Path,
    filenames: tuple[str, ...],
) -> None:
    for filename in filenames:
        sql = _without_transaction((migrations_dir / filename).read_text(encoding="utf-8"))
        connection.exec_driver_sql(sql)


def _remove_daily_practice_schema(connection: Connection) -> None:
    inspector = inspect(connection)
    if connection.dialect.name == "sqlite":
        if inspector.has_table("tasks"):
            connection.exec_driver_sql("DROP INDEX IF EXISTS ix_tasks_course_planned_for")
            task_columns = {
                column["name"] for column in inspector.get_columns("tasks")
            }
            for column_name in ("planned_for", "round"):
                if column_name in task_columns:
                    connection.exec_driver_sql(
                        f"ALTER TABLE tasks DROP COLUMN {column_name}"
                    )
        if inspector.has_table("submissions"):
            submission_columns = {
                column["name"] for column in inspector.get_columns("submissions")
            }
            for column_name in ("used_hint", "action"):
                if column_name in submission_columns:
                    connection.exec_driver_sql(
                        f"ALTER TABLE submissions DROP COLUMN {column_name}"
                    )
    else:
        connection.exec_driver_sql("DROP INDEX IF EXISTS ix_tasks_course_planned_for")
        connection.exec_driver_sql(
            "ALTER TABLE tasks DROP COLUMN IF EXISTS planned_for, "
            "DROP COLUMN IF EXISTS round"
        )
        connection.exec_driver_sql(
            "ALTER TABLE submissions DROP COLUMN IF EXISTS used_hint, "
            "DROP COLUMN IF EXISTS action"
        )


def _remove_question_position_schema(connection: Connection) -> None:
    inspector = inspect(connection)
    if not inspector.has_table("questions"):
        return
    connection.exec_driver_sql("DROP INDEX IF EXISTS ix_questions_task_position")
    question_columns = {
        column["name"] for column in inspector.get_columns("questions")
    }
    if "position" in question_columns:
        connection.exec_driver_sql("ALTER TABLE questions DROP COLUMN position")


def _remove_login_rate_limit_schema(connection: Connection) -> None:
    if inspect(connection).has_table("login_failures"):
        connection.exec_driver_sql("DROP TABLE login_failures")


def upgrade_to_004(connection: Connection, migrations_dir: Path) -> None:
    """Create or upgrade only through the schema represented by Alembic 004."""

    validate_migration_chain(migrations_dir)
    if not inspect(connection).has_table("users"):
        Base.metadata.create_all(connection)
        _remove_daily_practice_schema(connection)
        _remove_question_position_schema(connection)
        _remove_login_rate_limit_schema(connection)
    elif connection.dialect.name == "postgresql":
        _apply_postgresql_migrations(connection, migrations_dir, MIGRATIONS_THROUGH_004)
    else:
        upgrade_local_sqlite_schema(
            connection,
            include_daily_practice=False,
            include_question_position=False,
        )
        Base.metadata.create_all(connection)
        _remove_daily_practice_schema(connection)
        _remove_question_position_schema(connection)
        _remove_login_rate_limit_schema(connection)
    _record_versions(connection, VERSIONS_THROUGH_004)


def upgrade_to_005(connection: Connection, migrations_dir: Path) -> None:
    """Apply only the schema changes owned by Alembic revision 005."""

    validate_migration_chain(migrations_dir)
    if connection.dialect.name == "postgresql":
        _apply_postgresql_migrations(connection, migrations_dir, LEGACY_MIGRATIONS[4:5])
    else:
        upgrade_local_sqlite_schema(connection, include_question_position=False)
        Base.metadata.create_all(connection)
        _remove_login_rate_limit_schema(connection)
    _record_versions(connection, ("005",))


def downgrade_from_005(connection: Connection) -> None:
    """Return a 005 schema to the column set owned by revision 004."""

    _remove_daily_practice_schema(connection)
    if inspect(connection).has_table("schema_migrations"):
        connection.execute(text("DELETE FROM schema_migrations WHERE version = '005'"))


def upgrade_to_006(connection: Connection, migrations_dir: Path) -> None:
    """Apply the stable question ordering schema owned by revision 006."""

    validate_migration_chain(migrations_dir)
    if connection.dialect.name == "postgresql":
        _apply_postgresql_migrations(connection, migrations_dir, LEGACY_MIGRATIONS[5:6])
    else:
        upgrade_local_sqlite_schema(connection)
        Base.metadata.create_all(connection)
        _remove_login_rate_limit_schema(connection)
    _record_versions(connection, ("006",))


def downgrade_from_006(connection: Connection) -> None:
    """Return a 006 schema to the column set owned by revision 005."""

    _remove_question_position_schema(connection)
    if inspect(connection).has_table("schema_migrations"):
        connection.execute(text("DELETE FROM schema_migrations WHERE version = '006'"))


def upgrade_to_007(connection: Connection) -> None:
    """Create persistent login-failure tracking for cross-worker throttling."""

    Base.metadata.tables["login_failures"].create(connection, checkfirst=True)
    _record_versions(connection, ("007",))


def downgrade_from_007(connection: Connection) -> None:
    """Return a 007 schema to revision 006."""

    _remove_login_rate_limit_schema(connection)
    if inspect(connection).has_table("schema_migrations"):
        connection.execute(text("DELETE FROM schema_migrations WHERE version = '007'"))


def upgrade_to_current(connection: Connection, migrations_dir: Path) -> None:
    """Create a new schema or upgrade the pre-Alembic PostgreSQL schema in order."""

    validate_migration_chain(migrations_dir)
    if not inspect(connection).has_table("users"):
        Base.metadata.create_all(connection)
    elif connection.dialect.name == "postgresql":
        _apply_postgresql_migrations(connection, migrations_dir, LEGACY_MIGRATIONS)
    else:
        upgrade_local_sqlite_schema(connection)
        Base.metadata.create_all(connection)
    _record_versions(connection, CURRENT_VERSIONS)
