from __future__ import annotations

from pathlib import Path

from app.core.config import Settings
from app.db.database import Database
from app.db.migrate_sqlite_to_pg import backup_sqlite_db, inspect_sqlite_counts


def test_effective_database_url_normalizes_postgres_schemes():
    s1 = Settings(database_url="postgres://user:pass@host:5432/db")
    assert s1.effective_database_url() == "postgresql+psycopg://user:pass@host:5432/db"

    s2 = Settings(database_url="postgresql://user:pass@host:5432/db")
    assert s2.effective_database_url() == "postgresql+psycopg://user:pass@host:5432/db"

    s3 = Settings(db_path="local.db")
    assert s3.effective_database_url() == "sqlite:///local.db"


def test_sqlite_backup_and_count_inspection(tmp_path: Path):
    db_path = tmp_path / "devora.db"
    db = Database(db_path)
    db.init_schema()

    bak = backup_sqlite_db(db_path)
    assert bak.exists()
    assert bak.stat().st_size == db_path.stat().st_size

    counts = inspect_sqlite_counts(db_path)
    assert set(counts.keys()) == {"users", "sessions", "runs", "run_events", "approvals", "publish_jobs"}
    assert counts["users"] == 0
