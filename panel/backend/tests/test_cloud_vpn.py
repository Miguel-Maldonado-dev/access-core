import socket

import httpx

from acceso.cloud import vpn
from acceso.cloud.api import CloudApi
from acceso.cloud.identity import Identity


def test_missing_interface_returns_none():
    assert vpn.vpn_ip("noexiste0") is None


def test_returns_the_address_from_ioctl(monkeypatch):
    reply = bytes(20) + socket.inet_aton("10.66.0.10") + bytes(232)
    monkeypatch.setattr(vpn.fcntl, "ioctl", lambda fd, req, arg: reply)
    assert vpn.vpn_ip() == "10.66.0.10"


def test_ioctl_failure_returns_none(monkeypatch):
    def boom(fd, req, arg):
        raise OSError("sin dirección")

    monkeypatch.setattr(vpn.fcntl, "ioctl", boom)
    assert vpn.vpn_ip() is None


def _api():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"status": "active"})

    return CloudApi("https://nube.example.com", transport=httpx.MockTransport(handler)), seen


def test_authenticated_request_carries_the_vpn_ip(monkeypatch):
    monkeypatch.setattr("acceso.cloud.api.vpn_ip", lambda: "10.66.0.10")
    api, seen = _api()
    api.authenticate("PNL-0123-4ABC", "T" * 43)
    api.link_state()
    assert seen[0].headers["x-acc-vpn-ip"] == "10.66.0.10"


def test_authenticated_request_sends_dash_without_vpn(monkeypatch):
    monkeypatch.setattr("acceso.cloud.api.vpn_ip", lambda: None)
    api, seen = _api()
    api.authenticate("PNL-0123-4ABC", "T" * 43)
    api.link_state()
    assert seen[0].headers["x-acc-vpn-ip"] == "-"


def test_unauthenticated_request_has_no_vpn_header(monkeypatch):
    monkeypatch.setattr("acceso.cloud.api.vpn_ip", lambda: "10.66.0.10")
    api, seen = _api()
    api.register(Identity("PNL-0123-4ABC", "K7M2Q9XB", "ab" * 32), {"software_version": "1", "schema_version": 9})
    assert "x-acc-vpn-ip" not in seen[0].headers
