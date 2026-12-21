"""Tests for the Station Control password gate."""

import http.client
import json
import queue
from contextlib import contextmanager

import pytest

from src.phone_control import PhoneControl, start_phone_server
from src.station_auth import (
    COOKIE_NAME,
    LoginThrottle,
    SessionSigner,
    client_address,
    password_matches,
    startup_message,
)

PASSWORD = "correct horse battery staple"


class FakeClock:
    def __init__(self, now: float = 1000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now


@contextmanager
def running(password=PASSWORD, **kwargs):
    commands: queue.Queue = queue.Queue()
    control = PhoneControl(commands)
    control.update("Fenway (D)", "GREEN-D", "")
    kwargs.setdefault("failure_delay", 0)
    server = start_phone_server(control, host="127.0.0.1", port=0, password=password, **kwargs)
    assert server is not None
    try:
        yield server.server_address[1], commands
    finally:
        server.shutdown()
        server.server_close()


def call(port, method, path, body=None, headers=None):
    """One request with no redirects. Returns (status, headers, body)."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        response = conn.getresponse()
        return response.status, response, response.read()
    finally:
        conn.close()


def login(port, password=PASSWORD, headers=None):
    return call(
        port,
        "POST",
        "/login",
        body=f"password={password}".encode("utf-8"),
        headers={"Content-Type": "application/x-www-form-urlencoded", **(headers or {})},
    )


def session_cookie_of(response) -> str:
    set_cookie = response.getheader("Set-Cookie")
    assert set_cookie and set_cookie.startswith(f"{COOKIE_NAME}=")
    return set_cookie.split(";", 1)[0]


# --- gate on: unauthenticated requests are rejected on every route ---------


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/"),
        ("GET", "/index.html"),
        ("GET", "/api/state"),
        ("GET", "/api/anything-else"),
        ("GET", "/nope"),
        ("POST", "/api/action"),
        ("POST", "/nope"),
        ("HEAD", "/"),
        ("PUT", "/api/action"),
        ("DELETE", "/api/action"),
    ],
)
def test_every_route_rejects_a_visitor_without_a_session(method, path):
    with running() as (port, commands):
        body = json.dumps({"key": "n"}).encode("utf-8") if method == "POST" else None
        status, response, payload = call(port, method, path, body=body)
        assert status in (303, 401)
        if status == 303:
            assert response.getheader("Location") == "/login"
        assert b"Fenway" not in payload
        assert b"Next station" not in payload
        assert commands.empty()


def test_api_routes_answer_401_not_a_redirect():
    with running() as (port, _commands):
        assert call(port, "GET", "/api/state")[0] == 401
        assert call(port, "POST", "/api/action", body=b'{"key": "n"}')[0] == 401


def test_forged_and_expired_cookies_are_rejected():
    clock = FakeClock()
    signer = SessionSigner(clock=clock, lifetime=60)
    with running(signer=signer) as (port, commands):
        for bad in (f"{COOKIE_NAME}=", f"{COOKIE_NAME}=1.2", f"{COOKIE_NAME}=9999999999999.abc"):
            assert call(port, "GET", "/api/state", headers={"Cookie": bad})[0] == 401
        _status, response, _body = login(port)
        cookie = session_cookie_of(response)
        assert call(port, "GET", "/api/state", headers={"Cookie": cookie})[0] == 200
        clock.now += 61
        assert call(port, "GET", "/api/state", headers={"Cookie": cookie})[0] == 401
        status, _r, _b = call(
            port,
            "POST",
            "/api/action",
            body=b'{"key": "n"}',
            headers={"Cookie": cookie},
        )
        assert status == 401
        assert commands.empty()


def test_a_cookie_from_another_server_is_rejected():
    with running() as (port_a, _), running() as (port_b, _):
        _s, response, _b = login(port_a)
        cookie = session_cookie_of(response)
        assert call(port_b, "GET", "/api/state", headers={"Cookie": cookie})[0] == 401


# --- login page ------------------------------------------------------------


def test_login_page_is_public_and_keeps_the_look():
    with running() as (port, _commands):
        status, response, body = call(port, "GET", "/login")
        page = body.decode("utf-8")
        assert status == 200
        assert response.getheader("Cache-Control") == "no-store"
        assert "Station Control" in page
        assert 'type="password"' in page
        assert 'action="/login"' in page
        assert "--panel-edge" in page
        assert "Fenway" not in page


def test_wrong_password_is_refused_and_sets_no_cookie():
    with running() as (port, _commands):
        status, response, body = login(port, "nope")
        assert status == 401
        assert response.getheader("Set-Cookie") is None
        assert b"Wrong password." in body
        assert call(port, "GET", "/api/state")[0] == 401


def test_empty_and_non_ascii_passwords_do_not_crash():
    with running() as (port, _commands):
        assert login(port, "")[0] == 401
        assert login(port, "%E2%82%AC%E2%82%AC")[0] == 401
        assert call(port, "POST", "/login", body=b"")[0] == 401


def test_password_compare_is_exact():
    assert password_matches("abc", "abc")
    assert not password_matches("abc", "abd")
    assert not password_matches("abc", "abc ")
    assert not password_matches("abc", "")
    assert password_matches("pässwörd", "pässwörd")


# --- authenticated: existing Station Control behavior still works -----------


def test_station_control_works_once_signed_in():
    with running() as (port, commands):
        status, response, _body = login(port)
        assert status == 303
        assert response.getheader("Location") == "/"
        cookie = session_cookie_of(response)
        auth = {"Cookie": cookie}

        status, _r, body = call(port, "GET", "/", headers=auth)
        page = body.decode("utf-8")
        assert status == 200
        for text in ("Next station", "Previous station", "Next line", "Subway", "Bus", "Preview arrival"):
            assert text in page

        status, _r, body = call(port, "GET", "/api/state", headers=auth)
        assert status == 200
        assert json.loads(body) == {
            "name": "Fenway (D)",
            "line": "GREEN-D",
            "label": "Green D",
            "status": "",
            "mode": "rail",
            "departures": [],
            "animations": True,
        }

        status, _r, _b = call(port, "POST", "/api/action", body=b'{"key": "t"}', headers=auth)
        assert status == 204
        assert commands.get_nowait() == "t"

        status, _r, _b = call(port, "POST", "/api/action", body=b'{"key": "v"}', headers=auth)
        assert status == 204
        assert commands.get_nowait() == "v"

        status, _r, _b = call(port, "POST", "/api/action", body=b'{"key": "q"}', headers=auth)
        assert status == 400
        assert commands.empty()

        assert call(port, "GET", "/nope", headers=auth)[0] == 404
        assert call(port, "GET", "/login", headers=auth)[0] == 303


def test_control_page_sends_signed_out_visitors_to_the_login_form():
    with running() as (port, _commands):
        _s, response, _b = login(port)
        _status, _r, body = call(port, "GET", "/", headers={"Cookie": session_cookie_of(response)})
        page = body.decode("utf-8")
        assert 'window.location.href = "/login"' in page


# --- cookie flags ------------------------------------------------------------


def test_cookie_is_httponly_samesite_and_not_secure_on_plain_http():
    with running() as (port, _commands):
        _s, response, _b = login(port)
        flags = response.getheader("Set-Cookie").split("; ")
        assert "HttpOnly" in flags
        assert "SameSite=Lax" in flags
        assert "Path=/" in flags
        assert any(flag.startswith("Max-Age=") for flag in flags)
        assert "Secure" not in flags


@pytest.mark.parametrize(
    "headers",
    [
        {"X-Forwarded-Proto": "https"},
        {"CF-Visitor": '{"scheme":"https"}'},
    ],
)
def test_cookie_is_secure_behind_the_https_tunnel(headers):
    with running() as (port, _commands):
        _s, response, _b = login(port, headers=headers)
        assert "Secure" in response.getheader("Set-Cookie").split("; ")


def test_cookie_stays_not_secure_when_tunnel_says_http():
    with running() as (port, _commands):
        _s, response, _b = login(port, headers={"CF-Visitor": '{"scheme":"http"}'})
        assert "Secure" not in response.getheader("Set-Cookie").split("; ")


# --- brute force slowdown ----------------------------------------------------


def test_repeated_wrong_passwords_lock_the_client_out_even_for_the_right_one():
    clock = FakeClock()
    throttle = LoginThrottle(max_failures=3, window=60, lockout=120, clock=clock)
    with running(throttle=throttle) as (port, _commands):
        for _ in range(3):
            assert login(port, "bad")[0] == 401
        status, response, body = login(port)
        assert status == 429
        assert int(response.getheader("Retry-After")) > 0
        assert response.getheader("Set-Cookie") is None
        assert b"Too many tries" in body
        clock.now += 121
        assert login(port)[0] == 303


def test_a_successful_login_resets_the_failure_count():
    throttle = LoginThrottle(max_failures=3, clock=FakeClock())
    with running(throttle=throttle) as (port, _commands):
        for _ in range(2):
            login(port, "bad")
        assert login(port)[0] == 303
        for _ in range(2):
            assert login(port, "bad")[0] == 401
        assert login(port)[0] == 303


def test_lockout_is_per_visitor_using_the_tunnel_header():
    throttle = LoginThrottle(max_failures=2, clock=FakeClock())
    with running(throttle=throttle) as (port, _commands):
        attacker = {"CF-Connecting-IP": "203.0.113.9"}
        owner = {"CF-Connecting-IP": "198.51.100.4"}
        for _ in range(2):
            login(port, "bad", headers=attacker)
        assert login(port, headers=attacker)[0] == 429
        assert login(port, headers=owner)[0] == 303


def test_failed_login_waits_before_answering(monkeypatch):
    from src import phone_control

    waits = []
    monkeypatch.setattr(phone_control.time, "sleep", waits.append)
    with running(failure_delay=0.75) as (port, _commands):
        login(port, "bad")
        assert waits == [0.75]
        waits.clear()
        login(port)
        assert waits == []


def test_throttle_ignores_the_tunnel_header_from_non_local_peers():
    assert client_address("127.0.0.1", {"CF-Connecting-IP": "203.0.113.9"}) == "203.0.113.9"
    assert client_address("192.168.0.50", {"CF-Connecting-IP": "203.0.113.9"}) == "192.168.0.50"
    assert client_address("127.0.0.1", {}) == "127.0.0.1"


# --- gate off: no password configured ----------------------------------------


@pytest.mark.parametrize("password", [None, ""])
def test_without_a_password_local_network_use_is_unchanged(password):
    with running(password=password) as (port, commands):
        status, _r, body = call(port, "GET", "/")
        assert status == 200 and b"Next station" in body
        assert call(port, "GET", "/api/state")[0] == 200
        assert call(port, "POST", "/api/action", body=b'{"key": "n"}')[0] == 204
        assert commands.get_nowait() == "n"
        assert call(port, "GET", "/login")[0] == 404


@pytest.mark.parametrize(
    "headers",
    [
        {"CF-Connecting-IP": "203.0.113.9"},
        {"CF-Ray": "abc123-BOS"},
        {"X-Forwarded-For": "203.0.113.9"},
        {"X-Forwarded-Host": "board.example.com"},
        {"Forwarded": "for=203.0.113.9"},
    ],
)
def test_without_a_password_tunnel_traffic_is_refused_on_every_route(headers):
    with running(password=None) as (port, commands):
        for method, path in (("GET", "/"), ("GET", "/api/state"), ("POST", "/api/action")):
            body = b'{"key": "n"}' if method == "POST" else None
            status, _r, payload = call(port, method, path, body=body, headers=headers)
            assert status == 403
            assert b"STATION_CONTROL_PASSWORD" in payload
        assert commands.empty()


# --- startup log ------------------------------------------------------------


def test_startup_message_is_loud_when_there_is_no_password():
    text = " ".join(startup_message(None))
    assert "STATION_CONTROL_PASSWORD" in text
    assert "NO password" in text
    assert "refuses" in text


def test_startup_message_warns_about_short_passwords():
    assert startup_message(PASSWORD) == ["Station Control: password protection is on."]
    assert any("shorter than" in line for line in startup_message("hunter2"))
    assert PASSWORD not in " ".join(startup_message(PASSWORD))
