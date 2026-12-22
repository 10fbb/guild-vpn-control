"""Owner-only Android gateway to the existing VPN agent. Listen on loopback behind HTTPS."""
import argparse
import base64
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import socket
import socketserver
import sqlite3
import struct
import subprocess
import threading
import time

PREFIX = "/vpn-admin-api/v1/"
TOKEN_FORMAT = re.compile(r"[A-Za-z0-9_-]{20,64}")
ID_FORMAT = re.compile(r"[a-f0-9]{12}")
OPERATION_FORMAT = re.compile(r"[a-f0-9-]{36}")
NOTICE_KEYS = {"dns", "service", "expiry"}


class Rejected(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def fingerprint(value):
    return hashlib.sha256(value.encode("ascii")).hexdigest()


class BindingStore:
    def __init__(self, database):
        self.database = database
        with self.open() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS binding (
                id INTEGER PRIMARY KEY CHECK(id=1), pair_hash TEXT,
                pair_until INTEGER, token_hash TEXT, token_until INTEGER
            )""")
            db.execute("INSERT OR IGNORE INTO binding(id) VALUES(1)")

    @contextmanager
    def open(self):
        db = sqlite3.connect(self.database, timeout=5)
        try:
            with db:
                yield db
        finally:
            db.close()

    def issue_code(self):
        code = secrets.token_urlsafe(24)
        with self.open() as db:
            db.execute("UPDATE binding SET pair_hash=?, pair_until=? WHERE id=1", (fingerprint(code), int(time.time()) + 600))
        return code

    def pair(self, code):
        if not isinstance(code, str) or not TOKEN_FORMAT.fullmatch(code):
            raise Rejected(401, "Код привязки неверен или истёк.")
        token = secrets.token_urlsafe(32)
        now = int(time.time())
        with self.open() as db:
            result = db.execute("""UPDATE binding SET pair_hash=NULL, pair_until=NULL, token_hash=?, token_until=?
                WHERE id=1 AND pair_hash=? AND pair_until>?""", (fingerprint(token), now + 30 * 86400, fingerprint(code), now))
            if result.rowcount != 1:
                raise Rejected(401, "Код привязки неверен или истёк.")
        return {"token": token}

    def authorize(self, token):
        if not TOKEN_FORMAT.fullmatch(token):
            raise Rejected(401, "Нужна привязка телефона.")
        with self.open() as db:
            row = db.execute("SELECT 1 FROM binding WHERE id=1 AND token_hash=? AND token_until>?", (fingerprint(token), int(time.time()))).fetchone()
        if not row:
            raise Rejected(401, "Привязка телефона истекла или была отозвана.")

    def revoke(self, token=None):
        with self.open() as db:
            if token is None:
                db.execute("UPDATE binding SET token_hash=NULL,token_until=NULL,pair_hash=NULL,pair_until=NULL WHERE id=1")
            else:
                db.execute("UPDATE binding SET token_hash=NULL,token_until=NULL WHERE id=1 AND token_hash=?", (fingerprint(token),))
        return {}


class AgentClient:
    def __init__(self, path):
        self.path = path

    def __call__(self, op, **fields):
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
                conn.settimeout(24)
                conn.connect(self.path)
                conn.sendall(json.dumps({"op": op, **fields}).encode() + b"\n")
                with conn.makefile("rb") as stream:
                    raw = stream.readline(524289)
            if len(raw) > 524288:
                raise ValueError("Agent response too large")
            result = json.loads(raw)
        except (OSError, ValueError):
            raise Rejected(503, "Агент VPN не ответил. Обновите список перед повторным действием.") from None
        if not result.get("ok"):
            raise Rejected(409, result.get("error") or "Агент отклонил действие.")
        return result["result"]


def device_id(body):
    value = body.get("id")
    if not isinstance(value, str) or not ID_FORMAT.fullmatch(value):
        raise Rejected(400, "Неверный профиль устройства.")
    return value


def operation(body):
    value = body.get("operation")
    if not isinstance(value, str) or not OPERATION_FORMAT.fullmatch(value):
        raise Rejected(400, "Неверный идентификатор действия.")
    return value


class Gateway:
    def __init__(self, store, agent):
        self.store, self.agent = store, agent

    def dispatch(self, route, method, token, body):
        if route == "pair" and method == "POST":
            return self.store.pair(body.get("code"))
        self.store.authorize(token)
        if route == "state" and method == "GET":
            return {"status": self.agent("status"), "profiles": self.agent("profiles"),
                    "history": self.agent("history"), "notices": self.agent("notices")}
        if method != "POST":
            raise Rejected(404, "Действие недоступно.")
        if route == "disconnect":
            return self.store.revoke(token)
        if route == "create":
            return self.agent("create", name=body.get("name"), owner=body.get("owner"), expires=body.get("expires"), operation=operation(body))
        if route == "change":
            kind = body.get("kind")
            if kind not in ("active", "paused", "revoked", "name", "owner", "expires"):
                raise Rejected(400, "Неизвестное изменение.")
            return self.agent("change", id=device_id(body), kind=kind, value=body.get("value"), operation=operation(body))
        if route == "export":
            export_format = body.get("format", "conf")
            if export_format not in ("conf", "qr"):
                raise Rejected(400, "Неизвестный формат конфигурации.")
            profile = self.agent("export", id=device_id(body))
            if export_format == "conf":
                return profile
            try:
                png = subprocess.run(["qrencode", "-t", "PNG", "-s", "8", "-o", "-"],
                                     input=profile["content"].encode(), capture_output=True,
                                     check=True, timeout=5).stdout
            except (OSError, subprocess.SubprocessError):
                raise Rejected(502, "Не удалось создать QR-код. Можно сохранить файл .conf.") from None
            return {"filename": Path(profile["filename"]).with_suffix(".png").name,
                    "png": base64.b64encode(png).decode("ascii")}
        if route == "notices":
            key, value = body.get("key"), body.get("value")
            if key not in tuple(NOTICE_KEYS) or type(value) is not bool:
                raise Rejected(400, "Неизвестная настройка уведомлений.")
            return self.agent("notices", key=key, value=value)
        raise Rejected(404, "Действие недоступно.")


class Handler(BaseHTTPRequestHandler):
    routes = ("pair", "state", "disconnect", "create", "change", "export", "notices")

    def setup(self):
        self.request.settimeout(5)
        super().setup()

    def log_message(self, format, *args):
        return  # Do not log request lines, codes, credentials or exported profiles.

    def reply(self, status, body):
        data = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)

    def execute(self):
        try:
            if not self.path.startswith(PREFIX):
                raise Rejected(404, "Адрес не найден.")
            route = self.path[len(PREFIX):]
            if route not in self.routes:
                raise Rejected(404, "Адрес не найден.")
            auth = self.headers.get("Authorization", "")
            token = auth[7:] if auth.startswith("Bearer ") else ""
            body = {}
            if self.command == "POST":
                if self.headers.get("Transfer-Encoding") or self.headers.get_content_type() != "application/json":
                    raise Rejected(415, "Ожидается JSON.")
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                    if not 0 < size <= 4096:
                        raise Rejected(413, "Недопустимый размер запроса.")
                    body = json.loads(self.rfile.read(size))
                    if not isinstance(body, dict):
                        raise ValueError()
                except (ValueError, UnicodeError):
                    raise Rejected(400, "Неверный JSON.") from None
            data = self.server.gateway.dispatch(route, self.command, token, body)
            self.reply(200, {"ok": True, "result": data})
        except Rejected as error:
            self.reply(error.status, {"ok": False, "error": str(error)})
        except (ConnectionError, TimeoutError):
            return
        except Exception:
            self.reply(500, {"ok": False, "error": "Внутренняя ошибка сервиса управления."})

    do_GET = execute
    do_POST = execute


class BindingControl(socketserver.StreamRequestHandler):
    def handle(self):
        self.request.settimeout(3)
        _, uid, _ = struct.unpack("3i", self.request.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if uid not in (0, self.server.owner_bot_uid):
            return
        command = self.rfile.readline(32).strip()
        if command == b"issue-code":
            result = {"code": self.server.store.issue_code()}
        elif command == b"revoke-phone":
            result = self.server.store.revoke()
        else:
            self.wfile.write(b'{"ok":false}\n')
            return
        self.wfile.write(json.dumps({"ok": True, "result": result}).encode() + b"\n")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("serve", "issue-code", "revoke-phone"))
    parser.add_argument("--state", type=Path, default=Path("/var/lib/guildvpn-phone/binding.db"))
    parser.add_argument("--socket", default="/run/guildvpn/agent.sock")
    parser.add_argument("--control", type=Path, default=Path("/run/guildvpn-phone/control.sock"))
    parser.add_argument("--port", type=int, default=18743)
    args = parser.parse_args()
    store = BindingStore(args.state)
    if args.command == "issue-code":
        print(store.issue_code())
    elif args.command == "revoke-phone":
        store.revoke()
        print("Привязка отозвана.")
    else:
        import pwd

        if args.control.exists():
            if not args.control.is_socket():
                raise SystemExit("Android control path already occupied")
            args.control.unlink()
        with socketserver.UnixStreamServer(str(args.control), BindingControl) as control:
            control.owner_bot_uid = pwd.getpwnam("guildvpn").pw_uid
            control.store = store
            args.control.chmod(0o660)
            thread = threading.Thread(target=control.serve_forever, daemon=True)
            thread.start()
            with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
                server.gateway = Gateway(store, AgentClient(args.socket))
                server.serve_forever()


if __name__ == "__main__":
    main()
