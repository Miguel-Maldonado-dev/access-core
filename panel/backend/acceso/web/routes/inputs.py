import time
from typing import Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from acceso.daemon_socket import DaemonUnavailable, request_daemon
from acceso.inputs import (INPUT_IDS, InputSetting, load_input_settings, save_input_setting)
from acceso.store.errors import Invalid, NotFound
from acceso.web.deps import get_conn

router = APIRouter(prefix="/api/inputs")

# Tras guardar, el daemon reenvía la configuración y el ATmega la confirma en unos 50 ms:
# se espera la confirmación hasta CONFIRM_WAIT_S para no mostrar un aviso falso de
# "no confirmó" mientras la respuesta va en camino.
CONFIRM_WAIT_S = 2.0
CONFIRM_POLL_S = 0.05


class InputIn(BaseModel):
    mode: str
    pulse_ms: int
    output_id: Optional[int] = None
    debounce_ms: int


def _ask(request: Request, payload: dict) -> Optional[dict]:
    # `app.state.daemon_request` permite sustituir al daemon en las pruebas.
    ask = getattr(request.app.state, "daemon_request", request_daemon)
    try:
        reply = ask(request.app.state.settings.daemon_socket, payload)
    except DaemonUnavailable:
        return None
    return reply if isinstance(reply, dict) and reply.get("ok") is True else None


def _list(request: Request, conn) -> list:
    reply = _ask(request, {"op": "inputs_status"})
    live = {}
    if reply is not None:
        for item in reply.get("inputs") or []:
            live[item.get("input_id")] = item
    result = []
    for s in load_input_settings(conn):
        item = live.get(s.input_id) or {}
        state = item.get("state")
        result.append({
            "input_id": s.input_id, "mode": s.mode, "pulse_ms": s.pulse_ms,
            "output_id": s.output_id, "debounce_ms": s.debounce_ms,
            "state": state if state in ("presence", "free") else "unknown",
            "confirmed": item.get("confirmed") is True,
        })
    return result


@router.get("")
def list_(request: Request, conn=Depends(get_conn)):
    return _list(request, conn)


@router.put("/{input_id}")
def update(input_id: int, body: InputIn, request: Request, conn=Depends(get_conn)):
    if input_id not in INPUT_IDS:
        raise NotFound("La entrada %d no existe." % (input_id + 1))
    if body.mode not in ("button", "sensor"):
        raise Invalid("El modo debe ser botón o sensor.")
    if not 100 <= body.pulse_ms <= 65000:
        raise Invalid("La duración del pulso debe ser de 100 a 65000 ms.")
    if not 20 <= body.debounce_ms <= 2000:
        raise Invalid("El antirrebote debe ser de 20 a 2000 ms.")
    if body.mode == "sensor":
        if body.output_id is None:
            raise Invalid("Elige la salida que condiciona el sensor.")
        if not 0 <= body.output_id <= 3:
            raise Invalid("La salida debe ser S1, S2, S3 o S4.")
        output_id = body.output_id
    else:
        output_id = None
    save_input_setting(conn, InputSetting(input_id, body.mode, body.pulse_ms, output_id,
                                          body.debounce_ms))
    conn.commit()
    if _ask(request, {"op": "inputs_reload"}) is None:
        return next(i for i in _list(request, conn) if i["input_id"] == input_id)
    # `app.state.inputs_confirm_wait` permite acortar la espera en las pruebas.
    deadline = time.monotonic() + getattr(request.app.state, "inputs_confirm_wait", CONFIRM_WAIT_S)
    while True:
        item = next(i for i in _list(request, conn) if i["input_id"] == input_id)
        if item["confirmed"] or time.monotonic() >= deadline:
            return item
        time.sleep(CONFIRM_POLL_S)
