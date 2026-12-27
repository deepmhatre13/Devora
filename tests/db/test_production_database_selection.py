from __future__ import annotations

import pytest

from app.api.main import create_app
from app.core.config import ConfigValidationError, Settings
from app.db.database import build_database


def test_production_requires_database_url_and_never_falls_back_to_sqlite(tmp_path) -> None:
    sqlite_path = tmp_path / "should_not_exist.db"
    settings = Settings(app_env="production", db_path=str(sqlite_path), database_url=None)
    with pytest.raises(ConfigValidationError, match="DATABASE_URL"):
        build_database(settings)
    with pytest.raises(ConfigValidationError, match="DATABASE_URL"):
        create_app(settings)
    assert not sqlite_path.exists()


def test_production_selects_postgres_and_skips_sqlite_init(tmp_path) -> None:
    sqlite_path = tmp_path / "should_not_exist.db"
    settings = Settings(
        app_env="production",
        db_path=str(sqlite_path),
        database_url="postgresql://user:pass@ep-example.aws.neon.tech/neondb?sslmode=require",
    )
    app = create_app(settings)
    assert app.state.db.is_postgres is True
    assert not sqlite_path.exists()


def test_development_uses_sqlite_when_database_url_unset(tmp_path) -> None:
    sqlite_path = tmp_path / "local_dev.db"
    settings = Settings(app_env="development", db_path=str(sqlite_path), database_url=None)
    app = create_app(settings)
    assert app.state.db.is_postgres is False
    assert sqlite_path.exists()
