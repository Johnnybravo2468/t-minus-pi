"""Phone controls for the LED board on the local network.

A small web page has the same buttons as the keyboard: previous, next, and
next line, plus a subway/bus switch. The labels follow whichever mode is on
screen. While the program is running the page answers at one
fixed name, ``http://t-minus-pi.local:8080``, even when the Pi's numeric
address changes. Any phone on the same network can open it.

Set ``STATION_CONTROL_PASSWORD`` and every route, including the page, needs a
login (see ``src/station_auth.py``). That is what makes it reasonable to reach
through a Cloudflare Tunnel. Without a password the page answers on the local
network only and refuses tunnel or proxy traffic.
"""

from __future__ import annotations

import json
import queue
import shutil
import socket
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional
from urllib.parse import parse_qs, urlparse

from src.station_auth import (
    PASSWORD_ENV,
    LoginThrottle,
    SessionSigner,
    client_address,
    came_through_proxy,
    is_https_request,
    is_local_network,
    password_matches,
    read_cookie,
    session_cookie,
)

# Bookmark this. The name is announced only while this program is running.
STABLE_HOST = "t-minus-pi.local"
# Held so the announcer is not garbage-collected while the board is up.
_ANNOUNCER = None

# Keys the page is allowed to send. Quit stays on the keyboard so a tap
# cannot shut the board down.
PHONE_KEYS = {"n", "p", "t", "b", "v", "e"}

PAGE_HEAD = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
  <title>t-minus-pi</title>
  <style>
    :root {
      --bg: #0c0e12;
      --panel: #161a22;
      --panel-edge: #2a3140;
      --text: #f3f6fa;
      --muted: #b7c0ce;
      --chip: #243044;
      --btn: #242b38;
      --btn-hover: #2d3646;
      --accent: #1f9d55;
      --accent-ink: #ffffff;
      --fault: #ffb020;
      --line: #7dcea0;
    }
    * { box-sizing: border-box; }
    html, body { margin: 0; min-height: 100%; }
    body {
      min-height: 100dvh;
      display: flex;
      justify-content: center;
      align-items: flex-start;
      padding: max(1.1rem, env(safe-area-inset-top)) 1rem
               max(1.4rem, env(safe-area-inset-bottom));
      background:
        radial-gradient(1200px 480px at 50% -10%, #1a2433 0%, transparent 60%),
        var(--bg);
      color: var(--text);
      font-family: "Segoe UI", system-ui, -apple-system, sans-serif;
    }
    body.line-green { --line: #3dcc7a; --accent: #1f9d55; }
    body.line-red { --line: #ff6b61; --accent: #d32f2f; }
    body.line-orange { --line: #ffb14a; --accent: #c56a00; }
    body.line-blue { --line: #6ea8ff; --accent: #2563eb; }
    body.line-commuter { --line: #d4a0cc; --accent: #8b3d7a; }
    body.bus, body.line-bus {
      --line: #ffd24a;
      --accent: #ffc72c;
      --accent-ink: #1a1404;
    }
    .panel {
      width: min(100%, 26.5rem);
      margin-top: 0.4rem;
      padding: 1.25rem 1.15rem 1.2rem;
      background: var(--panel);
      border: 1px solid var(--panel-edge);
      border-radius: 22px;
      box-shadow: 0 18px 40px rgba(0, 0, 0, 0.35);
    }
    .panel::before {
      content: "";
      display: block;
      height: 4px;
      margin: -1.25rem -1.15rem 1.15rem;
      border-radius: 22px 22px 0 0;
      background: var(--line);
    }
    header { padding: 0 0.15rem 0.2rem; }
    .eyebrow {
      margin: 0;
      color: var(--muted);
      font-size: 0.78rem;
      font-weight: 600;
      letter-spacing: 0.14em;
      text-transform: uppercase;
    }
    h1 {
      margin: 0.4rem 0 0;
      font-size: clamp(1.85rem, 6vw, 2.25rem);
      line-height: 1.12;
      letter-spacing: -0.03em;
      font-weight: 700;
    }
    #detail {
      display: inline-flex;
      align-items: center;
      margin: 0.7rem 0 0;
      min-height: 1.7em;
      padding: 0.22rem 0.7rem;
      border-radius: 999px;
      background: color-mix(in srgb, var(--line) 18%, var(--chip));
      color: var(--line);
      font-size: 0.98rem;
      font-weight: 600;
    }
    #detail:empty { display: none; }
    #status {
      margin: 0.65rem 0 0;
      min-height: 0;
      color: var(--fault);
      font-size: 0.95rem;
      font-weight: 700;
      letter-spacing: 0.04em;
    }
    #status:empty { display: none; }
    .modes {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 0.35rem;
      margin: 1.15rem 0 0.85rem;
      padding: 0.28rem;
      background: #10141c;
      border: 1px solid var(--panel-edge);
      border-radius: 16px;
    }
    .modes button {
      margin: 0;
      min-height: 2.85rem;
      background: transparent;
      color: var(--muted);
      font-size: 1.05rem;
      font-weight: 600;
    }
    .modes button:hover { background: #1a2130; color: var(--text); }
    .modes button.active,
    .modes button.active:hover {
      background: var(--accent);
      color: var(--accent-ink);
    }
    .actions { display: grid; gap: 0.65rem; }
    .step {
      display: grid;
      gap: 0.65rem;
    }
    button {
      display: block;
      width: 100%;
      margin: 0;
      min-height: 3.35rem;
      padding: 0.9rem 0.8rem;
      border: 0;
      border-radius: 14px;
      background: var(--btn);
      color: var(--text);
      font: inherit;
      font-size: 1.12rem;
      font-weight: 600;
      cursor: pointer;
      touch-action: manipulation;
      -webkit-tap-highlight-color: transparent;
    }
    button:hover { background: var(--btn-hover); }
    button:active { transform: translateY(1px); }
    button:focus-visible {
      outline: 2px solid #f3f6fa;
      outline-offset: 2px;
    }
    button.primary {
      background: var(--accent);
      color: var(--accent-ink);
    }
    button.primary:hover { filter: brightness(1.08); background: var(--accent); }
    #line { color: var(--muted); }
    form { display: grid; gap: 0.65rem; margin-top: 1.15rem; }
    input[type="password"] {
      width: 100%;
      min-height: 3.35rem;
      padding: 0.9rem 0.8rem;
      border: 1px solid var(--panel-edge);
      border-radius: 14px;
      background: #10141c;
      color: var(--text);
      font: inherit;
      font-size: 1.12rem;
    }
    input[type="password"]:focus-visible {
      outline: 2px solid #f3f6fa;
      outline-offset: 2px;
    }
    .etas {
      margin: 1.05rem 0 0;
      padding: 0.85rem 0.15rem 0;
      border-top: 1px solid var(--panel-edge);
    }
    .etas h2 {
      margin: 0.7rem 0 0.35rem;
      color: var(--muted);
      font-size: 0.78rem;
      font-weight: 700;
      letter-spacing: 0.12em;
      text-transform: uppercase;
    }
    .etas h2:first-child { margin-top: 0; }
    .eta-row {
      display: flex;
      justify-content: space-between;
      gap: 0.8rem;
      padding: 0.28rem 0;
      font-size: 1.02rem;
    }
    .eta-row .dest { color: var(--text); }
    .eta-row .eta { color: #ffd24a; font-weight: 700; white-space: nowrap; }
    .eta-empty { margin: 0.2rem 0 0.4rem; color: var(--muted); }
    .anim {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 0.65rem;
      margin: 1.05rem 0 0;
    }
    @media (min-width: 720px) {
      body { align-items: center; padding-top: 2rem; padding-bottom: 2rem; }
      .panel { margin-top: 0; padding: 1.45rem 1.35rem 1.35rem; }
      .panel::before { margin: -1.45rem -1.35rem 1.25rem; }
    }
  </style>
</head>
"""

PAGE = PAGE_HEAD + """<body>
  <main class="panel">
    <header>
      <p class="eyebrow">t-minus-pi</p>
      <h1 id="station">Loading…</h1>
      <p id="detail"></p>
      <p id="status" role="status"></p>
    </header>
    <div class="modes" role="group" aria-label="Service">
      <button type="button" id="subway" class="active" aria-pressed="true" onclick="choose('rail')">Subway</button>
      <button type="button" id="bus" aria-pressed="false" onclick="choose('bus')">Bus</button>
    </div>
    <div class="actions">
      <div class="step">
        <button type="button" id="prev" onclick="act('p')">Previous station</button>
        <button class="primary" type="button" id="next" onclick="act('n')">Next station</button>
      </div>
      <button type="button" id="line" onclick="act('t')">Next line</button>
    </div>
    <section class="etas" aria-label="Departures">
      <h2>Inbound</h2>
      <div id="inbound"></div>
      <h2>Outbound</h2>
      <div id="outbound"></div>
    </section>
    <div class="anim">
      <button type="button" id="preview" onclick="act('v')">Preview arrival</button>
      <button type="button" id="anim-toggle" onclick="act('e')">Animations on</button>
    </div>
  </main>
  <script>
    let currentMode = "rail";
    function lineClass(line, bus) {
      if (bus) return "bus line-bus";
      const text = (line || "").toUpperCase();
      if (text.startsWith("GREEN")) return "line-green";
      if (text.startsWith("RED")) return "line-red";
      if (text.startsWith("ORANGE")) return "line-orange";
      if (text.startsWith("BLUE")) return "line-blue";
      if (text.startsWith("COMMUTER")) return "line-commuter";
      return "";
    }
    function paint(state) {
      const bus = state.mode === "bus";
      currentMode = bus ? "bus" : "rail";
      document.body.className = lineClass(state.line, bus);
      document.getElementById("station").textContent = state.name || "…";
      document.getElementById("detail").textContent = state.label || state.line || "";
      document.getElementById("status").textContent = state.status || "";
      document.getElementById("subway").className = bus ? "" : "active";
      document.getElementById("bus").className = bus ? "active" : "";
      document.getElementById("subway").setAttribute("aria-pressed", bus ? "false" : "true");
      document.getElementById("bus").setAttribute("aria-pressed", bus ? "true" : "false");
      document.getElementById("prev").textContent = bus ? "Previous stop" : "Previous station";
      document.getElementById("next").textContent = bus ? "Next stop" : "Next station";
      document.getElementById("line").textContent = bus ? "Next route" : "Next line";
      paintEtas(state.departures || []);
      const on = state.animations !== false;
      document.getElementById("anim-toggle").textContent = on ? "Animations on" : "Animations off";
    }
    function paintEtas(rows) {
      const inbound = document.getElementById("inbound");
      const outbound = document.getElementById("outbound");
      inbound.innerHTML = "";
      outbound.innerHTML = "";
      const add = (box, row) => {
        const line = document.createElement("div");
        line.className = "eta-row";
        const dest = document.createElement("span");
        dest.className = "dest";
        dest.textContent = row.destination || "";
        const eta = document.createElement("span");
        eta.className = "eta";
        eta.textContent = row.eta || "";
        line.appendChild(dest);
        line.appendChild(eta);
        box.appendChild(line);
      };
      const ins = rows.filter((row) => row.direction === "Inbound");
      const outs = rows.filter((row) => row.direction === "Outbound");
      if (!ins.length) inbound.innerHTML = '<p class="eta-empty">No inbound times</p>';
      else ins.forEach((row) => add(inbound, row));
      if (!outs.length) outbound.innerHTML = '<p class="eta-empty">No outbound times</p>';
      else outs.forEach((row) => add(outbound, row));
    }
    function signedOut(response) {
      if (response.status !== 401) return false;
      window.location.href = "/login";
      return true;
    }
    async function refresh() {
      const response = await fetch("/api/state");
      if (signedOut(response)) return;
      paint(await response.json());
    }
    async function act(key) {
      const response = await fetch("/api/action", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({key})
      });
      if (signedOut(response)) return;
      setTimeout(refresh, 400);
      setTimeout(refresh, 1200);
    }
    function choose(mode) {
      if (mode !== currentMode) act("b");
    }
    refresh();
    setInterval(refresh, 2000);
  </script>
</body>
</html>
"""

LOGIN_NOTICES = {
    "wrong": "Wrong password.",
    "locked": "Too many tries. Wait a few minutes.",
}


def login_page(notice: str = "") -> str:
    """The password form, in the same look as the control page."""
    message = LOGIN_NOTICES.get(notice, "")
    return PAGE_HEAD + f"""<body>
  <main class="panel">
    <header>
      <p class="eyebrow">t-minus-pi</p>
      <h1>Station Control</h1>
      <p id="status" role="status">{message}</p>
    </header>
    <form method="post" action="/login">
      <input type="password" name="password" autocomplete="current-password"
             placeholder="Password" aria-label="Password" autofocus required>
      <button class="primary" type="submit">Sign in</button>
    </form>
  </main>
</body>
</html>
"""


def line_label(line: str, mode: str = "rail") -> str:
    """Short name for the phone, such as ``Green D`` or ``Route 47``."""
    text = (line or "").upper()
    if mode == "bus" or text.startswith("BUS-") or text == "BUS":
        number = text.split("-", 1)[1] if "-" in text else ""
        return f"Route {number}" if number else "Bus"
    if text.startswith("GREEN-") and len(text) == 7 and text[-1].isalpha():
        return f"Green {text[-1]}"
    names = {
        "RED": "Red Line",
        "ORANGE": "Orange Line",
        "BLUE": "Blue Line",
        "COMMUTER": "Commuter rail",
    }
    return names.get(text, line)


class PhoneControl:
    """Shared station label and the queue of button presses."""

    def __init__(self, commands: queue.Queue):
        self.commands = commands
        self._lock = threading.Lock()
        self.name = ""
        self.line = ""
        self.status = ""
        self.mode = "rail"
        self.departures: list = []
        self.animations = True

    def update(
        self,
        name: str,
        line: str,
        status: str,
        mode: str = "rail",
        departures: Optional[list] = None,
        animations: Optional[bool] = None,
    ) -> None:
        with self._lock:
            self.name = name
            self.line = line
            self.status = status
            self.mode = mode or "rail"
            if departures is not None:
                self.departures = list(departures)
            if animations is not None:
                self.animations = bool(animations)

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "name": self.name,
                "line": self.line,
                "label": line_label(self.line, self.mode),
                "status": self.status,
                "mode": self.mode,
                "departures": list(self.departures),
                "animations": self.animations,
            }

    def press(self, key: str) -> bool:
        """Queue a button press. Unknown keys are ignored."""
        cleaned = (key or "").strip().lower()
        if cleaned not in PHONE_KEYS:
            return False
        self.commands.put(cleaned)
        return True


def phone_url(port: int = 8080) -> str:
    """The address that stays the same across reboots and DHCP changes."""
    return f"http://{STABLE_HOST}:{port}"


def _is_private(ip: str) -> bool:
    parts = ip.split(".")
    if len(parts) != 4:
        return False
    try:
        octets = [int(part) for part in parts]
    except ValueError:
        return False
    if any(octet < 0 or octet > 255 for octet in octets):
        return False
    if octets[0] == 10:
        return True
    if octets[0] == 192 and octets[1] == 168:
        return True
    return octets[0] == 172 and 16 <= octets[1] <= 31


def _routed_ipv4() -> Optional[str]:
    """Source address the kernel would use to reach the wider network."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except OSError:
        return None
    finally:
        sock.close()


def interface_ipv4_addresses() -> list[str]:
    """IPv4 addresses currently assigned to real interfaces."""
    try:
        import fcntl
    except ImportError:
        return []
    found: list[str] = []
    try:
        names = socket.if_nameindex()
    except OSError:
        return found
    for _index, name in names:
        if name == "lo":
            continue
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            packed = fcntl.ioctl(
                sock.fileno(),
                0x8915,  # SIOCGIFADDR
                struct.pack("256s", name.encode("utf-8")[:15]),
            )
        except OSError:
            continue
        finally:
            sock.close()
        found.append(socket.inet_ntoa(packed[20:24]))
    return found


def preferred_lan_ip(addresses: Optional[list[str]] = None) -> Optional[str]:
    """Address a phone on the home network can reach. Loopback is never chosen."""
    routed = None
    if addresses is None:
        routed = _routed_ipv4()
        addresses = list(interface_ipv4_addresses())
        if routed and routed not in addresses:
            addresses.insert(0, routed)
    private = [ip for ip in addresses if _is_private(ip)]
    if routed and routed in private:
        return routed
    if private:
        return private[0]
    for ip in addresses:
        if ip and not ip.startswith("127.") and ip != "0.0.0.0":
            return ip
    return None


def lan_ip() -> str:
    """Best-guess address a phone on the same network can use to reach the Pi."""
    return preferred_lan_ip() or "127.0.0.1"


def stable_service(port: int, address: str):
    """mDNS record that points the fixed name at this machine."""
    from zeroconf import ServiceInfo

    return ServiceInfo(
        "_http._tcp.local.",
        "T-Minus Pi._http._tcp.local.",
        addresses=[socket.inet_aton(address)],
        port=port,
        server=f"{STABLE_HOST}.",
        properties={"path": "/"},
    )


def avahi_publish_command(address: str) -> Optional[list[str]]:
    """Command that asks the Pi's Avahi daemon to publish the fixed name."""
    if shutil.which("avahi-publish"):
        return ["avahi-publish", "-a", "-R", STABLE_HOST, address]
    if shutil.which("avahi-publish-address"):
        return ["avahi-publish-address", "-R", STABLE_HOST, address]
    return None


def _announce_with_zeroconf(port: int, address: str) -> tuple[bool, str]:
    global _ANNOUNCER
    try:
        from zeroconf import IPVersion, Zeroconf
    except ImportError:
        return False, "zeroconf is not installed"
    announcer = None
    try:
        announcer = Zeroconf(ip_version=IPVersion.V4Only)
        announcer.register_service(stable_service(port, address))
    except Exception as exc:
        if announcer is not None:
            announcer.close()
        return False, str(exc)
    _ANNOUNCER = announcer
    return True, ""


def _announce_with_avahi(address: str) -> tuple[bool, str]:
    """Publish through Avahi when it already owns the mDNS port."""
    global _ANNOUNCER
    import subprocess
    import time

    command = avahi_publish_command(address)
    if command is None:
        return False, "avahi-publish is not installed"
    proc = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    time.sleep(0.4)
    if proc.poll() is not None:
        detail = proc.stderr.read().decode("utf-8", "replace").strip() if proc.stderr else ""
        return False, detail or "avahi-publish exited"
    _ANNOUNCER = proc
    return True, ""


def advertise_stable_name(port: int, address: str) -> bool:
    """Tell the local network that ``t-minus-pi.local`` is this Pi, until exit."""
    # On the Pi, Avahi already owns multicast DNS. Publish through it when
    # the helper is installed, and use the Python announcer otherwise.
    avahi_error = ""
    if avahi_publish_command(address):
        ok, avahi_error = _announce_with_avahi(address)
        if ok:
            return True
    ok, zeroconf_error = _announce_with_zeroconf(port, address)
    if ok:
        return True
    if avahi_error:
        print(f"Phone name was not announced: {avahi_error}", flush=True)
    print(f"Phone name was not announced: {zeroconf_error}", flush=True)
    if "Address already in use" in zeroconf_error or "Errno 98" in zeroconf_error:
        print("Install the Pi helper with: sudo apt install -y avahi-utils", flush=True)
    else:
        print("Install it once with: .venv/bin/pip install zeroconf", flush=True)
    return False


def start_phone_server(
    control: PhoneControl,
    host: str = "0.0.0.0",
    port: int = 8080,
    password: Optional[str] = None,
    throttle: Optional[LoginThrottle] = None,
    signer: Optional[SessionSigner] = None,
    failure_delay: float = 1.0,
) -> Optional[ThreadingHTTPServer]:
    """Serve the button page in a background thread. Returns None if the port is taken.

    With a ``password`` every route needs a login. Without one the page answers
    on the local network as before and refuses tunnel or proxy traffic.
    """
    throttle = throttle or LoginThrottle()
    signer = signer or SessionSigner()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args) -> None:
            return

        def _peer(self) -> str:
            return self.client_address[0]

        def _send(
            self,
            status: int,
            body: bytes,
            content_type: str,
            headers: Optional[dict] = None,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def _redirect(self, location: str, headers: Optional[dict] = None) -> None:
            self._send(303, b"", "text/plain", {"Location": location, **(headers or {})})

        def _authenticated(self) -> bool:
            return signer.valid(read_cookie(self.headers.get("Cookie", "")))

        def _allowed(self, path: str) -> bool:
            """True when the request may proceed. Otherwise the reply is already sent."""
            if password:
                if self._authenticated():
                    return True
                if self.command in ("GET", "HEAD") and not path.startswith("/api/"):
                    self._redirect("/login")
                else:
                    self._send(401, b'{"error": "login required"}', "application/json")
                return False
            if came_through_proxy(self.headers) or not is_local_network(self._peer()):
                message = (
                    f"Station Control has no password set ({PASSWORD_ENV}), so it "
                    "only answers on the local network.\n"
                )
                self._send(403, message.encode("utf-8"), "text/plain; charset=utf-8")
                return False
            return True

        def do_GET(self) -> None:
            path = urlparse(self.path).path
            if password and path == "/login":
                if self._authenticated():
                    self._redirect("/")
                else:
                    self._send(200, login_page().encode("utf-8"), "text/html; charset=utf-8")
                return
            if not self._allowed(path):
                return
            if path in ("/", "/index.html"):
                self._send(200, PAGE.encode("utf-8"), "text/html; charset=utf-8")
                return
            if path == "/api/state":
                body = json.dumps(control.snapshot()).encode("utf-8")
                self._send(200, body, "application/json")
                return
            self.send_error(404)

        def _login(self) -> None:
            visitor = client_address(self._peer(), self.headers)
            wait = throttle.retry_after(visitor)
            if wait:
                self._send(
                    429,
                    login_page("locked").encode("utf-8"),
                    "text/html; charset=utf-8",
                    {"Retry-After": str(wait)},
                )
                return
            try:
                length = min(int(self.headers.get("Content-Length", "0") or "0"), 4096)
            except ValueError:
                length = 0
            raw = self.rfile.read(length) if length > 0 else b""
            form = parse_qs(raw.decode("utf-8", "replace"), keep_blank_values=True)
            given = form.get("password", [""])[0]
            if password_matches(password, given):
                throttle.succeeded(visitor)
                token = signer.issue()
                cookie = session_cookie(token, secure=is_https_request(self._peer(), self.headers))
                self._redirect("/", {"Set-Cookie": cookie})
                return
            throttle.failed(visitor)
            print(f"Station Control: wrong password from {visitor}", flush=True)
            time.sleep(failure_delay)
            self._send(401, login_page("wrong").encode("utf-8"), "text/html; charset=utf-8")

        def do_POST(self) -> None:
            path = urlparse(self.path).path
            if password and path == "/login":
                self._login()
                return
            if not self._allowed(path):
                return
            if path != "/api/action":
                self.send_error(404)
                return
            length = int(self.headers.get("Content-Length", "0") or "0")
            raw = self.rfile.read(length) if length else b""
            try:
                key = json.loads(raw.decode("utf-8") or "{}").get("key", "")
            except (json.JSONDecodeError, UnicodeDecodeError):
                self.send_error(400)
                return
            if not control.press(str(key)):
                self.send_error(400)
                return
            self.send_response(204)
            self.end_headers()

        def _unsupported(self) -> None:
            if self._allowed(urlparse(self.path).path):
                self.send_error(405)

        do_HEAD = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _unsupported

    try:
        server = ThreadingHTTPServer((host, port), Handler)
    except OSError as exc:
        print(f"Phone controls did not start: {exc}", flush=True)
        return None
    threading.Thread(
        target=server.serve_forever,
        kwargs={"poll_interval": 0.1},
        name="led-phone",
        daemon=True,
    ).start()
    return server
