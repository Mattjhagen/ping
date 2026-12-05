#!/usr/bin/env python3
import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
import tempfile
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("SPEEDTEST_DATA_DIR", "/home/matt/R510-Speedtest-Results"))
PORT = int(os.environ.get("PORT", "3044"))
HISTORY_LIMIT = 288
STATE_DIR = Path(os.environ.get("PING_STATE_DIR", "/var/lib/ping-web"))
SUBSCRIPTIONS_PATH = STATE_DIR / "push-subscriptions.json"
VAPID_PUBLIC_KEY = os.environ.get("VAPID_PUBLIC_KEY", "")
PUSH_LOCK = threading.Lock()
STATE_LOCK = threading.Lock()
PREV_CPU = None
PREV_NET = None
PREV_NET_AT = None
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json; charset=utf-8"),
    "/service-worker.js": ("service-worker.js", "text/javascript; charset=utf-8"),
    "/icons/favicon.svg": ("icons/favicon.svg", "image/svg+xml"),
    "/icons/favicon-32.png": ("icons/favicon-32.png", "image/png"),
    "/icons/ping-192.png": ("icons/ping-192.png", "image/png"),
    "/icons/ping-512.png": ("icons/ping-512.png", "image/png"),
    "/icons/apple-touch-icon.png": ("icons/apple-touch-icon.png", "image/png"),
}


def public_record(record):
    server = record.get("server") if isinstance(record.get("server"), dict) else {}
    return {
        "timestamp": record.get("timestamp"),
        "recorded_at": record.get("recorded_at"),
        "ping": record.get("ping"),
        "download": record.get("download"),
        "upload": record.get("upload"),
        "server": {key: server.get(key) for key in ("name", "sponsor", "cc")},
    }


def recent_records():
    path = DATA / "results.jsonl"
    newest = []
    carry = b""
    try:
        with path.open("rb") as stream:
            position = stream.seek(0, os.SEEK_END)
            while position > 0 and len(newest) < HISTORY_LIMIT:
                start = max(0, position - 8192)
                stream.seek(start)
                block = stream.read(position - start) + carry
                if start:
                    boundary = block.find(b"\n")
                    if boundary < 0:
                        carry = block
                        position = start
                        continue
                    carry, complete = block[:boundary], block[boundary + 1:]
                else:
                    complete, carry = block, b""
                for raw in reversed(complete.splitlines()):
                    if not raw.strip():
                        continue
                    try:
                        item = json.loads(raw)
                    except (json.JSONDecodeError, TypeError):
                        continue
                    if isinstance(item, dict):
                        newest.append(public_record(item))
                        if len(newest) >= HISTORY_LIMIT:
                            break
                position = start
    except OSError:
        return []
    newest.reverse()
    return newest


def _cpu():
    values = [int(value) for value in Path("/proc/stat").read_text().splitlines()[0].split()[1:]]
    return sum(values), values[3] + (values[4] if len(values) > 4 else 0)


def _net():
    rx = tx = 0
    for row in Path("/proc/net/dev").read_text().splitlines()[2:]:
        name, counters = row.split(":", 1)
        if name.strip() == "lo":
            continue
        fields = [int(value) for value in counters.split()]
        rx += fields[0]
        tx += fields[8]
    return rx, tx


def live_telemetry():
    global PREV_CPU, PREV_NET, PREV_NET_AT
    now = time.monotonic()
    cpu_total, cpu_idle = _cpu()
    net_rx, net_tx = _net()
    with STATE_LOCK:
        cpu_percent = 0.0
        rx_rate = tx_rate = 0.0
        if PREV_CPU is not None:
            total_delta = cpu_total - PREV_CPU[0]
            idle_delta = cpu_idle - PREV_CPU[1]
            if total_delta > 0:
                cpu_percent = max(0.0, min(100.0, 100.0 * (total_delta - idle_delta) / total_delta))
        if PREV_NET is not None and PREV_NET_AT is not None:
            elapsed = max(0.001, now - PREV_NET_AT)
            rx_rate = max(0.0, (net_rx - PREV_NET[0]) / elapsed)
            tx_rate = max(0.0, (net_tx - PREV_NET[1]) / elapsed)
        PREV_CPU, PREV_NET, PREV_NET_AT = (cpu_total, cpu_idle), (net_rx, net_tx), now

    mem = {}
    for row in Path("/proc/meminfo").read_text().splitlines():
        key, value = row.split(":", 1)
        if key in ("MemTotal", "MemAvailable"):
            mem[key] = int(value.split()[0]) * 1024
    total_mem = mem.get("MemTotal", 0)
    used_mem = max(0, total_mem - mem.get("MemAvailable", total_mem))
    disk = shutil.disk_usage("/")
    uptime = float(Path("/proc/uptime").read_text().split()[0])
    return {
        "sampled_at": datetime.now(timezone.utc).isoformat(),
        "cpu_percent": round(cpu_percent, 1),
        "memory_used_bytes": used_mem,
        "memory_total_bytes": total_mem,
        "memory_percent": round(100 * used_mem / total_mem, 1) if total_mem else 0,
        "rx_bytes_per_sec": round(rx_rate, 1),
        "tx_bytes_per_sec": round(tx_rate, 1),
        "disk_used_bytes": disk.used,
        "disk_total_bytes": disk.total,
        "disk_percent": round(100 * disk.used / disk.total, 1) if disk.total else 0,
        "uptime_seconds": int(uptime),
        "load_1m": round(os.getloadavg()[0], 2),
    }


def load_subscriptions():
    try:
        raw = json.loads(SUBSCRIPTIONS_PATH.read_text())
        return raw if isinstance(raw, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_subscriptions(subscriptions):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix="subscriptions-", dir=STATE_DIR)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w") as stream:
            json.dump(subscriptions, stream, separators=(",", ":"))
            stream.write("\n")
        os.replace(temporary, SUBSCRIPTIONS_PATH)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def parse_timestamp(record):
    value = record.get("recorded_at") or record.get("timestamp")
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def speedtest_status():
    latest = []
    path = DATA / "results.jsonl"
    try:
        with path.open("rb") as stream:
            stream.seek(0, os.SEEK_END)
            end = stream.tell()
            stream.seek(max(0, end - 65536))
            for raw in reversed(stream.read().splitlines()):
                try:
                    value = json.loads(raw)
                except (json.JSONDecodeError, TypeError):
                    continue
                if isinstance(value, dict):
                    latest.append(value)
                    if len(latest) == 3:
                        break
    except OSError:
        pass
    now = datetime.now(timezone.utc)
    age = None
    latest_at = None
    if latest:
        parsed = parse_timestamp(latest[0])
        if parsed:
            age = max(0, int((now - parsed).total_seconds()))
            latest_at = parsed.isoformat()
    failures = 0
    for record in latest:
        if record.get("ping") is None:
            failures += 1
        else:
            break
    issue = "stale" if age is not None and age >= 900 else ("ping_failed" if failures >= 3 else None)
    return {"issue": issue, "ping_failures": failures, "age_seconds": age, "latest_at": latest_at}


class Handler(BaseHTTPRequestHandler):
    server_version = "PingR510"

    def _send(self, status, body, content_type, cache="no-store"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "connect-src 'self' wss://ping.mattjhagen.xyz; frame-src 'self'; "
            "img-src 'self' data:; font-src 'self'; manifest-src 'self'; "
            "worker-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'",
        )
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/api/sessions":
            result = subprocess.run(
                ["/usr/bin/tmux", "-L", "pingweb", "list-sessions", "-F", "#S"],
                capture_output=True, text=True, timeout=3,
            )
            sessions = ["main"] + sorted(
                name for name in result.stdout.splitlines()
                if re.fullmatch(r"tmp-[a-f0-9]{12}", name)
            )
            body = json.dumps({"sessions": list(dict.fromkeys(sessions))}, separators=(",", ":")).encode()
            self._send(200, body, "application/json; charset=utf-8")
            return
        if path == "/api/push/public-key":
            if not VAPID_PUBLIC_KEY:
                self._send(503, b'{"error":"push alerts are not configured"}', "application/json; charset=utf-8")
                return
            body = json.dumps({"publicKey": VAPID_PUBLIC_KEY}, separators=(",", ":")).encode()
            self._send(200, body, "application/json; charset=utf-8")
            return
        if path == "/api/status":
            body = json.dumps(speedtest_status(), separators=(",", ":")).encode()
            self._send(200, body, "application/json; charset=utf-8")
            return
        if path == "/api/telemetry":
            try:
                body = json.dumps(live_telemetry(), separators=(",", ":")).encode()
            except (OSError, ValueError, IndexError, ZeroDivisionError):
                self._send(503, b'{"error":"telemetry unavailable"}', "application/json; charset=utf-8")
                return
            self._send(200, body, "application/json; charset=utf-8")
            return
        if path == "/api/latest":
            try:
                record = json.loads((DATA / "latest.json").read_text())
                body = json.dumps(public_record(record), separators=(",", ":")).encode()
            except (OSError, json.JSONDecodeError, TypeError):
                self._send(503, b'{"error":"speedtest result unavailable"}', "application/json; charset=utf-8")
                return
            self._send(200, body, "application/json; charset=utf-8")
            return
        if path == "/api/history":
            body = json.dumps(recent_records(), separators=(",", ":")).encode()
            self._send(200, body, "application/json; charset=utf-8")
            return
        entry = STATIC.get(path)
        if entry:
            filename, content_type = entry
            try:
                body = (ROOT / filename).read_bytes()
            except OSError:
                self._send(503, b"App asset unavailable", "text/plain; charset=utf-8")
                return
            cache = "no-cache" if path in ("/", "/index.html", "/app.css", "/app.js", "/manifest.webmanifest", "/service-worker.js") else "public, max-age=3600"
            self._send(200, body, content_type, cache)
            return
        self._send(404, b"Not found", "text/plain; charset=utf-8")

    def do_POST(self):
        path = urlsplit(self.path).path
        if path == "/api/sessions":
            if self.headers.get("Origin") != "https://ping.mattjhagen.xyz":
                self._send(403, b'{"error":"invalid origin"}', "application/json; charset=utf-8")
                return
            session = "tmp-" + secrets.token_hex(6)
            try:
                subprocess.run(
                    ["/usr/bin/tmux", "-L", "pingweb", "new-session", "-d", "-s", session, "-c", "/home/matt"],
                    check=True, capture_output=True, timeout=5,
                )
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError):
                self._send(503, b'{"error":"could not create session"}', "application/json; charset=utf-8")
                return
            self._send(201, json.dumps({"session": session}).encode(), "application/json; charset=utf-8")
            return
        if path != "/api/push/subscribe":
            self._send(404, b"Not found", "text/plain; charset=utf-8")
            return
        if self.headers.get("Origin") != "https://ping.mattjhagen.xyz":
            self._send(403, b'{"error":"invalid origin"}', "application/json; charset=utf-8")
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 1 or length > 16384:
                raise ValueError("invalid content length")
            payload = json.loads(self.rfile.read(length))
            subscription = payload.get("subscription") if isinstance(payload, dict) else None
            endpoint = subscription.get("endpoint") if isinstance(subscription, dict) else None
            keys = subscription.get("keys") if isinstance(subscription, dict) else None
            if not isinstance(endpoint, str) or not endpoint.startswith("https://") or not isinstance(keys, dict) or not keys.get("p256dh") or not keys.get("auth"):
                raise ValueError("invalid push subscription")
        except (ValueError, json.JSONDecodeError, TypeError):
            self._send(400, b'{"error":"invalid subscription"}', "application/json; charset=utf-8")
            return
        with PUSH_LOCK:
            subscriptions = load_subscriptions()
            subscriptions[endpoint] = subscription
            save_subscriptions(subscriptions)
        self._send(201, b'{"ok":true}', "application/json; charset=utf-8")

    def do_DELETE(self):
        path = urlsplit(self.path).path
        if path.startswith("/api/sessions/"):
            session = path.removeprefix("/api/sessions/")
            if not re.fullmatch(r"tmp-[a-f0-9]{12}", session):
                self._send(400, b'{"error":"invalid session"}', "application/json; charset=utf-8")
                return
            if self.headers.get("Origin") != "https://ping.mattjhagen.xyz":
                self._send(403, b'{"error":"invalid origin"}', "application/json; charset=utf-8")
                return
            try:
                subprocess.run(
                    ["/usr/bin/tmux", "-L", "pingweb", "kill-session", "-t", session],
                    check=True, capture_output=True, timeout=5,
                )
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError):
                self._send(404, b'{"error":"session not found"}', "application/json; charset=utf-8")
                return
            self._send(200, b'{"ok":true}', "application/json; charset=utf-8")
            return
        if path != "/api/push/subscribe":
            self._send(404, b"Not found", "text/plain; charset=utf-8")
            return
        if self.headers.get("Origin") != "https://ping.mattjhagen.xyz":
            self._send(403, b'{"error":"invalid origin"}', "application/json; charset=utf-8")
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length)) if 0 < length <= 4096 else {}
            endpoint = payload.get("endpoint") if isinstance(payload, dict) else None
        except (ValueError, json.JSONDecodeError, TypeError):
            endpoint = None
        if not isinstance(endpoint, str) or not endpoint.startswith("https://"):
            self._send(400, b'{"error":"invalid endpoint"}', "application/json; charset=utf-8")
            return
        with PUSH_LOCK:
            subscriptions = load_subscriptions()
            subscriptions.pop(endpoint, None)
            save_subscriptions(subscriptions)
        self._send(200, b'{"ok":true}', "application/json; charset=utf-8")

    def log_message(self, fmt, *args):
        path = urlsplit(self.path).path
        print("%s %s %s" % (self.log_date_time_string(), self.command, path), flush=True)


if __name__ == "__main__":
    print("Ping PWA listening on 127.0.0.1:%d" % PORT, flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
