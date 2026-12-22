import sqlite3
import threading
import time

import pytest
from helpers import add_card, add_holder

from acceso.config import load_settings
from acceso.daemon import run_daemon
from acceso.db import connect
from acceso.inputs import InputConfigSync, InputMonitor, InputSetting, save_input_setting
from acceso.protocol import (MODE_BUTTON, MODE_SENSOR, InputConfig, InputState,
                             build_input_config_command, checksum)
from acceso.schema import create_schema


def frame(cmd, payload):
    body = bytes((cmd,)) + payload
    return bytes((0xAA,)) + body + bytes((checksum(body), 0x55))


def config_frame(cmd, cfg):
    return frame(cmd, bytes((cfg.input_id, cfg.mode, cfg.output_id))
                 + cfg.pulse_ms.to_bytes(2, "big") + cfg.debounce_ms.to_bytes(2, "big"))


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "d.sqlite")
    create_schema(c)
    yield c
    c.close()


def make_sync():
    sent = []
    clock = Clock()
    monitor = InputMonitor()
    return InputConfigSync(sent.append, monitor, clock), sent, clock, monitor


BUTTON0 = InputConfig(0, MODE_BUTTON, 0, 3000, 50)
BUTTON1 = InputConfig(1, MODE_BUTTON, 1, 3000, 50)


def test_push_all_sends_two_config_frames(conn):
    sync, sent, _, _ = make_sync()
    sync.push_all(conn)
    assert sent == [build_input_config_command(BUTTON0), build_input_config_command(BUTTON1)]
    assert sent[0] == bytes.fromhex("AA21000000 0BB8 0032".replace(" ", "")) + bytes(
        (checksum(sent[0][1:-2]), 0x55))


def test_push_all_sensor_uses_its_output(conn):
    save_input_setting(conn, InputSetting(1, "sensor", 3000, 3, 200))
    sync, sent, _, _ = make_sync()
    sync.push_all(conn)
    assert sent[1] == build_input_config_command(InputConfig(1, MODE_SENSOR, 3, 3000, 200))


def test_matching_config_confirms(conn):
    sync, _, clock, monitor = make_sync()
    sync.push_all(conn)
    sync.on_config(BUTTON0)
    assert [i["confirmed"] for i in monitor.snapshot(clock())] == [True, False]


def test_mismatching_config_is_not_confirmed(conn):
    sync, _, clock, monitor = make_sync()
    sync.push_all(conn)
    sync.on_config(InputConfig(0, MODE_BUTTON, 0, 2000, 50))
    assert monitor.snapshot(clock())[0]["confirmed"] is False


def test_confirmed_then_no_more_retries(conn):
    sync, sent, clock, _ = make_sync()
    sync.push_all(conn)
    sync.on_config(BUTTON0)
    sync.on_config(BUTTON1)
    for dt in (2, 4, 6, 70):
        clock.t = 1000 + dt
        sync.tick(conn, clock())
    assert len(sent) == 2


def test_retries_at_2_4_6_then_every_60_s(conn):
    sync, sent, clock, monitor = make_sync()
    sync.push_all(conn)
    sync.on_config(BUTTON1)  # solo la entrada 1 confirma
    times = []
    for dt in [x * 0.5 for x in range(1, 300)]:
        clock.t = 1000 + dt
        before = len(sent)
        sync.tick(conn, clock())
        if len(sent) > before:
            assert sent[-1] == build_input_config_command(BUTTON0)
            times.append(dt)
    assert times == [2.0, 4.0, 6.0, 66.0, 126.0]
    assert monitor.snapshot(clock())[0]["confirmed"] is False


def test_send_error_is_swallowed_and_retried(conn):
    clock = Clock()
    calls = []

    def send(data):
        calls.append(data)
        raise OSError("Puerto serie no disponible")

    sync = InputConfigSync(send, InputMonitor(), clock)
    sync.push_all(conn)
    clock.t += 2
    sync.tick(conn, clock())
    assert len(calls) == 4


# --- daemon: operaciones del socket y cableado del InputMonitor ---

class FakeSerial:
    def __init__(self, chunks=()):
        self.chunks = list(chunks)
        self.written = []

    def read(self, size):
        if self.chunks:
            return self.chunks.pop(0)
        time.sleep(0.001)
        return b""

    def write(self, data):
        self.written.append(data)
        return len(data)

    def flush(self):
        pass

    def close(self):
        pass


class CaptureServer:
    handler = None

    def __init__(self, path, handler):
        CaptureServer.handler = handler

    def start(self):
        pass

    def stop(self):
        pass


@pytest.fixture
def settings(tmp_path):
    s = load_settings({"UART_PORT": "/dev/fake", "DB_PATH": str(tmp_path / "d.sqlite"),
                       "DAEMON_SOCKET": str(tmp_path / "d.sock")})
    c = connect(s.db_path)
    create_schema(c)
    c.close()
    return s


def wait_for(cond, timeout=2.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


def start(settings, port, clock=time.monotonic):
    stop = threading.Event()
    thread = threading.Thread(target=run_daemon, args=(settings, stop), daemon=True,
                              kwargs={"open_serial": lambda p, b: port, "clock": clock,
                                      "socket_server_factory": CaptureServer})
    thread.start()
    return stop, thread


def relay_frames(port):
    return [w for w in port.written if w[1] == 0x20]


def config_frames(port):
    return [w for w in port.written if w[1] == 0x21]


def reasons(settings):
    c = sqlite3.connect(str(settings.db_path))
    try:
        return [r[0] for r in c.execute("SELECT reason FROM access_logs ORDER BY rowid")]
    finally:
        c.close()


def card_frame(reader, code):
    return frame(0x10, bytes((reader,)) + code.to_bytes(4, "big"))


def test_daemon_status_and_reload(settings):
    port = FakeSerial()
    stop, thread = start(settings, port)
    try:
        assert wait_for(lambda: len(config_frames(port)) == 2)
        handler = CaptureServer.handler
        reply = handler({"op": "inputs_status"})
        assert reply["ok"] is True
        assert [i["input_id"] for i in reply["inputs"]] == [0, 1]
        assert all(i["state"] == "unknown" and i["confirmed"] is False
                   for i in reply["inputs"])
        assert handler({"op": "inputs_reload"}) == {"ok": True}
        assert len(config_frames(port)) == 4
    finally:
        stop.set()
        thread.join(2)


def test_daemon_status_reflects_state_and_confirmation(settings):
    port = FakeSerial()
    stop, thread = start(settings, port)
    try:
        assert wait_for(lambda: len(config_frames(port)) == 2)
        port.chunks.extend([config_frame(0x22, BUTTON0), frame(0x14, bytes((0, 1)))])
        handler = CaptureServer.handler
        assert wait_for(lambda: handler({"op": "inputs_status"})["inputs"][0]
                        == {"input_id": 0, "state": "presence", "confirmed": True})
    finally:
        stop.set()
        thread.join(2)


def test_daemon_sensor_without_presence_blocks_card(settings):
    c = connect(settings.db_path)
    add_card(c, 111, add_holder(c), "Llavero")
    save_input_setting(c, InputSetting(0, "sensor", 3000, 1, 200))
    c.close()
    port = FakeSerial()
    stop, thread = start(settings, port)
    try:
        assert wait_for(lambda: len(config_frames(port)) == 2)
        port.chunks.append(card_frame(2, 111))
        assert wait_for(lambda: reasons(settings) == [18])
        assert relay_frames(port) == []
    finally:
        stop.set()
        thread.join(2)


def test_daemon_sensor_with_presence_opens(settings):
    c = connect(settings.db_path)
    add_card(c, 111, add_holder(c), "Llavero")
    save_input_setting(c, InputSetting(0, "sensor", 3000, 1, 200))
    c.close()
    port = FakeSerial()
    stop, thread = start(settings, port)
    try:
        assert wait_for(lambda: len(config_frames(port)) == 2)
        port.chunks.extend([config_frame(0x22, InputConfig(0, MODE_SENSOR, 1, 3000, 200)),
                            frame(0x14, bytes((0, 1))), card_frame(2, 111)])
        assert wait_for(lambda: len(relay_frames(port)) == 1)
        assert reasons(settings) == [0]
    finally:
        stop.set()
        thread.join(2)


def test_daemon_old_firmware_retries_and_stays_blocked(settings):
    """Firmware anterior: nunca responde 0x22; la salida queda bloqueada y se reintenta."""
    c = connect(settings.db_path)
    add_card(c, 111, add_holder(c), "Llavero")
    save_input_setting(c, InputSetting(0, "sensor", 3000, 1, 200))
    c.close()
    clock = Clock()
    port = FakeSerial()
    stop, thread = start(settings, port, clock)
    try:
        assert wait_for(lambda: len(config_frames(port)) == 2)
        for t, total in ((2, 4), (4, 6), (6, 8), (66, 10)):
            clock.t = 1000 + t
            assert wait_for(lambda: len(config_frames(port)) == total)
        port.chunks.extend([frame(0x14, bytes((0, 1))), card_frame(2, 111)])
        assert wait_for(lambda: reasons(settings) == [18])
        assert relay_frames(port) == []
    finally:
        stop.set()
        thread.join(2)
