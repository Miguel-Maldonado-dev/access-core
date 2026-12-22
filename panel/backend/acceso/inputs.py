"""Entradas IN1/IN2 del ATmega: configuración local (input_settings) y estado de los sensores.

Una entrada en modo sensor condiciona su salida: las aperturas por tarjeta, PIN, QR, RF, remota
y llamada solo proceden con presencia reciente (≤ INPUT_STATE_TTL_S) y la configuración
confirmada por el ATmega. "Probar" no se condiciona.
"""
import logging
import sqlite3
import threading
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

from .protocol import (MODE_BUTTON, MODE_SENSOR, InputConfig, InputState,
                       build_input_config_command)

log = logging.getLogger("acceso.inputs")

INPUT_IDS = (0, 1)
MODES = ("button", "sensor")
INPUT_STATE_TTL_S = 15.0
CONFIRM_TIMEOUT_S = 2.0  # espera del 0x22 tras cada 0x21
CONFIRM_RETRIES = 3  # reintentos rápidos antes de pasar al ritmo lento
UNCONFIRMED_RETRY_S = 60.0  # reintento mientras la entrada siga sin confirmar

INPUT_SETTINGS_SQL = """CREATE TABLE IF NOT EXISTS input_settings (
  input_id INTEGER PRIMARY KEY CHECK(input_id IN (0,1)),
  mode TEXT NOT NULL CHECK(mode IN ('button','sensor')),
  pulse_ms INTEGER NOT NULL CHECK(pulse_ms BETWEEN 100 AND 65000),
  output_id INTEGER CHECK(output_id BETWEEN 0 AND 3),
  debounce_ms INTEGER NOT NULL CHECK(debounce_ms BETWEEN 20 AND 2000))"""

DEFAULT_INPUT_ROWS_SQL = ("INSERT OR IGNORE INTO input_settings(input_id, mode, pulse_ms, output_id,"
                          " debounce_ms) VALUES (0, 'button', 3000, NULL, 50), (1, 'button', 3000, NULL, 50)")


@dataclass(frozen=True)
class InputSetting:
    input_id: int
    mode: str
    pulse_ms: int
    output_id: Optional[int]
    debounce_ms: int


def load_input_settings(conn: sqlite3.Connection) -> List[InputSetting]:
    return [InputSetting(r[0], r[1], r[2], r[3], r[4]) for r in conn.execute(
        "SELECT input_id, mode, pulse_ms, output_id, debounce_ms FROM input_settings"
        " ORDER BY input_id")]


def save_input_setting(conn: sqlite3.Connection, setting: InputSetting) -> None:
    conn.execute(
        "INSERT INTO input_settings(input_id, mode, pulse_ms, output_id, debounce_ms)"
        " VALUES (?, ?, ?, ?, ?) ON CONFLICT(input_id) DO UPDATE SET mode=excluded.mode,"
        " pulse_ms=excluded.pulse_ms, output_id=excluded.output_id,"
        " debounce_ms=excluded.debounce_ms",
        (setting.input_id, setting.mode, setting.pulse_ms, setting.output_id,
         setting.debounce_ms))


class InputMonitor:
    """Último 0x14 de cada entrada (con su hora monotónica) y si su configuración está confirmada."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._states = {}  # type: Dict[int, tuple]
        self._confirmed = {}  # type: Dict[int, bool]

    def update(self, state: InputState, now: float) -> None:
        with self._lock:
            self._states[state.input_id] = (state.presence, now)

    def mark_confirmed(self, input_id: int, confirmed: bool) -> None:
        with self._lock:
            self._confirmed[input_id] = confirmed

    def _state(self, input_id: int, now: float) -> Optional[bool]:
        """True/False si el estado es reciente; None si nunca llegó o caducó."""
        entry = self._states.get(input_id)
        if entry is None:
            return None
        presence, at = entry
        if now - at > INPUT_STATE_TTL_S or at > now:
            return None
        return presence

    def presence_for_output(self, conn: sqlite3.Connection, output_id: int,
                            now: float) -> Optional[bool]:
        sensors = [r[0] for r in conn.execute(
            "SELECT input_id FROM input_settings WHERE mode = 'sensor' AND output_id = ?",
            (output_id,))]
        if not sensors:
            return None
        with self._lock:
            return any(self._confirmed.get(i, False) and self._state(i, now) is True
                       for i in sensors)

    def snapshot(self, now: float) -> List[dict]:
        with self._lock:
            result = []
            for i in INPUT_IDS:
                state = self._state(i, now)
                result.append({
                    "input_id": i,
                    "state": "unknown" if state is None else ("presence" if state else "free"),
                    "confirmed": self._confirmed.get(i, False),
                })
            return result


def presence_blocks(monitor: Optional[InputMonitor], conn: sqlite3.Connection, output_id: int,
                    now: float) -> bool:
    """Verdadero si un sensor condiciona la salida y no hay presencia (motivo 18)."""
    return monitor is not None and monitor.presence_for_output(conn, output_id, now) is False


def setting_to_config(setting: InputSetting) -> InputConfig:
    """La trama 0x21 de una fila: en modo botón la salida es la fija (IN1 → 0, IN2 → 1)."""
    if setting.mode == "sensor":
        mode, output = MODE_SENSOR, setting.output_id if setting.output_id is not None else 0
    else:
        mode, output = MODE_BUTTON, setting.input_id
    return InputConfig(setting.input_id, mode, output, setting.pulse_ms, setting.debounce_ms)


class InputConfigSync:
    """Manda la configuración de las entradas (0x21) y la confirma con el 0x22 del ATmega.

    Sin respuesta que coincida, reintenta a los 2 s hasta 3 veces y después cada 60 s mientras la
    entrada siga sin confirmar. Un fallo de escritura se registra y queda para el siguiente tick.
    """

    def __init__(self, send: Callable[[bytes], None], monitor: InputMonitor,
                 clock: Callable[[], float]) -> None:
        self._send = send
        self._monitor = monitor
        self._clock = clock
        self._lock = threading.Lock()
        self._expected = {}  # type: Dict[int, InputConfig]
        self._retries = {}  # type: Dict[int, int]
        self._next_at = {}  # type: Dict[int, Optional[float]]

    def _transmit(self, cfg: InputConfig) -> None:
        try:
            self._send(build_input_config_command(cfg))
        except OSError as exc:
            log.warning("No se pudo enviar la configuración de la entrada %d: %s",
                        cfg.input_id + 1, exc)

    def push_all(self, conn: sqlite3.Connection) -> None:
        now = self._clock()
        with self._lock:
            for setting in load_input_settings(conn):
                cfg = setting_to_config(setting)
                self._expected[cfg.input_id] = cfg
                self._retries[cfg.input_id] = 0
                self._next_at[cfg.input_id] = now + CONFIRM_TIMEOUT_S
                self._monitor.mark_confirmed(cfg.input_id, False)
                self._transmit(cfg)

    def on_config(self, cfg: InputConfig) -> None:
        with self._lock:
            expected = self._expected.get(cfg.input_id)
            if expected is not None and expected == cfg:
                self._monitor.mark_confirmed(cfg.input_id, True)
                self._next_at[cfg.input_id] = None
                return
            self._monitor.mark_confirmed(cfg.input_id, False)
            if expected is None:
                return
            if self._next_at.get(cfg.input_id) is None:
                # Estaba confirmada y el ATmega reporta otra cosa: se vuelve a mandar.
                self._retries[cfg.input_id] = 0
                self._next_at[cfg.input_id] = self._clock()
            log.warning("La entrada %d no coincide con la configuración guardada",
                        cfg.input_id + 1)

    def tick(self, conn: sqlite3.Connection, now: float) -> None:
        with self._lock:
            for input_id, cfg in self._expected.items():
                due = self._next_at.get(input_id)
                if due is None or now < due:
                    continue
                retries = self._retries.get(input_id, 0) + 1
                self._retries[input_id] = retries
                delay = CONFIRM_TIMEOUT_S if retries < CONFIRM_RETRIES else UNCONFIRMED_RETRY_S
                self._next_at[input_id] = now + delay
                if retries == CONFIRM_RETRIES:
                    log.warning("El ATmega no confirmó la entrada %d. Revisa que tenga el"
                                " firmware nuevo", input_id + 1)
                self._transmit(cfg)
