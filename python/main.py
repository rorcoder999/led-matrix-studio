#!/usr/bin/env python3
"""
LED Matrix Studio -- Linux (MPU) side.

Serves the browser UI and translates HTTP requests into Router Bridge calls
into the MCU sketch, which owns the physical 8x13 matrix.

Standard library ONLY (http.server / json / threading). No Flask, no pip
installs -- App Lab's dependency install step is unreliable, so this must run
with nothing but the stock Python 3 on the board.

Endpoints
    GET  /                    the UI (Assets/index.html)
    GET  /api/state           what the matrix is showing right now + mode
    POST /api/frame           {"bits": "<104 chars of 0/1>"}
    POST /api/clear           {}
    POST /api/invert          {}
    POST /api/scroll          {"text": "...", "speed": 80}
    POST /api/speed           {"speed": 80}
    POST /api/stop            {}
    GET  /api/drawings        {"drawings": {"name": "<bits>", ...}}
    POST /api/drawings/save   {"name": "...", "bits": "<104 chars>"}
    POST /api/drawings/delete {"name": "..."}
"""

import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# ---------------------------------------------------------------------------
# Bridge import
#
# On the board this is the real Router Bridge client. Off the board (laptop, CI)
# it will not exist -- fall back to a stub so the UI can still be developed and
# the HTTP layer smoke-tested without hardware.
# ---------------------------------------------------------------------------

try:
    from arduino.app_utils import Bridge

    BRIDGE_AVAILABLE = True
except ImportError:  # pragma: no cover - only hit when running off-board
    BRIDGE_AVAILABLE = False

    class _StubBridge:
        """Keeps a fake frame in memory so the UI is usable with no hardware."""

        def __init__(self):
            self._frame = "0" * 104
            self._mode = "STATIC"
            self._speed = 80
            self._message = ""

        def call(self, fn, arg=""):
            if fn == "setFrame":
                if len(arg) != 104:
                    return "ERR:len"
                self._frame, self._mode = arg, "STATIC"
                return "OK"
            if fn == "getFrame":
                return self._frame
            if fn == "clearMatrix":
                self._frame, self._mode = "0" * 104, "STATIC"
                return self._frame
            if fn == "invertMatrix":
                self._frame = "".join("1" if c == "0" else "0" for c in self._frame)
                self._mode = "STATIC"
                return self._frame
            if fn == "scrollText":
                speed, _, msg = arg.partition("|")
                self._speed, self._message, self._mode = int(speed), msg, "SCROLL"
                return "OK"
            if fn == "setSpeed":
                self._speed = int(arg)
                return "OK"
            if fn == "stopScroll":
                self._mode, self._message = "STATIC", ""
                return "OK"
            if fn == "getStatus":
                return "%s|%d|%s" % (self._mode, self._speed, self._message)
            return "ERR:unknown"

    Bridge = _StubBridge()

# ---------------------------------------------------------------------------
# Paths and configuration
# ---------------------------------------------------------------------------

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX_HTML = os.path.join(PROJECT_DIR, "Assets", "index.html")

PORT = int(os.environ.get("LMS_PORT", "7000"))
FRAME_LEN = 104

# Saved drawings live outside the project tree so a redeploy cannot wipe them.
# Override with LMS_DATA_DIR -- worth doing under App Lab, where only mounted
# paths survive a container rebuild.
DEFAULT_DATA_DIR = os.path.join(os.path.expanduser("~"), ".led-matrix-studio")
DATA_DIR = os.environ.get("LMS_DATA_DIR", DEFAULT_DATA_DIR)
DRAWINGS_PATH = os.path.join(DATA_DIR, "drawings.json")

# Bridge is not assumed to be reentrant, and ThreadingHTTPServer will happily
# call us from several threads at once -- serialise every MCU call.
_bridge_lock = threading.Lock()

# Cache for /api/state. The browser polls this a few times a second to mirror
# the panel; without a short cache that is a lot of needless Bridge traffic.
_state_cache = {"at": 0.0, "value": None}
STATE_CACHE_SECONDS = 0.12


def log(msg):
    print("[led-matrix-studio] %s" % msg, flush=True)


# ---------------------------------------------------------------------------
# MCU access
# ---------------------------------------------------------------------------


def mcu_call(fn, arg=""):
    """
    Call into the sketch. Returns the reply string, or None if the MCU is
    unreachable -- the server stays up either way so the UI can report it
    instead of dying.
    """
    try:
        with _bridge_lock:
            return Bridge.call(fn, arg)
    except Exception as exc:  # noqa: BLE001 - any transport error is non-fatal
        log("bridge call %s failed: %s" % (fn, exc))
        return None


def read_state(force=False):
    """Current frame + mode, with a short cache to survive fast polling."""
    now = time.time()
    if not force and _state_cache["value"] is not None:
        if now - _state_cache["at"] < STATE_CACHE_SECONDS:
            return _state_cache["value"]

    bits = mcu_call("getFrame")
    status = mcu_call("getStatus")

    if bits is None or status is None:
        state = {"ok": False, "bits": "0" * FRAME_LEN, "mode": "OFFLINE",
                 "speed": 80, "message": ""}
    else:
        mode, _, rest = status.partition("|")
        speed, _, message = rest.partition("|")
        state = {
            "ok": True,
            "bits": bits,
            "mode": mode,
            "speed": int(speed) if speed.isdigit() else 80,
            "message": message,
        }

    _state_cache["at"] = now
    _state_cache["value"] = state
    return state


def invalidate_state():
    """Drop the cache after a write so the next poll reads the real panel."""
    _state_cache["value"] = None


# ---------------------------------------------------------------------------
# Persistence -- saved drawings
# ---------------------------------------------------------------------------

_drawings_lock = threading.Lock()


def load_drawings():
    try:
        with open(DRAWINGS_PATH, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (ValueError, OSError) as exc:
        log("could not read %s: %s" % (DRAWINGS_PATH, exc))
        return {}


def save_drawings(drawings):
    """Write atomically so a crash mid-write cannot corrupt the store."""
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = DRAWINGS_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(drawings, fh, indent=2, sort_keys=True)
    os.replace(tmp, DRAWINGS_PATH)


def valid_bits(bits):
    return (
        isinstance(bits, str)
        and len(bits) == FRAME_LEN
        and all(c in "01" for c in bits)
    )


# ---------------------------------------------------------------------------
# HTTP layer
# ---------------------------------------------------------------------------


class Handler(BaseHTTPRequestHandler):
    server_version = "LEDMatrixStudio/1.0"
    protocol_version = "HTTP/1.1"

    # -- helpers ------------------------------------------------------------

    def _send(self, code, body, content_type="application/json; charset=utf-8"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, code, payload):
        self._send(code, json.dumps(payload))

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return {}
        if length <= 0:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return {}

    def log_message(self, fmt, *args):
        # Quieter than the default: the browser polls constantly.
        pass

    # -- routes -------------------------------------------------------------

    def do_GET(self):
        path = self.path.split("?", 1)[0]

        if path in ("/", "/index.html"):
            try:
                with open(INDEX_HTML, "rb") as fh:
                    body = fh.read()
            except OSError as exc:
                self._send(500, "Cannot read %s: %s" % (INDEX_HTML, exc),
                           "text/plain; charset=utf-8")
                return
            self._send(200, body, "text/html; charset=utf-8")
            return

        if path == "/api/state":
            self._send_json(200, read_state())
            return

        if path == "/api/drawings":
            with _drawings_lock:
                self._send_json(200, {"ok": True, "drawings": load_drawings()})
            return

        self._send_json(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        body = self._read_json()

        if path == "/api/frame":
            bits = body.get("bits", "")
            if not valid_bits(bits):
                self._send_json(400, {"ok": False,
                                      "error": "bits must be %d chars of 0/1" % FRAME_LEN})
                return
            reply = mcu_call("setFrame", bits)
            invalidate_state()
            self._send_json(200, {"ok": reply == "OK", "reply": reply})
            return

        if path == "/api/clear":
            reply = mcu_call("clearMatrix", "")
            invalidate_state()
            self._send_json(200, {"ok": reply is not None, "bits": reply})
            return

        if path == "/api/invert":
            reply = mcu_call("invertMatrix", "")
            invalidate_state()
            self._send_json(200, {"ok": reply is not None, "bits": reply})
            return

        if path == "/api/scroll":
            text = str(body.get("text", ""))
            try:
                speed = int(body.get("speed", 80))
            except (TypeError, ValueError):
                speed = 80
            speed = max(10, min(2000, speed))
            # The sketch expects "<ms>|<message>"; '|' is the only delimiter,
            # so strip it out of user text rather than corrupting the split.
            text = text.replace("|", " ")
            reply = mcu_call("scrollText", "%d|%s" % (speed, text))
            invalidate_state()
            self._send_json(200, {"ok": reply == "OK", "reply": reply})
            return

        if path == "/api/speed":
            try:
                speed = int(body.get("speed", 80))
            except (TypeError, ValueError):
                speed = 80
            speed = max(10, min(2000, speed))
            reply = mcu_call("setSpeed", str(speed))
            invalidate_state()
            self._send_json(200, {"ok": reply == "OK", "reply": reply})
            return

        if path == "/api/stop":
            reply = mcu_call("stopScroll", "")
            invalidate_state()
            self._send_json(200, {"ok": reply == "OK", "reply": reply})
            return

        if path == "/api/drawings/save":
            name = str(body.get("name", "")).strip()
            bits = body.get("bits", "")
            if not name:
                self._send_json(400, {"ok": False, "error": "name required"})
                return
            if len(name) > 40:
                self._send_json(400, {"ok": False, "error": "name too long"})
                return
            if not valid_bits(bits):
                self._send_json(400, {"ok": False, "error": "invalid bits"})
                return
            with _drawings_lock:
                drawings = load_drawings()
                drawings[name] = bits
                try:
                    save_drawings(drawings)
                except OSError as exc:
                    self._send_json(500, {"ok": False, "error": str(exc)})
                    return
                self._send_json(200, {"ok": True, "drawings": drawings})
            return

        if path == "/api/drawings/delete":
            name = str(body.get("name", "")).strip()
            with _drawings_lock:
                drawings = load_drawings()
                if name not in drawings:
                    self._send_json(404, {"ok": False, "error": "no such drawing"})
                    return
                del drawings[name]
                try:
                    save_drawings(drawings)
                except OSError as exc:
                    self._send_json(500, {"ok": False, "error": str(exc)})
                    return
                self._send_json(200, {"ok": True, "drawings": drawings})
            return

        self._send_json(404, {"ok": False, "error": "not found"})


# ---------------------------------------------------------------------------
# Startup
# ---------------------------------------------------------------------------


def prime_matrix():
    """
    Clear the panel once the MCU is up, so the browser and the hardware agree
    on the initial state. Runs in the background with retries because the
    sketch may still be booting when this process starts.
    """
    for _ in range(20):
        if mcu_call("clearMatrix", "") is not None:
            log("MCU responding; matrix cleared")
            invalidate_state()
            return
        time.sleep(1.0)
    log("MCU did not respond during startup; UI will show OFFLINE until it does")


def main():
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
    except OSError as exc:
        log("WARNING: cannot create data dir %s (%s); saves will fail"
            % (DATA_DIR, exc))

    if not BRIDGE_AVAILABLE:
        log("arduino.app_utils not found -- running with the in-memory stub "
            "bridge (UI works, hardware does not)")

    log("data dir:  %s" % DATA_DIR)
    log("index:     %s" % INDEX_HTML)

    threading.Thread(target=prime_matrix, daemon=True).start()

    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    server.daemon_threads = True
    log("listening on http://0.0.0.0:%d" % PORT)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log("shutting down")
        server.shutdown()


if __name__ == "__main__":
    sys.exit(main())
