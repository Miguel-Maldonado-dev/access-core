"""Protocolo UART v2.3 con el ATmega: analizador de tramas y constructor de comandos."""
from dataclasses import dataclass
from typing import List, Union

SOF = 0xAA
EOF_MARKER = 0x55
CMD_CARD_READ = 0x10
CMD_RF_READ = 0x11
CMD_EXIT_BUTTON = 0x12
CMD_PIN_READ = 0x13
CMD_INPUT_STATE = 0x14
CMD_ACTIVATE_RELAY = 0x20
CMD_SET_INPUT_CONFIG = 0x21
CMD_INPUT_CONFIG = 0x22
CMD_QUERY_INPUT_CONFIG = 0x23

# Longitud total de la trama (SOF .. EOF) por comando.
FRAME_LENGTHS = {CMD_CARD_READ: 9, CMD_RF_READ: 8, CMD_EXIT_BUTTON: 5, CMD_PIN_READ: 12,
                 CMD_INPUT_STATE: 6, CMD_INPUT_CONFIG: 11}
MAX_READER = 3
MAX_EXIT_BUTTON = 1
MAX_RELAY = 3
MAX_PIN_DIGITS = 6
MAX_INPUT = 1
MODE_BUTTON = 0
MODE_SENSOR = 1
MIN_PULSE_MS, MAX_PULSE_MS = 100, 65000
MIN_DEBOUNCE_MS, MAX_DEBOUNCE_MS = 20, 2000


def checksum(data: bytes) -> int:
    result = 0
    for byte in data:
        result ^= byte
    return result


@dataclass(frozen=True)
class CardRead:
    reader: int
    code: int


@dataclass(frozen=True)
class RfRead:
    code: int


@dataclass(frozen=True)
class ExitButton:
    button: int


@dataclass(frozen=True)
class PinRead:
    reader: int
    pin: str


@dataclass(frozen=True)
class InputState:
    input_id: int
    presence: bool


@dataclass(frozen=True)
class InputConfig:
    input_id: int
    mode: int
    output_id: int
    pulse_ms: int
    debounce_ms: int


@dataclass(frozen=True)
class InvalidFrame:
    raw: bytes
    reason: str


Event = Union[CardRead, RfRead, ExitButton, PinRead, InputState, InputConfig]


def _decode_pin(raw: bytes) -> Union[PinRead, InvalidFrame]:
    reader, length, digits = raw[2], raw[3], raw[4:10]
    if reader > MAX_READER:
        return InvalidFrame(raw, "lector %d fuera de rango" % reader)
    if not 1 <= length <= MAX_PIN_DIGITS:
        return InvalidFrame(raw, "longitud de PIN %d fuera de rango" % length)
    if any(d > 9 for d in digits[:length]):
        return InvalidFrame(raw, "dígito de PIN fuera de rango")
    if any(digits[length:]):
        return InvalidFrame(raw, "relleno de PIN distinto de cero")
    return PinRead(reader, "".join(str(d) for d in digits[:length]))


def _decode_input_state(raw: bytes) -> Union[InputState, InvalidFrame]:
    input_id, state = raw[2], raw[3]
    if input_id > MAX_INPUT:
        return InvalidFrame(raw, "entrada %d fuera de rango" % input_id)
    if state > 1:
        return InvalidFrame(raw, "estado de entrada %d fuera de rango" % state)
    return InputState(input_id, state == 1)


def _config_error(input_id: int, mode: int, output_id: int, pulse_ms: int, debounce_ms: int) -> str:
    if not 0 <= input_id <= MAX_INPUT:
        return "entrada %d fuera de rango" % input_id
    if mode not in (MODE_BUTTON, MODE_SENSOR):
        return "modo %d fuera de rango" % mode
    if not 0 <= output_id <= MAX_RELAY:
        return "salida %d fuera de rango" % output_id
    if not MIN_PULSE_MS <= pulse_ms <= MAX_PULSE_MS:
        return "duración %d fuera de rango" % pulse_ms
    if not MIN_DEBOUNCE_MS <= debounce_ms <= MAX_DEBOUNCE_MS:
        return "antirrebote %d fuera de rango" % debounce_ms
    return ""


def _decode_input_config(raw: bytes) -> Union[InputConfig, InvalidFrame]:
    pulse_ms = int.from_bytes(raw[5:7], "big")
    debounce_ms = int.from_bytes(raw[7:9], "big")
    error = _config_error(raw[2], raw[3], raw[4], pulse_ms, debounce_ms)
    if error:
        return InvalidFrame(raw, error)
    return InputConfig(raw[2], raw[3], raw[4], pulse_ms, debounce_ms)


def _decode(raw: bytes) -> Union[Event, InvalidFrame]:
    if raw[-1] != EOF_MARKER:
        return InvalidFrame(raw, "eof")
    if checksum(raw[1:-2]) != raw[-2]:
        return InvalidFrame(raw, "checksum")
    cmd = raw[1]
    if cmd == CMD_CARD_READ:
        reader = raw[2]
        if reader > MAX_READER:
            return InvalidFrame(raw, "lector %d fuera de rango" % reader)
        return CardRead(reader, int.from_bytes(raw[3:7], "big"))
    if cmd == CMD_RF_READ:
        return RfRead(int.from_bytes(raw[2:6], "big"))
    if cmd == CMD_PIN_READ:
        return _decode_pin(raw)
    if cmd == CMD_INPUT_STATE:
        return _decode_input_state(raw)
    if cmd == CMD_INPUT_CONFIG:
        return _decode_input_config(raw)
    button = raw[2]
    if button > MAX_EXIT_BUTTON:
        return InvalidFrame(raw, "botón de salida %d fuera de rango" % button)
    return ExitButton(button)


class FrameParser:
    def __init__(self) -> None:
        self._buf = bytearray()
        self._length = 0

    def feed(self, data: bytes) -> List[Union[Event, InvalidFrame]]:
        out: List[Union[Event, InvalidFrame]] = []
        pending = bytearray(data)
        while pending:
            byte = pending.pop(0)
            if not self._buf:
                if byte == SOF:
                    self._buf.append(byte)
                continue
            if len(self._buf) == 1:
                if byte in FRAME_LENGTHS:
                    self._buf.append(byte)
                    self._length = FRAME_LENGTHS[byte]
                elif byte != SOF:
                    self._buf.clear()
                continue
            self._buf.append(byte)
            if len(self._buf) == self._length:
                raw = bytes(self._buf)
                self._buf.clear()
                result = _decode(raw)
                out.append(result)
                if isinstance(result, InvalidFrame) and result.reason in ("eof", "checksum"):
                    # Trama truncada: re-escanear tras el SOF original por el siguiente inicio.
                    start = raw.find(SOF, 1)
                    if start != -1:
                        pending[0:0] = raw[start:]
        return out


def build_relay_command(relay: int, duration_ms: int) -> bytes:
    if not 0 <= relay <= MAX_RELAY or not 0 <= duration_ms <= 0xFFFF:
        raise ValueError("Salida o duración inválida.")
    body = bytes((CMD_ACTIVATE_RELAY, relay)) + duration_ms.to_bytes(2, "big")
    return bytes((SOF,)) + body + bytes((checksum(body), EOF_MARKER))


def build_input_config_command(cfg: InputConfig) -> bytes:
    error = _config_error(cfg.input_id, cfg.mode, cfg.output_id, cfg.pulse_ms, cfg.debounce_ms)
    if error:
        raise ValueError("Configuración de entrada inválida: %s." % error)
    body = (bytes((CMD_SET_INPUT_CONFIG, cfg.input_id, cfg.mode, cfg.output_id))
            + cfg.pulse_ms.to_bytes(2, "big") + cfg.debounce_ms.to_bytes(2, "big"))
    return bytes((SOF,)) + body + bytes((checksum(body), EOF_MARKER))


def build_input_config_query(input_id: int) -> bytes:
    if not 0 <= input_id <= MAX_INPUT:
        raise ValueError("Entrada inválida.")
    body = bytes((CMD_QUERY_INPUT_CONFIG, input_id))
    return bytes((SOF,)) + body + bytes((checksum(body), EOF_MARKER))
