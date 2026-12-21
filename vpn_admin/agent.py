"""Privileged local VPN agent. Fixed operations, Unix peer credentials, no shell RPC."""
import copy
import datetime as dt
import fcntl
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import shutil
import socket
import socketserver
import struct
import subprocess
import tempfile
import threading
import time

from cryptography.fernet import Fernet


class OperationError(Exception):
    pass


def command(args, text=None, timeout=15):
    try:
        p = subprocess.run(args, input=text, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise OperationError("Системная команда недоступна или превысила время ожидания") from None
    if p.returncode:
        raise OperationError("Системная команда завершилась ошибкой; подробности скрыты для защиты ключей")
    return p.stdout.strip()


def atomic(path, content):
    path = Path(path)
    fd, name = tempfile.mkstemp(prefix=".pending-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content.encode() if isinstance(content, str) else content)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(name, 0o600)
        os.replace(name, path)
        directory = os.open(path.parent, os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def sections(text):
    chunks = re.split(r"(?im)^\s*\[Peer\]\s*\n", text)
    return chunks[0], ["[Peer]\n" + x for x in chunks[1:]]


def fields(text):
    result = {}
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if "=" in line:
            key, value = line.split("=", 1)
            result[key.strip().lower()] = value.strip()
    return result


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def clean(value, maxlen=64):
    if not isinstance(value, str) or not value.strip() or len(value) > maxlen or any(ord(c) < 32 for c in value):
        raise OperationError("Нужно непустое название без управляющих символов, до 64 знаков")
    return value.strip()


class Agent:
    def __init__(self, settings, runner=command):
        self.settings = settings
        self.run = runner
        self.lock = threading.RLock()
        self.directory = Path(settings["state_dir"])
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(self.directory, 0o700)
        self.config = Path(settings["config_path"])
        self.manifest = self.directory / "state.json"
        self.backup_dir = self.directory / "backups"
        self.backup_dir.mkdir(mode=0o700, exist_ok=True)
        key_file = self.directory / "backup.key"
        if not key_file.exists():
            atomic(key_file, Fernet.generate_key())
        self.cipher = Fernet(key_file.read_bytes())
        if self.manifest.exists():
            self.state = json.loads(self.manifest.read_text())
        else:
            text = self.config.read_text()
            head, peers = sections(text)
            if fields(head).get("saveconfig", "false").lower() == "true":
                raise OperationError("SaveConfig=true требует отдельного согласования")
            items = []
            for block in peers:
                values = fields(block)
                if not values.get("publickey") or not values.get("allowedips"):
                    raise OperationError("Неполная секция существующего профиля")
                items.append({"id": secrets.token_hex(6), "name": "Профиль %02d" % (len(items) + 1), "owner": "Не назначен", "state": "active", "expires": None, "public_key": values["publickey"], "block": block, "client": None})
            self.state = {"version": 1, "head": head, "profiles": items, "config_hash": digest(text), "pending": False, "audit": [], "notices": {"dns": True, "service": True, "expiry": True}, "events": [], "operations": {}, "revoked": []}
            self.save()
        # A previous interrupted operation is recovered from a durable intent.
        if self.state.get("pending"):
            current = digest(self.config.read_text())
            if current not in (self.state["config_hash"], self.state.get("target_hash")):
                raise OperationError("Обнаружены внешние изменения во время незавершённой операции")
            self.apply()

    def save(self):
        atomic(self.manifest, json.dumps(self.state, ensure_ascii=False))

    def audit(self, action):
        self.state["audit"].insert(0, {"at": dt.datetime.now(dt.timezone.utc).isoformat(), "action": action})
        self.state["audit"] = self.state["audit"][:1000]

    def desired(self):
        return self.state["head"].rstrip() + "\n\n" + "\n".join(p["block"].strip() + "\n" for p in self.state["profiles"] if p["state"] == "active")

    def check_drift(self):
        if self.state.get("pending"):
            raise OperationError("Предыдущая операция не завершена. Требуется восстановление агента")
        if digest(self.config.read_text()) != self.state["config_hash"]:
            raise OperationError("Файл VPN изменён вне бота. Изменения заблокированы до сверки")
        actual = set(self.run(["awg", "show", self.settings["interface"], "peers"]).split())
        expected = {p["public_key"] for p in self.state["profiles"] if p["state"] == "active"}
        if actual != expected:
            raise OperationError("Состав работающих профилей изменён вне бота. Требуется сверка")

    def apply(self):
        target = self.desired()
        atomic(self.config, target)
        # strip only formats configuration. No up/down or user-provided shell is executed.
        stripped = self.run(["awg-quick", "strip", str(self.config)])
        fd, name = tempfile.mkstemp(prefix=".sync-", dir=self.directory)
        try:
            with os.fdopen(fd, "w") as stream:
                stream.write(stripped + "\n")
            self.run(["awg", "syncconf", self.settings["interface"], name])
        finally:
            os.unlink(name)
        actual = set(self.run(["awg", "show", self.settings["interface"], "peers"]).split())
        expected = {p["public_key"] for p in self.state["profiles"] if p["state"] == "active"}
        if actual != expected:
            raise OperationError("Применение не подтверждено; операция останется для восстановления")
        self.state["config_hash"] = digest(target)
        self.state["pending"] = False
        self.audit("Конфигурация применена и состав профилей проверен")
        self.save()

    def mutate(self, action, fn, operation):
        if not re.fullmatch(r"[a-zA-Z0-9_-]{8,64}", operation or ""):
            raise OperationError("Отсутствует идентификатор операции")
        with self.lock:
            if operation in self.state["operations"]:
                if self.state.get("pending"):
                    raise OperationError("Результат предыдущей операции ещё не подтверждён; требуется восстановление агента")
                return self.state["operations"][operation]
            self.check_drift()
            previous = copy.deepcopy(self.state)
            try:
                result = fn()
            except Exception:
                self.state = previous
                raise
            target = self.desired()
            self.state["pending"] = True
            self.state["target_hash"] = digest(target)
            self.state["operations"][operation] = result
            # Keep all operation IDs: delayed/replayed Telegram updates must not repeat writes.
            self.audit(action)
            self.save()
            self.apply()
            return result

    def find(self, key):
        for p in self.state["profiles"]:
            if p["id"] == key:
                return p
        raise OperationError("Профиль не найден")

    def stats(self):
        interface = self.settings["interface"]
        hs = dict(x.split() for x in self.run(["awg", "show", interface, "latest-handshakes"]).splitlines() if len(x.split()) == 2)
        tx = {x.split()[0]: [int(v) for v in x.split()[1:]] for x in self.run(["awg", "show", interface, "transfer"]).splitlines() if len(x.split()) == 3}
        now = time.time()
        result = []
        for p in self.state["profiles"]:
            key = p["public_key"]
            result.append({k: p[k] for k in ("id", "name", "owner", "state", "expires")} | {"has_client": bool(p.get("client")), "handshake_age": max(0, int(now - int(hs[key]))) if int(hs.get(key, 0)) else None, "rx": tx.get(key, [0, 0])[0], "tx": tx.get(key, [0, 0])[1]})
        return result

    def create(self, data):
        owner, name = clean(data.get("owner")), clean(data.get("name"))
        expires = self.validate_expiry(data.get("expires"))
        head = fields(self.state["head"])
        address = head.get("address", "").split(",")[0].strip()
        subnet = ipaddress.ip_interface(address).network
        if subnet.version != 4 or subnet.num_addresses > 65536:
            raise OperationError("Неподдерживаемая сеть для автоматической выдачи")
        reserved = {ipaddress.ip_interface(address).ip}
        for p in self.state["profiles"]:
            for value in fields(p["block"])["allowedips"].split(","):
                network = ipaddress.ip_network(value.strip(), strict=False)
                if network.version == 4:
                    if network.num_addresses > 65536:
                        raise OperationError("Слишком широкая клиентская сеть, нужна ручная сверка")
                    reserved.update(network)
        ip = next((v for v in subnet.hosts() if v not in reserved), None)
        if ip is None:
            raise OperationError("Нет свободных адресов")
        private = self.run(["awg", "genkey"])
        public = self.run(["awg", "pubkey"], private + "\n")
        psk = self.run(["awg", "genpsk"])
        if any(not re.fullmatch(r"[A-Za-z0-9+/]{43}=", v) for v in (private, public, psk)):
            raise OperationError("Инструмент не вернул корректный ключ")
        server_public = self.run(["awg", "show", self.settings["interface"], "public-key"])
        # Preserve every protocol-specific Interface parameter, excluding host-only quick options.
        excluded = {"privatekey", "address", "listenport", "dns", "mtu", "table", "preup", "postup", "predown", "postdown", "saveconfig", "fwmark"}
        extras = []
        for line in self.state["head"].splitlines():
            plain = line.split("#", 1)[0].strip()
            if "=" in plain and plain.split("=", 1)[0].strip().lower() not in excluded:
                extras.append(plain)
        client = "[Interface]\nPrivateKey = " + private + "\nAddress = " + str(ip) + "/32\nDNS = " + self.settings["client_dns"] + "\nMTU = 1420\n" + "\n".join(extras) + "\n\n[Peer]\nPublicKey = " + server_public + "\nPresharedKey = " + psk + "\nEndpoint = " + self.settings["endpoint"] + "\nAllowedIPs = 0.0.0.0/0\nPersistentKeepalive = 25\n"
        pid = secrets.token_hex(6)
        self.state["profiles"].append({"id": pid, "owner": owner, "name": name, "expires": expires, "state": "active", "public_key": public, "block": "[Peer]\nPublicKey = " + public + "\nPresharedKey = " + psk + "\nAllowedIPs = " + str(ip) + "/32\n", "client": client})
        return {"id": pid}

    @staticmethod
    def validate_expiry(value):
        if value is None:
            return None
        if not isinstance(value, int) or value <= time.time() or value > time.time() + 10 * 366 * 86400:
            raise OperationError("Срок должен быть в будущем, не более 10 лет")
        return value

    def change(self, data):
        p = self.find(data.get("id"))
        kind = data.get("kind")
        if kind in ("paused", "active", "revoked"):
            if p["state"] == "revoked":
                raise OperationError("Отозванный профиль нельзя возобновить. Создайте новый")
            if kind == "active" and p["expires"] and p["expires"] <= time.time():
                raise OperationError("Сначала продлите срок истёкшего доступа")
            p["state"] = kind
            if kind == "revoked":
                self.state["revoked"].append(p["id"])
                p["client"] = None
        elif kind == "expires":
            p["expires"] = self.validate_expiry(data.get("value"))
        elif kind in ("name", "owner"):
            p[kind] = clean(data.get("value"))
        else:
            raise OperationError("Неизвестное изменение")
        return {"id": p["id"]}

    def expire(self):
        with self.lock:
            expired = [p for p in self.state["profiles"] if p["state"] == "active" and p["expires"] and p["expires"] <= time.time()]
            if not expired:
                return
            def fn():
                for p in expired:
                    p["state"] = "paused"
                    self.state["events"].append({"type": "expiry", "text": "Истёк доступ: " + p["owner"] + " / " + p["name"]})
                return {"count": len(expired)}
            self.mutate("Приостановлен истёкший доступ", fn, "expiry_" + secrets.token_hex(12))

    def backup(self):
        bid = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(3)
        payload = json.dumps({"state": self.state, "config": self.config.read_text()}, ensure_ascii=False).encode()
        atomic(self.backup_dir / (bid + ".fernet"), self.cipher.encrypt(payload))
        self.audit("Создана зашифрованная локальная копия " + bid)
        self.save()
        return {"id": bid}

    def restore(self, data):
        bid = data.get("backup", "")
        if not re.fullmatch(r"\d{8}T\d{6}Z-[a-f0-9]{6}", bid):
            raise OperationError("Некорректная копия")
        content = self.cipher.decrypt((self.backup_dir / (bid + ".fernet")).read_bytes())
        old = json.loads(content)["state"]
        current = {p["id"]: p for p in self.state["profiles"]}
        # Restoring cannot revive a revoked profile or silently remove newer profiles.
        for p in old["profiles"]:
            if p["id"] in self.state["revoked"]:
                continue
            if p["id"] in current:
                live = current[p["id"]]
                live["name"], live["owner"] = p["name"], p["owner"]
                # Keep later expiry/pauses/revocations, avoiding permission expansion.
        return {"restored_metadata": True}

    def dispatch(self, data):
        op = data.get("op")
        with self.lock:
            if op == "profiles":
                return self.stats()
            if op == "history":
                return self.state["audit"][:30]
            if op == "notices":
                if "key" in data:
                    if data["key"] not in self.state["notices"] or type(data.get("value")) is not bool:
                        raise OperationError("Неизвестный параметр уведомлений")
                    self.state["notices"][data["key"]] = data["value"]
                    self.save()
                return self.state["notices"]
            if op == "events":
                return self.state["events"][-100:]
            if op == "ack_events":
                count = max(0, min(int(data.get("count", 0)), len(self.state["events"])))
                self.state["events"] = self.state["events"][count:]
                self.save()
                return True
            if op == "export":
                p = self.find(data.get("id"))
                if p["state"] == "revoked" or not p.get("client"):
                    raise OperationError("Клиентский файл не сохранён. Нужен новый профиль устройства")
                self.audit("Выдан клиентский файл владельцу бота: " + p["id"])
                self.save()
                return {"filename": "guildvpn-" + p["id"] + ".conf", "content": p["client"]}
            if op == "backup_list":
                return sorted([p.stem for p in self.backup_dir.glob("*.fernet")], reverse=True)[:20]
            if op == "backup":
                return self.backup()
            if op == "create":
                return self.mutate("Создан профиль устройства", lambda: self.create(data), data.get("operation"))
            if op == "change":
                return self.mutate("Изменён профиль устройства", lambda: self.change(data), data.get("operation"))
            if op == "restore":
                return self.mutate("Восстановлены подписи из копии без расширения доступа", lambda: self.restore(data), data.get("operation"))
            if op == "status":
                return self.status()
            if op == "restart":
                self.check_drift()
                self.backup()
                self.run(["systemctl", "restart", "awg-quick@" + self.settings["interface"]], timeout=30)
                self.audit("Перезапущена только VPN-служба")
                self.save()
                return self.status()
        raise OperationError("Операция не разрешена")

    def status(self):
        try:
            service = self.run(["systemctl", "is-active", "awg-quick@" + self.settings["interface"]])
        except OperationError:
            service = "inactive"
        dns = {}
        for host in ("example.com", "github.com", "cloudflare.com"):
            try:
                response = self.run(["dig", "+time=2", "+tries=1", "@" + self.settings["client_dns"], host, "A", "+noall", "+comments", "+answer"])
                match = re.search(r"status: ([A-Z]+)", response)
                dns[host] = match.group(1) if match else "NO_RESPONSE"
            except OperationError:
                dns[host] = "NO_RESPONSE"
        total, used, available = shutil.disk_usage("/")
        mem = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            key, value = line.split(":", 1)
            mem[key] = int(value.strip().split()[0])
        try:
            drift = digest(self.config.read_text()) != self.state["config_hash"]
            profiles = self.stats()
        except OperationError:
            profiles, drift = [], True
        return {"at": int(time.time()), "service": service, "interface": self.settings["interface"], "dns": dns, "profiles": len(self.state["profiles"]), "active": sum(p["state"] == "active" for p in self.state["profiles"]), "recent": sum(p["handshake_age"] is not None and p["handshake_age"] < 300 for p in profiles), "disk_percent": round(100 * used / total), "memory_available_mib": mem.get("MemAvailable", 0) // 1024, "external_test": "not_configured", "pending": self.state["pending"], "config_drift": drift}


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.request.settimeout(35)
        _, uid, _ = struct.unpack("3i", self.request.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        phone_uid = self.server.phone_uid
        if uid not in (0, self.server.allowed_uid, phone_uid):
            return
        try:
            raw = self.rfile.readline(16385)
            if len(raw) > 16384 or not raw.endswith(b"\n"):
                raise OperationError("Недопустимый размер запроса")
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise OperationError("Недопустимый запрос")
            if uid == phone_uid and data.get("op") not in ("status", "profiles", "history", "notices", "create", "change", "export"):
                raise OperationError("Операция недоступна Android API")
            result = {"ok": True, "result": self.server.agent.dispatch(data)}
        except OperationError as error:
            result = {"ok": False, "error": str(error)}
        except Exception:
            result = {"ok": False, "error": "Внутренняя ошибка агента. Секретные детали скрыты"}
        self.wfile.write(json.dumps(result, ensure_ascii=False).encode() + b"\n")


def main():
    os.umask(0o077)
    settings = json.loads(Path("/etc/guildvpn/settings.json").read_text())
    lock_file = open(Path(settings["state_dir"]) / "agent.lock", "a")
    fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    agent = Agent(settings)
    user = pwd.getpwnam(settings["bot_user"])
    path = Path(settings["socket"])
    if path.exists():
        path.unlink()
    server = socketserver.UnixStreamServer(str(path), Handler)
    server.agent, server.allowed_uid = agent, user.pw_uid
    phone_user = settings.get("phone_user")
    server.phone_uid = pwd.getpwnam(phone_user).pw_uid if phone_user else None
    os.chown(path, 0, user.pw_gid)
    os.chmod(path, 0o660)
    def expiry_loop():
        while True:
            try:
                agent.expire()
            except Exception:
                # No exception text: subprocess errors/config parsing may contain secrets.
                print("Expiry enforcement failed; retrying", flush=True)
            time.sleep(20)
    threading.Thread(target=expiry_loop, daemon=True).start()
    server.serve_forever()


def prepare_before_vpn(settings=None):
    """Boot gate: enforce durable intent and expiry before awg-quick brings VPN up."""
    settings = settings or json.loads(Path("/etc/guildvpn/settings.json").read_text())
    directory = Path(settings["state_dir"])
    with open(directory / "agent.lock", "a") as lock_file:
        # This boot-only oneshot remains active until shutdown. It must not be
        # rerun while the live agent owns the lifetime lock.
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state_path = directory / "state.json"
        if not state_path.exists():
            return
        state = json.loads(state_path.read_text())
        config = Path(settings["config_path"])
        actual = digest(config.read_text())
        if actual not in (state["config_hash"], state.get("target_hash")):
            raise OperationError("Внешние изменения файла: запуск требует сверки")
        changed = state.get("pending", False)
        for p in state["profiles"]:
            if p["state"] == "active" and p["expires"] and p["expires"] <= time.time():
                p["state"] = "paused"
                state["events"].append({"type": "expiry", "text": "Истёк доступ до запуска VPN: " + p["name"]})
                changed = True
        if changed:
            target = state["head"].rstrip() + "\n\n" + "\n".join(p["block"].strip() + "\n" for p in state["profiles"] if p["state"] == "active")
            state["pending"], state["target_hash"] = True, digest(target)
            atomic(state_path, json.dumps(state, ensure_ascii=False))
            atomic(config, target)
            state["pending"], state["config_hash"] = False, digest(target)
            atomic(state_path, json.dumps(state, ensure_ascii=False))


if __name__ == "__main__":
    import sys
    prepare_before_vpn() if sys.argv[1:] == ["prepare"] else main()
