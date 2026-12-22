from acceso.daemon_socket import DaemonUnavailable
from acceso.inputs import load_input_settings

STATUS = {"ok": True, "inputs": [{"input_id": 0, "state": "presence", "confirmed": True},
                                  {"input_id": 1, "state": "free", "confirmed": False}]}


def _daemon(calls, status=STATUS, down=False):
    def request(path, payload, timeout=7.0):
        calls.append(dict(payload))
        if down:
            raise DaemonUnavailable("El daemon no responde")
        return status if payload["op"] == "inputs_status" else {"ok": True}
    return request


def test_list_with_daemon(app, client, db):
    calls = []
    app.state.daemon_request = _daemon(calls)
    r = client.get("/api/inputs")
    assert r.status_code == 200
    assert r.json() == [
        {"input_id": 0, "mode": "button", "pulse_ms": 3000, "output_id": None, "debounce_ms": 50,
         "state": "presence", "confirmed": True},
        {"input_id": 1, "mode": "button", "pulse_ms": 3000, "output_id": None, "debounce_ms": 50,
         "state": "free", "confirmed": False}]


def test_list_daemon_down(app, client, db):
    app.state.daemon_request = _daemon([], down=True)
    data = client.get("/api/inputs").json()
    assert [(i["state"], i["confirmed"]) for i in data] == [("unknown", False)] * 2


def test_save_sensor_reloads(app, client, db):
    calls = []
    app.state.daemon_request = _daemon(calls)
    r = client.put("/api/inputs/1", json={"mode": "sensor", "pulse_ms": 2000, "output_id": 2,
                                          "debounce_ms": 200})
    assert r.status_code == 200
    assert r.json()["mode"] == "sensor" and r.json()["output_id"] == 2
    assert {"op": "inputs_reload"} in calls
    assert load_input_settings(db)[1].output_id == 2


def test_save_button_nulls_output(app, client, db):
    app.state.daemon_request = _daemon([])
    r = client.put("/api/inputs/0", json={"mode": "button", "pulse_ms": 1000, "output_id": 3,
                                          "debounce_ms": 50})
    assert r.status_code == 200 and r.json()["output_id"] is None


def test_save_works_with_daemon_down(app, client, db):
    app.state.daemon_request = _daemon([], down=True)
    r = client.put("/api/inputs/0", json={"mode": "button", "pulse_ms": 1000, "debounce_ms": 50})
    assert r.status_code == 200 and r.json()["state"] == "unknown"


def _put(client, **over):
    body = {"mode": "sensor", "pulse_ms": 3000, "output_id": 0, "debounce_ms": 200}
    body.update(over)
    return client.put("/api/inputs/0", json=body)


def test_validations(app, client, db):
    app.state.daemon_request = _daemon([])
    for over, text in (
        ({"mode": "otro"}, "El modo debe ser botón o sensor."),
        ({"output_id": None}, "Elige la salida que condiciona el sensor."),
        ({"output_id": 4}, "La salida debe ser S1, S2, S3 o S4."),
        ({"pulse_ms": 99}, "La duración del pulso debe ser de 100 a 65000 ms."),
        ({"pulse_ms": 65001}, "La duración del pulso debe ser de 100 a 65000 ms."),
        ({"debounce_ms": 19}, "El antirrebote debe ser de 20 a 2000 ms."),
        ({"debounce_ms": 2001}, "El antirrebote debe ser de 20 a 2000 ms."),
    ):
        r = _put(client, **over)
        assert r.status_code == 422 and r.json() == {"detail": text}, over
    assert client.put("/api/inputs/2", json={"mode": "button", "pulse_ms": 1000,
                                             "debounce_ms": 50}).status_code == 404
    assert load_input_settings(db)[0].mode == "button"


def test_requires_session(anon_client):
    assert anon_client.get("/api/inputs").status_code == 401
    assert anon_client.put("/api/inputs/0", json={}).status_code == 401


def test_save_waits_for_confirmation(app, client, db):
    # El ATmega confirma unos milisegundos después del reenvío: la respuesta no debe
    # llevar el "no confirmado" transitorio.
    estados = iter([False, False, True])
    calls = []

    def request(path, payload, timeout=7.0):
        calls.append(dict(payload))
        if payload["op"] != "inputs_status":
            return {"ok": True}
        ok = next(estados, True)
        return {"ok": True, "inputs": [{"input_id": 0, "state": "free", "confirmed": ok},
                                       {"input_id": 1, "state": "free", "confirmed": ok}]}
    app.state.daemon_request = request
    r = client.put("/api/inputs/0", json={"mode": "button", "pulse_ms": 4000, "debounce_ms": 50})
    assert r.status_code == 200 and r.json()["confirmed"] is True
    assert [c["op"] for c in calls].count("inputs_status") == 3


def test_save_gives_up_after_wait(app, client, db):
    app.state.inputs_confirm_wait = 0.1
    app.state.daemon_request = _daemon([], status={"ok": True, "inputs": [
        {"input_id": 0, "state": "unknown", "confirmed": False},
        {"input_id": 1, "state": "unknown", "confirmed": False}]})
    r = client.put("/api/inputs/0", json={"mode": "button", "pulse_ms": 4000, "debounce_ms": 50})
    assert r.status_code == 200 and r.json()["confirmed"] is False
