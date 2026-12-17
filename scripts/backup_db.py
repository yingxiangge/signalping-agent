"""Backup the SQLite intelligence pool and prune old backup files.

Uses sqlite3's online backup API so it is safe while the agent is running.

Usage:
    python scripts/backup_db.py
    python scripts/backup_db.py --db-path data/signals.db --backup-dir data/backups --keep 7
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.db import DB_PATH  # noqa: E402


def backup_database(
    db_path: Path,
    backup_dir: Path,
    *,
    keep: int = 7,
    now: datetime | None = None,
) -> Path:
    """Copy db_path into backup_dir and prune backups beyond `keep` newest.

    Raises FileNotFoundError if the source DB does not exist and RuntimeError
    if the resulting backup fails SQLite integrity_check.
    """
    db_path = Path(db_path)
    backup_dir = Path(backup_dir)
    if not db_path.exists():
        raise FileNotFoundError(f"database not found: {db_path}")
    backup_dir.mkdir(parents=True, exist_ok=True)
    now = now or datetime.now(timezone.utc)
    target = backup_dir / f"{db_path.stem}-{now.strftime('%Y%m%d-%H%M%S')}.db"

    src = sqlite3.connect(str(db_path))
    try:
        dst = sqlite3.connect(str(target))
        try:
            src.backup(dst)
            # Make the backup a self-contained rollback-journal DB so it can be
            # opened read-only (e.g. from another user or a restore check).
            dst.execute("PRAGMA journal_mode=DELETE")
            dst.commit()
            result = dst.execute("PRAGMA integrity_check").fetchone()
            if not result or result[0] != "ok":
                raise RuntimeError(f"backup integrity_check failed: {result}")
        finally:
            dst.close()
    finally:
        src.close()

    _prune(backup_dir, db_path.stem, keep)
    return target


def _prune(backup_dir: Path, stem: str, keep: int) -> None:
    if keep < 1:
        return
    backups = sorted(backup_dir.glob(f"{stem}-*.db"), key=lambda p: p.name)
    for old in backups[:-keep]:
        old.unlink()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Backup the SignalPing SQLite pool")
    parser.add_argument("--db-path", default=str(DB_PATH))
    parser.add_argument("--backup-dir", default=None)
    parser.add_argument("--keep", type=int, default=7)
    args = parser.parse_args(argv)

    db_path = Path(args.db_path)
    backup_dir = Path(args.backup_dir) if args.backup_dir else db_path.parent / "backups"
    target = backup_database(db_path, backup_dir, keep=args.keep)
    print(f"backup written: {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
