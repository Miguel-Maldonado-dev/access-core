"""Entradas IN1/IN2: configuración local y estado de los sensores (InputMonitor)."""
import sqlite3

import pytest

from acceso.inputs import InputMonitor, InputSetting, load_input_settings, save_input_setting
from acceso.protocol import InputState


def sensor(conn, input_id, output_id):
    save_input_setting(conn, InputSetting(input_id, "sensor", 3000, output_id, 200))


def test_default_rows(conn):
    assert load_input_settings(conn) == [InputSetting(0, "button", 3000, None, 50),
                                         InputSetting(1, "button", 3000, None, 50)]


def test_save_updates_row(conn):
    sensor(conn, 1, 2)
    assert load_input_settings(conn)[1] == InputSetting(1, "sensor", 3000, 2, 200)
    assert conn.execute("SELECT COUNT(*) FROM sync_outbox").fetchone()[0] == 0


@pytest.mark.parametrize("setting", [
    InputSetting(2, "button", 3000, None, 50), InputSetting(0, "x", 3000, None, 50),
    InputSetting(0, "button", 99, None, 50), InputSetting(0, "button", 3000, 4, 50),
    InputSetting(0, "button", 3000, None, 2001)])
def test_checks(conn, setting):
    with pytest.raises(sqlite3.IntegrityError):
        save_input_setting(conn, setting)


def test_no_sensors_is_none(conn):
    mon = InputMonitor()
    mon.update(InputState(0, True), 100.0)
    mon.mark_confirmed(0, True)
    assert mon.presence_for_output(conn, 0, 101.0) is None


def test_recent_confirmed_presence_is_true(conn):
    sensor(conn, 0, 1)
    mon = InputMonitor()
    mon.update(InputState(0, True), 100.0)
    mon.mark_confirmed(0, True)
    assert mon.presence_for_output(conn, 1, 103.0) is True
    assert mon.presence_for_output(conn, 0, 103.0) is None


def test_stale_presence_is_false(conn):
    sensor(conn, 0, 1)
    mon = InputMonitor()
    mon.update(InputState(0, True), 100.0)
    mon.mark_confirmed(0, True)
    assert mon.presence_for_output(conn, 1, 116.0) is False


def test_no_update_is_false(conn):
    sensor(conn, 0, 1)
    mon = InputMonitor()
    mon.mark_confirmed(0, True)
    assert mon.presence_for_output(conn, 1, 100.0) is False


def test_unconfirmed_is_false(conn):
    sensor(conn, 0, 1)
    mon = InputMonitor()
    mon.update(InputState(0, True), 100.0)
    assert mon.presence_for_output(conn, 1, 101.0) is False


def test_free_is_false(conn):
    sensor(conn, 0, 1)
    mon = InputMonitor()
    mon.update(InputState(0, False), 100.0)
    mon.mark_confirmed(0, True)
    assert mon.presence_for_output(conn, 1, 101.0) is False


def test_two_sensors_one_with_presence(conn):
    sensor(conn, 0, 1)
    sensor(conn, 1, 1)
    mon = InputMonitor()
    mon.update(InputState(0, False), 100.0)
    mon.update(InputState(1, True), 100.0)
    mon.mark_confirmed(0, True)
    mon.mark_confirmed(1, True)
    assert mon.presence_for_output(conn, 1, 101.0) is True


def test_snapshot():
    mon = InputMonitor()
    mon.update(InputState(0, True), 100.0)
    mon.mark_confirmed(0, True)
    assert mon.snapshot(101.0) == [
        {"input_id": 0, "state": "presence", "confirmed": True},
        {"input_id": 1, "state": "unknown", "confirmed": False}]
    mon.update(InputState(1, False), 101.0)
    assert mon.snapshot(115.5)[0]["state"] == "unknown"
    assert mon.snapshot(115.5)[1]["state"] == "free"
