from __future__ import annotations

import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

MIGRATION_TABLE_ORDER: List[str] = [
    "users",
    "sessions",
    "runs",
    "run_events",
    "approvals",
    "publish_jobs",
]


def backup_sqlite_db(sqlite_path: Path) -> Path:
    """Create a timestamped backup of the SQLite database before migration."""
    if not sqlite_path.exists():
        raise FileNotFoundError(f"SQLite database not found: {sqlite_path}")
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup_path = sqlite_path.with_suffix(f".{ts}.bak")
    shutil.copy2(sqlite_path, backup_path)
    return backup_path


def inspect_sqlite_counts(sqlite_path: Path) -> Dict[str, int]:
    """Return row counts for known Devora tables in the SQLite database."""
    conn = sqlite3.connect(str(sqlite_path))
    try:
        counts: Dict[str, int] = {}
        existing = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        for tbl in MIGRATION_TABLE_ORDER:
            if tbl in existing:
                counts[tbl] = conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
            else:
                counts[tbl] = 0
        return counts
    finally:
        conn.close()
