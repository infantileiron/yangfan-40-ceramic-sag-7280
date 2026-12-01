"""测试用 SQLite 环境，隔离真实 MySQL/Redis 配置。"""
import os
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("JWT_SECRET", "test-secret-at-least-32-characters-long")
os.environ.setdefault("JWT_ISSUER", "test-issuer")
os.environ.setdefault("ARTIFACTS_DIR", str(BACKEND / ".pytest-artifacts"))

from src.config import settings  # noqa: E402
from src.models.base import Base  # noqa: E402
import src.models.account  # noqa: E402,F401
import src.models.audit  # noqa: E402,F401
import src.models.dataset  # noqa: E402,F401
import src.models.publication  # noqa: E402,F401
import src.models.review  # noqa: E402,F401
import src.models.run  # noqa: E402,F401


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    settings.Session.configure(bind=engine)
    try:
        yield settings.Session
    finally:
        settings.Session.configure(bind=settings.engine)
        Base.metadata.drop_all(engine)
        engine.dispose()
