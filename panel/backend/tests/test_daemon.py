import os
import select
import sqlite3
import termios
import threading
import time

import pytest
from helpers import add_card, add_control, add_holder, set_permission

from acceso.config import load_settings
from acceso.daemon import open_serial_port, run_daemon
from acceso.db import connect
from acceso.protocol import build_relay_command, checksum
from acceso.schema import create_schema


def frame(cmd, payload):
    body = bytes((cmd,)) + payload
    return bytes((0xAA,)) + body + bytes((checksum(body), 0x55))


def card_frame(reader, code):
    return frame(0x10, bytes((reader,)) + code.to_bytes(4, "big"))


def rf_frame(code):
    return frame(0x11, code.to_bytes(4, "big"))


def exit_frame(button):
    return frame(0x12, bytes((button,)))


@pytest.fixture
def settings(tmp_path):
    # Socket en una carpeta inexistente: el daemon sigue sin él y nunca toca /run/acceso.
    return load_settings({"UART_PORT": "/dev/fake", "DB_PATH": str(tmp_path / "d.sqlite"),
                          "DAEMON_SOCKET": str(tmp_path / "sin-carpeta" / "d.sock")})


@pytest.fixture
def db(settings):
    conn = connect(settings.db_path)
    create_schema(conn)
    yield conn
    conn.close()


def start_daemon(settings, **kw):
    stop = threading.Event()
    thread = threading.Thread(target=run_daemon, args=(settings, stop), kwargs=kw, daemon=True)
    thread.start()
    return stop, thread


def log_count(settings):
    conn = sqlite3.connect(str(settings.db_path))
    try:
        return conn.execute("SELECT COUNT(*) FROM access_logs").fetchone()[0]
    finally:
        conn.close()


def wait_for(cond, timeout=2.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


CONFIG_FRAME_LEN = 11  # 0x21: el daemon manda la configuración de las entradas al abrir el puerto


def strip_config_frames(data):
    out = b""
    while data:
        if data[:2] == b"\xaa\x21" and len(data) >= CONFIG_FRAME_LEN:
            data = data[CONFIG_FRAME_LEN:]
            continue
        out += data[:1]
        data = data[1:]
    return out


def read_master(master, size, timeout=2.0):
    raw = b""
    end = time.time() + timeout
    while len(strip_config_frames(raw)) < size and time.time() < end:
        ready, _, _ = select.select([master], [], [], 0.05)
        if ready:
            raw += os.read(master, 64)
    return strip_config_frames(raw)


class FakeSerial:
    def __init__(self, chunks=(), then=None, flush_error=None):
        self.chunks = list(chunks)
        self.then = then
        self.flush_error = flush_error
        self.written = []  # todo menos los 0x21 de configuración de entradas
        self.config_written = []
        self.closed = False

    def read(self, size):
        if self.chunks:
            return self.chunks.pop(0)
        if self.then is not None:
            raise self.then
        time.sleep(0.001)
        return b""

    def write(self, data):
        (self.config_written if data[:2] == b"\xaa\x21" else self.written).append(data)
        return len(data)

    def flush(self):
        if self.flush_error is not None:
            raise self.flush_error

    def close(self):
        self.closed = True


@pytest.fixture
def pty_pair():
    master, slave = os.openpty()
    yield master, os.ttyname(slave)
    os.close(master)
    os.close(slave)


def pty_daemon(settings, uart_port):
    settings = load_settings({"UART_PORT": uart_port, "DB_PATH": str(settings.db_path),
                              "DAEMON_SOCKET": settings.daemon_socket})
    opened = threading.Event()

    def open_serial(port, baud):
        ser = open_serial_port(port, baud)
        opened.set()
        return ser

    stop, thread = start_daemon(settings, open_serial=open_serial)
    assert opened.wait(2)
    return settings, stop, thread


def drain_config(master, uart_port):
    """Lee los dos 0x21 iniciales: en un pty, flush() (tcdrain) espera a que el otro lado lea."""
    raw = b""
    end = time.time() + 2.0
    while len(raw) < 2 * CONFIG_FRAME_LEN and time.time() < end:
        ready, _, _ = select.select([master], [], [], 0.05)
        if ready:
            raw += os.read(master, 64)
    assert raw[:2] == b"\xaa\x21" and len(raw) == 2 * CONFIG_FRAME_LEN


def test_pty_card_frame_gets_relay_command(settings, db, pty_pair):
    add_card(db, 111, add_holder(db), "Llavero")
    master, uart_port = pty_pair
    settings, stop, thread = pty_daemon(settings, uart_port)
    drain_config(master, uart_port)
    os.write(master, card_frame(2, 111))
    assert read_master(master, 8) == build_relay_command(1, 3000)
    stop.set()
    thread.join(2)
    assert not thread.is_alive()


def test_pty_denied_card_frame_sends_no_command(settings, db, pty_pair):
    add_card(db, 111, add_holder(db), "Llavero")
    set_permission(db, 0, output_mask=15, card_reader_mask=0b0001)
    master, uart_port = pty_pair
    settings, stop, thread = pty_daemon(settings, uart_port)
    drain_config(master, uart_port)
    os.write(master, card_frame(2, 111))
    assert wait_for(lambda: log_count(settings) == 1)
    assert read_master(master, 7, timeout=0.3) == b""
    stop.set()
    thread.join(2)
    assert not thread.is_alive()


def test_garbage_then_valid_rf_frame(settings, db, pty_pair):
    add_control(db, add_holder(db), [(500, 0)])
    master, uart_port = pty_pair
    settings, stop, thread = pty_daemon(settings, uart_port)
    drain_config(master, uart_port)
    bad = bytearray(rf_frame(500))
    bad[-2] ^= 0xFF
    os.write(master, b"\x00\xff\xaa\x99")
    os.write(master, bytes(bad))
    os.write(master, rf_frame(500))
    assert read_master(master, 8) == build_relay_command(0, 3000)
    assert read_master(master, 8, timeout=0.3) == b""
    assert wait_for(lambda: log_count(settings) == 1)
    time.sleep(0.2)
    assert log_count(settings) == 1
    stop.set()
    thread.join(2)
    assert not thread.is_alive()


def test_reconnects_every_3_seconds_when_port_unavailable(settings, db):
    calls = []
    sleeps = []
    stop = threading.Event()

    def open_serial(port, baud):
        calls.append(port)
        if len(calls) < 3:
            raise OSError("no existe")
        return FakeSerial([exit_frame(0)], then=OSError("desconectado"))

    def sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) >= 3:
            stop.set()

    run_daemon(settings, stop, open_serial=open_serial, sleep=sleep)
    assert sleeps[:3] == [3.0, 3.0, 3.0]
    assert len(calls) == 3
    rows = db.execute("SELECT source FROM access_logs").fetchall()
    assert [r[0] for r in rows] == [2]


def test_flush_termios_error_logs_uart_error_and_reconnects(settings, db):
    add_card(db, 111, add_holder(db), "Llavero")
    sleeps = []
    closed_at_sleep = []
    stop = threading.Event()
    ports = []
    opens = []

    def open_serial(port, baud):
        opens.append(port)
        if ports:
            stop.set()
            return FakeSerial()
        err = termios.error(5, "Input/output error")
        ports.append(FakeSerial([card_frame(2, 111)], then=err, flush_error=err))
        return ports[0]

    def sleep(seconds):
        sleeps.append(seconds)
        closed_at_sleep.append(ports[0].closed)

    run_daemon(settings, stop, open_serial=open_serial, sleep=sleep)
    assert sleeps == [3.0]
    assert closed_at_sleep == [True]
    assert ports[0].written == [build_relay_command(1, 3000)]
    assert len(opens) == 2
    rows = db.execute("SELECT reason FROM access_logs").fetchall()
    assert [r[0] for r in rows] == [4]


def test_stop_event_ends_loop(settings, db):
    stop, thread = start_daemon(settings, open_serial=lambda p, b: FakeSerial())
    time.sleep(0.1)
    stop.set()
    thread.join(1)
    assert not thread.is_alive()


def test_pty_pin_frame_gets_relay_command(settings, db, pty_pair):
    set_permission(db, 0, output_mask=15, pin_reader_mask=15)
    add_holder(db, pin="123456")
    master, uart_port = pty_pair
    settings, stop, thread = pty_daemon(settings, uart_port)
    drain_config(master, uart_port)
    os.write(master, frame(0x13, bytes((2, 6, 1, 2, 3, 4, 5, 6))))
    assert read_master(master, 7) == build_relay_command(1, 3000)
    stop.set()
    thread.join(2)
    assert not thread.is_alive()


def test_pty_denied_pin_frame_sends_no_command(settings, db, pty_pair):
    add_holder(db, pin="123456")  # permiso por defecto sin allow_pin
    master, uart_port = pty_pair
    settings, stop, thread = pty_daemon(settings, uart_port)
    drain_config(master, uart_port)
    os.write(master, frame(0x13, bytes((2, 6, 1, 2, 3, 4, 5, 6))))
    assert wait_for(lambda: log_count(settings) == 1)
    assert read_master(master, 7, timeout=0.3) == b""
    stop.set()
    thread.join(2)
    assert not thread.is_alive()


def test_invalid_frames_never_log_pin_digits(settings, db, caplog):
    import logging
    set_permission(db, 0, output_mask=15, pin_reader_mask=15)
    add_holder(db, pin="9783")
    bad = bytearray(frame(0x13, bytes((0, 6, 1, 2, 3, 4, 5, 6))))
    bad[-2] ^= 0xFF  # checksum inválido
    good = frame(0x13, bytes((0, 4, 9, 7, 8, 3, 0, 0)))
    port = FakeSerial([bytes(bad), b"\xaa\x10" + good])
    caplog.set_level(logging.INFO)
    stop, thread = start_daemon(settings, open_serial=lambda p, b: port, sleep=lambda s: stop.wait(0.01))
    assert wait_for(lambda: port.written)
    stop.set()
    thread.join(2)
    assert port.written[0] == build_relay_command(0, 3000)
    assert "Trama inválida descartada" in caplog.text
    assert "0102030405" not in caplog.text and "090708" not in caplog.text


@pytest.fixture
def sock_dir():
    # En macOS la ruta de un socket Unix no puede pasar de ~104 bytes y tmp_path suele pasarse.
    import shutil
    import tempfile
    folder = tempfile.mkdtemp(dir="/tmp")
    yield folder
    shutil.rmtree(folder, ignore_errors=True)


def test_socket_test_output_writes_relay_command(settings, db, sock_dir):
    from acceso.daemon_socket import request_daemon
    sock_path = os.path.join(sock_dir, "d.sock")
    settings = load_settings({"UART_PORT": "/dev/fake", "DB_PATH": str(settings.db_path),
                              "DAEMON_SOCKET": sock_path})
    reading = threading.Event()

    class ReadingSerial(FakeSerial):
        def read(self, size):
            reading.set()  # el daemon ya publicó su send en el RelayLink
            return super().read(size)

    port = ReadingSerial()
    stop, thread = start_daemon(settings, open_serial=lambda p, b: port)
    assert reading.wait(2)
    reply = request_daemon(sock_path, {"op": "test_output", "output": 1,
                                       "requested_by": "web local"})
    assert reply == {"ok": True}
    assert port.written == [build_relay_command(1, 3000)]
    row = db.execute("SELECT source, allowed, reason, credential_label, output_id"
                     " FROM access_logs").fetchone()
    assert tuple(row) == (5, 1, 0, "Prueba — web local", 1)
    stop.set()
    thread.join(2)
    assert not thread.is_alive()
    assert not os.path.exists(sock_path)


def test_daemon_sigue_sin_socket(settings, db, caplog):
    import logging

    def failing_factory(path, handler):
        raise OSError("No such file or directory")

    add_card(db, 111, add_holder(db), "Llavero")
    port = FakeSerial([card_frame(2, 111)])
    caplog.set_level(logging.WARNING)
    stop, thread = start_daemon(settings, open_serial=lambda p, b: port,
                                socket_server_factory=failing_factory)
    assert wait_for(lambda: port.written)
    stop.set()
    thread.join(2)
    assert not thread.is_alive()
    assert port.written == [build_relay_command(1, 3000)]
    assert "No se pudo crear el socket" in caplog.text


def test_daemon_purges_on_start(settings, db):
    called = threading.Event()
    calls = []

    def purge(conn, now):
        calls.append(now)
        called.set()
        return 2

    stop, thread = start_daemon(settings, open_serial=lambda p, b: FakeSerial(),
                                purge=purge, purge_interval_s=3600)
    assert called.wait(2)
    stop.set()
    thread.join(2)
    assert not thread.is_alive()
    assert len(calls) == 1 and calls[0] > 1_700_000_000


def test_socket_gsm_status(settings, db, sock_dir):
    from acceso.daemon_socket import request_daemon
    sock_path = os.path.join(sock_dir, "d.sock")
    settings = load_settings({"UART_PORT": "/dev/fake", "DB_PATH": str(settings.db_path),
                              "DAEMON_SOCKET": sock_path})
    opened = []
    port = FakeSerial()
    stop, thread = start_daemon(settings, open_serial=lambda p, b: port,
                                open_gsm=lambda p, b: opened.append(p))
    assert wait_for(lambda: os.path.exists(sock_path))
    reply = request_daemon(sock_path, {"op": "gsm_status"})
    assert reply == {"ok": True, "enabled": False, "port": "", "connected": False,
                     "registered": None, "signal": None}
    stop.set()
    thread.join(3)
    assert not thread.is_alive() and opened == []


def test_daemon_retention_purges_expired_qr(settings, db):
    holder_id = add_holder(db)
    old = int(time.time()) - 40 * 86400
    db.execute(
        "INSERT INTO qr_codes(holder_id, code, valid_from, valid_until, created_at, uuid,"
        " updated_at, origin) VALUES (?, 912345678, ?, ?, ?, 'u1', 1, 'local')",
        (holder_id, old - 100, old, old))
    stop, thread = start_daemon(settings, open_serial=lambda p, b: FakeSerial(),
                                purge=lambda conn, now: 0, purge_interval_s=3600)
    deadline = time.time() + 3
    while time.time() < deadline and db.execute("SELECT COUNT(*) FROM qr_codes").fetchone()[0]:
        time.sleep(0.05)
    stop.set()
    thread.join(2)
    assert db.execute("SELECT COUNT(*) FROM qr_codes").fetchone()[0] == 0
