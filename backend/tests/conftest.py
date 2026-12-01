import os
import sys
from pathlib import Path

# 在导入应用前补齐容器内由环境提供的配置
os.environ.setdefault("COMPOSE_PROJECT_NAME", "calibration-test")
os.environ.setdefault("JWT_SECRET", "calibration-test-local-signing-secret-0123456789")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("DEMO_PASSWORD", "Xuzhe-lab-2026")
# 应用导入时只构建引擎不发起连接；测试会在使用前整体替换为 SQLite
os.environ.setdefault("DB_DRIVER", "mysql+pymysql")
os.environ.setdefault("DB_USER", "test")
os.environ.setdefault("DB_PASSWORD", "test")
os.environ.setdefault("DB_NAME", "test")
os.environ.setdefault("SEED_DEMO", "false")

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.pool import StaticPool

from src import database
from src.models import metadata
from src.repositories import users as users_repo
from src.security.passwords import hash_password


@pytest.fixture()
def client(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    # 与 MySQL 行为对齐：强制外键约束，防止非法 actor 等问题在测试中漏网
    @event.listens_for(engine, "connect")
    def enable_sqlite_fk(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    metadata.create_all(engine)
    monkeypatch.setattr(database, "engine", engine)
    # 各模块以 `from src.database import engine` 形式持有引用，需要一并替换
    import src.main as main_module
    import src.repositories.audit as audit_repo
    import src.repositories.batches as batches_repo
    import src.repositories.runs as runs_repo
    import src.repositories.users as users_repo_module
    import src.repositories.volumes as volumes_repo
    import src.services.execution as execution_service
    import src.domain.mysql_digest as mysql_digest
    for module in (
        main_module, audit_repo, batches_repo, runs_repo, users_repo_module,
        volumes_repo, execution_service, mysql_digest,
    ):
        monkeypatch.setattr(module, "engine", engine, raising=False)

    with engine.begin() as connection:
        for role, email in (
            ("admin", "admin@demo.local"),
            ("operator", "operator@demo.local"),
            ("viewer", "viewer@demo.local"),
        ):
            connection.execute(users_repo.users.insert().values(
                email=email, role=role, password_hash=hash_password("pw-2026"),
            ))

    # health 依赖 Redis，测试中直接绕过
    monkeypatch.setattr("src.routes.system.dependencies_ready", lambda: None)
    monkeypatch.setattr("src.routes.system.cache", type("DummyCache", (), {"get": lambda self, key: b"1"})())

    from fastapi.testclient import TestClient
    from src.main import app

    with TestClient(app) as test_client:
        yield test_client, engine
    engine.dispose()


@pytest.fixture()
def auth_headers(client):
    test_client, _ = client

    def login(email: str) -> dict:
        response = test_client.post(
            "/api/auth/login", json={"email": email, "password": "pw-2026"},
        )
        assert response.status_code == 200, response.text
        token = response.json()["access_token"]
        return {"Authorization": f"Bearer {token}"}

    return {
        "admin": login("admin@demo.local"),
        "operator": login("operator@demo.local"),
        "viewer": login("viewer@demo.local"),
    }
