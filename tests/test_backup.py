"""Tests for scripts/backup_db.py."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from scripts.backup_db import backup_database, main


def _make_db(path):
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE signals (id TEXT PRIMARY KEY, title TEXT)")
    conn.execute("INSERT INTO signals VALUES ('a', 'hello')")
    conn.commit()
    conn.close()


def test_backup_database_copies_rows_and_passes_integrity(tmp_path):
    db = tmp_path / "signals.db"
    _make_db(db)
    target = backup_database(db, tmp_path / "backups", now=datetime(2026, 12, 17, tzinfo=timezone.utc))
    assert target.name == "signals-20261217-000000.db" and target.exists()
    conn = sqlite3.connect(str(target))
    try:
        assert conn.execute("SELECT id, title FROM signals").fetchall() == [("a", "hello")]
    finally:
        conn.close()


def test_backup_database_prunes_beyond_keep(tmp_path):
    db = tmp_path / "signals.db"
    _make_db(db)
    bdir = tmp_path / "backups"
    base = datetime(2026, 12, 17, tzinfo=timezone.utc)
    for i in range(4):
        backup_database(db, bdir, keep=10, now=base + timedelta(minutes=i))
    backup_database(db, bdir, keep=2, now=base + timedelta(minutes=9))
    names = sorted(p.name for p in bdir.glob("signals-*.db"))
    assert names == ["signals-20261217-000300.db", "signals-20261217-000900.db"]


def test_backup_database_missing_source_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        backup_database(tmp_path / "nope.db", tmp_path / "backups")


def test_main_writes_backup(tmp_path, capsys):
    db = tmp_path / "signals.db"
    _make_db(db)
    rc = main(["--db-path", str(db), "--backup-dir", str(tmp_path / "bk"), "--keep", "3"])
    assert rc == 0
    assert "backup written:" in capsys.readouterr().out
    assert len(list((tmp_path / "bk").glob("signals-*.db"))) == 1
