"""Daemon de control de acceso: lee tramas del ATmega por UART y acciona los relevadores."""
import logging
import signal
import sys
import termios
import threading
import time
from typing import Any, Callable, Dict, Optional, Protocol

from .access import PinLockout, QrDebounce, handle_event
from .config import ConfigError, Settings, load_settings
from .constants import RECONNECT_SECONDS
from .daemon_socket import DaemonSocketServer
from .db import connect
from .inputs import InputConfigSync, InputMonitor
from .logs import purge_expired_qr, purge_old_logs
from .migrate import MigrationError, migrate
from .output_test import OutputTester, RelayLink
from .protocol import FrameParser, InputConfig, InputState, InvalidFrame
from .rf_listen import RfListener

log = logging.getLogger("acceso.daemon")

# pyserial lanza termios.error (que no es OSError) en flush() y a veces al leer.
_SERIAL_ERRORS = (OSError, termios.error)


class SerialPort(Protocol):
    def read(self, size: int) -> bytes: ...
    def write(self, data: bytes) -> int: ...
    def flush(self) -> None: ...
    def close(self) -> None: ...


def open_serial_port(port: str, baud: int) -> SerialPort:
    import serial

    return serial.Serial(port, baud, timeout=0.1, write_timeout=1)


def _make_send(port: SerialPort) -> Callable[[bytes], None]:
    def send(frame: bytes) -> None:
        try:
            port.write(frame)
            port.flush()
        except _SERIAL_ERRORS as exc:
            raise OSError("Error al escribir en el puerto serie: %s" % exc) from exc

    return send


def _serve(settings: Settings, conn, port: SerialPort, stop: threading.Event,
           pin_lockout: Optional[PinLockout] = None, relay: Optional[RelayLink] = None,
           rf_listener: Optional[RfListener] = None,
           input_monitor: Optional[InputMonitor] = None,
           input_sync: Optional[InputConfigSync] = None,
           clock: Callable[[], float] = time.monotonic) -> None:
    """Procesa tramas hasta `stop` o hasta que el puerto falle (lanza OSError/termios.error).

    Mientras el puerto está abierto, su `send` queda en `relay`: la prueba de salida (hilo del
    socket) escribe por el mismo candado que las aperturas.
    """
    parser = FrameParser()
    qr_debounce = QrDebounce()
    relay = relay or RelayLink()
    relay.set(_make_send(port))
    try:
        if input_sync is not None:
            input_sync.push_all(conn)
        while not stop.is_set():
            if input_sync is not None:
                input_sync.tick(conn, clock())
            data = port.read(64)
            if not data:
                continue
            for item in parser.feed(data):
                if isinstance(item, InvalidFrame):
                    # Nunca se registra el contenido: una trama de PIN lleva los dígitos.
                    log.warning("Trama inválida descartada (%s): cmd=%02X, %d bytes", item.reason,
                                item.raw[1] if len(item.raw) > 1 else 0, len(item.raw))
                    continue
                if isinstance(item, InputState):
                    if input_monitor is not None:
                        input_monitor.update(item, clock())
                    continue
                if isinstance(item, InputConfig):
                    if input_sync is not None:
                        input_sync.on_config(item)
                    continue
                handle_event(conn, item, relay.send, max_entries=settings.log_max_entries,
                             pin_lockout=pin_lockout, rf_listener=rf_listener,
                             qr_debounce=qr_debounce, input_monitor=input_monitor, clock=clock)
    finally:
        relay.set(None)


def _close_quietly(port: SerialPort) -> None:
    try:
        port.close()
    except _SERIAL_ERRORS:
        pass


def _start_socket_server(factory: Callable[..., Any], path: str,
                         handler: Callable[[Dict[str, Any]], Dict[str, Any]]) -> Optional[Any]:
    """Arranca el socket local; si no se puede (p. ej. falta la carpeta), el daemon sigue sin él."""
    try:
        server = factory(path, handler)
        server.start()
    except OSError as exc:
        log.warning("No se pudo crear el socket %s: %s. El daemon sigue sin pruebas de salida",
                    path, exc)
        return None
    return server


def _retention_loop(settings: Settings, stop: threading.Event, purge: Callable[..., int],
                    interval_s: float) -> None:
    """Purga los logs viejos al arrancar y luego cada `interval_s`, con su propia conexión."""
    conn = connect(settings.db_path)
    try:
        while not stop.is_set():
            try:
                deleted = purge(conn, time.time())
                if deleted:
                    log.info("Retención: %d logs antiguos borrados", deleted)
                expired = purge_expired_qr(conn, time.time())
                if expired:
                    log.info("Retención: %d QR vencidos borrados", expired)
            except Exception:
                # El hilo nunca debe morir: se registra y se reintenta en el siguiente ciclo.
                log.exception("No se pudo purgar los logs antiguos")
            if stop.wait(interval_s):
                break
    finally:
        conn.close()


def run_daemon(settings: Settings, stop: threading.Event, *,
               open_serial: Callable[[str, int], SerialPort] = open_serial_port,
               sleep: Callable[[float], None] = time.sleep,
               socket_server_factory: Callable[..., Any] = DaemonSocketServer,
               purge: Callable[..., int] = purge_old_logs,
               purge_interval_s: float = 86400,
               open_gsm: Callable[[str, int], SerialPort] = open_serial_port,
               clock: Callable[[], float] = time.monotonic) -> None:
    from .calls import CallAuthorizer  # import diferido: gsm importa este módulo
    from .gsm import GsmService

    conn = connect(settings.db_path)
    retention = threading.Thread(target=_retention_loop,
                                 args=(settings, stop, purge, purge_interval_s),
                                 name="log-retention", daemon=True)
    pin_lockout = PinLockout()
    relay = RelayLink()
    input_monitor = InputMonitor()
    input_sync = InputConfigSync(relay.send, input_monitor, clock)
    tester = OutputTester(settings.db_path, relay, settings.log_max_entries, clock=clock,
                          input_monitor=input_monitor)
    rf_listener = RfListener(settings.db_path)
    gsm = GsmService(settings,
                     CallAuthorizer(settings.db_path, tester.send_if_free,
                                    settings.log_max_entries, clock=clock,
                                    input_monitor=input_monitor),
                     open_port=open_gsm, sleep=stop.wait)
    gsm_thread = threading.Thread(target=gsm.run, args=(stop,), name="gsm", daemon=True)

    def dispatch(request: Dict[str, Any]) -> Dict[str, Any]:
        if request.get("op") == "listen_rf":
            return rf_listener.handle(request)
        if request.get("op") == "gsm_status":
            return gsm.handle(request)
        if request.get("op") == "inputs_status":
            return {"ok": True, "inputs": input_monitor.snapshot(clock())}
        if request.get("op") == "inputs_reload":
            reload_conn = connect(settings.db_path)
            try:
                input_sync.push_all(reload_conn)
            finally:
                reload_conn.close()
            return {"ok": True}
        return tester.handle(request)

    server = _start_socket_server(socket_server_factory, settings.daemon_socket, dispatch)
    try:
        retention.start()
        gsm_thread.start()
        while not stop.is_set():
            try:
                port = open_serial(settings.uart_port, settings.uart_baud)
            except _SERIAL_ERRORS as exc:
                log.warning("No se pudo abrir %s: %s. Reintento en %.0f s",
                            settings.uart_port, exc, RECONNECT_SECONDS)
                sleep(RECONNECT_SECONDS)
                continue
            log.info("Puerto %s abierto", settings.uart_port)
            try:
                _serve(settings, conn, port, stop, pin_lockout, relay, rf_listener,
                       input_monitor, input_sync, clock)
            except _SERIAL_ERRORS as exc:
                _close_quietly(port)
                log.warning("Error en el puerto serie: %s. Reconectando en %.0f s",
                            exc, RECONNECT_SECONDS)
                sleep(RECONNECT_SECONDS)
            finally:
                _close_quietly(port)
    finally:
        if server is not None:
            server.stop()
        conn.close()
        if retention.is_alive():
            retention.join(2)
        if gsm_thread.is_alive():
            gsm_thread.join(2)


def main() -> None:
    logging.basicConfig(stream=sys.stdout, level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    try:
        settings = load_settings(required=("UART_PORT",))
        migrate(settings.db_path)
    except (ConfigError, MigrationError) as exc:
        log.error("%s", exc)
        sys.exit(1)
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    log.info("Daemon iniciado")
    run_daemon(settings, stop, sleep=stop.wait)
    log.info("Daemon detenido")


if __name__ == "__main__":
    main()
