import atexit
import os
from pathlib import Path
import shutil
from uuid import uuid4

import pytest
from sqlalchemy import text


TEST_ROOT = Path(__file__).parent
TEST_PROCESS_ID = os.getpid()
TEST_DB = TEST_ROOT / f"test-{TEST_PROCESS_ID}.db"
TEST_UPLOAD_DIR = TEST_ROOT / f"uploads-{TEST_PROCESS_ID}"
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
if TEST_DATABASE_URL:
    os.environ["DATABASE_URL"] = TEST_DATABASE_URL
else:
    TEST_DB.unlink(missing_ok=True)
    os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"
os.environ["AUTO_CREATE_TABLES"] = "true"
os.environ["REQUIRE_WORKER_HEARTBEAT"] = "false"
os.environ["UPLOAD_DIR"] = str(TEST_UPLOAD_DIR)
os.environ["SPARK_API_PASSWORD"] = "test-only-configured-not-sent"
os.environ["DASHSCOPE_API_KEY"] = "test-only-configured-not-sent"


def _cleanup_process_artifacts() -> None:
    if not TEST_DATABASE_URL:
        from sqlalchemy.orm import close_all_sessions

        from app.core.database import engine

        close_all_sessions()
        engine.dispose()
        TEST_DB.unlink(missing_ok=True)
    shutil.rmtree(TEST_UPLOAD_DIR, ignore_errors=True)


atexit.register(_cleanup_process_artifacts)


@pytest.fixture(autouse=True)
def isolate_database_state():
    from sqlalchemy.orm import close_all_sessions

    from app import models as _models  # noqa: F401 - registers ORM metadata
    from app.core.database import Base, engine, initialize_database

    initialize_database()
    close_all_sessions()
    table_names = list(reversed(Base.metadata.tables))
    with engine.begin() as connection:
        if engine.dialect.name == "postgresql":
            quoted = ", ".join(f'"{name}"' for name in table_names)
            connection.execute(text(f"TRUNCATE TABLE {quoted} RESTART IDENTITY CASCADE"))
        else:
            connection.execute(text("PRAGMA foreign_keys=OFF"))
            for table_name in table_names:
                connection.execute(text(f'DELETE FROM "{table_name}"'))
            connection.execute(text("PRAGMA foreign_keys=ON"))
    yield
    close_all_sessions()
    engine.dispose()


def authenticate(client, *, name: str = "测试用户", email: str | None = None) -> dict:
    email = email or f"test-{uuid4()}@example.com"
    response = client.post(
        "/api/auth/register",
        json={"name": name, "email": email, "password": "Test-password-123"},
    )
    assert response.status_code == 201, response.text
    csrf_token = client.cookies.get("zhixue_csrf")
    assert csrf_token
    client.headers["x-csrf-token"] = csrf_token
    return response.json()["data"]
