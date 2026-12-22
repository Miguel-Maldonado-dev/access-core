"""Migración v9 -> v10: tabla local input_settings."""
import sqlite3
import stat

import pytest

from acceso import migrate as m
from acceso.db import connect
from acceso.migrate import MigrationError, MigrationResult, migrate
from acceso.schema import create_schema
from test_migrate import make_v8, rows


def make_v9(path):
    make_v8(path)
    conn = connect(path)
    try:
        m._convert_v8(conn)
    finally:
        conn.close()


def test_migrate_v9_to_v10(tmp_path):
    db = tmp_path / "access_control.sqlite"
    make_v9(db)
    assert rows(db, "PRAGMA user_version") == [(9,)]
    outbox = rows(db, "SELECT * FROM sync_outbox ORDER BY seq")

    result = migrate(db)

    assert (result.from_version, result.to_version) == (9, 10)
    assert result.backup_path.name == "access_control_backup_v9.sqlite"
    assert stat.S_IMODE(result.backup_path.stat().st_mode) == 0o600
    assert rows(db, "PRAGMA user_version") == [(10,)]
    assert rows(db, "SELECT * FROM input_settings ORDER BY input_id") == [
        (0, "button", 3000, None, 50), (1, "button", 3000, None, 50)]
    assert rows(db, "SELECT * FROM sync_outbox ORDER BY seq") == outbox
    assert rows(db, "SELECT COUNT(*) FROM sqlite_master WHERE type='trigger'") == [(30,)]
    assert migrate(db) == MigrationResult(10, 10, None)


def test_migrated_and_fresh_v10_have_same_input_settings(tmp_path):
    db = tmp_path / "a.sqlite"
    make_v9(db)
    migrate(db)
    fresh = tmp_path / "b.sqlite"
    conn = connect(fresh)
    create_schema(conn)
    conn.close()
    sql = "SELECT sql FROM sqlite_master WHERE name='input_settings'"
    assert rows(db, sql) == rows(fresh, sql)


def test_failed_v10_step_rolls_back_and_keeps_v9(tmp_path, monkeypatch):
    db = tmp_path / "access_control.sqlite"
    make_v9(db)
    monkeypatch.setattr(m, "_V10_STATEMENTS", m._V10_STATEMENTS + ("ALTER TABLE no_existe ADD COLUMN x",))
    with pytest.raises(MigrationError) as exc:
        migrate(db)
    assert "sigue en v9" in str(exc.value)
    assert rows(db, "PRAGMA user_version") == [(9,)]
    assert rows(db, "SELECT COUNT(*) FROM sqlite_master WHERE name='input_settings'") == [(0,)]
    monkeypatch.undo()
    assert migrate(db).to_version == 10
