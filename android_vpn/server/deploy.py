"""Install the Android gateway from source delivered through SSH stdin."""
import base64
import grp
import hashlib
import json
import os
from pathlib import Path
import pwd
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

SOURCE = json.load(sys.stdin)
NGINX = Path("/etc/nginx/conf.d/guildmanager.conf")
LIMITS = Path("/etc/nginx/conf.d/guildvpn-phone-limits.conf")
UNIT = Path("/etc/systemd/system/guildvpn-phone.service")
BASE = Path("/opt/guildvpn-phone")
SETTINGS = Path("/etc/guildvpn/settings.json")
AGENT = Path("/opt/guildvpn/agent.py")
BOT = Path("/opt/guildvpn/bot.py")
VPN = Path("/etc/amnezia/amneziawg/awg0.conf")
SOCKET = Path("/run/guildvpn-phone/control.sock")
URL_PATH = "/vpn-admin-api/v1/"


def get_file(name):
    return base64.b64decode(SOURCE[name], validate=True)


def run(*items):
    result = subprocess.run(items, text=True, capture_output=True, timeout=35)
    if result.returncode:
        raise RuntimeError(f"Command failed: {items[0]} {items[1]} ({result.returncode})")
    return result.stdout.strip()


def atomic(path, content, mode, uid=0, gid=0):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        staged = Path(handle.name)
        try:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
            os.chmod(staged, mode)
            os.chown(staged, uid, gid)
            os.replace(staged, path)
        finally:
            staged.unlink(missing_ok=True)


def read_state(path):
    metadata = path.stat()
    return (path.read_bytes(), metadata.st_mode & 0o777, metadata.st_uid, metadata.st_gid)


def request(route, token=None, body=None):
    url = "https://guildmanager.ru" + URL_PATH + route
    # curl pins the destination to the local Nginx listener while retaining normal TLS checks.
    args = ["curl", "--silent", "--show-error", "--max-time", "25", "--noproxy", "*",
            "--resolve", "guildmanager.ru:443:127.0.0.1", "--config", "-", "--write-out", "\n%{http_code}", url]
    config = []
    if token:
        config.append(f'header = "Authorization: Bearer {token}"')
    if body is not None:
        encoded = json.dumps(body).replace("\\", "\\\\").replace('"', '\\"')
        config.extend(['header = "Content-Type: application/json"', f'data-binary = "{encoded}"'])
    result = subprocess.run(args, input="\n".join(config), capture_output=True, text=True, encoding="utf-8", timeout=28)
    if result.returncode:
        raise RuntimeError("HTTPS verification failed")
    response, status = result.stdout.rsplit("\n", 1)
    return int(status), json.loads(response)


def control(action):
    with socket.socket(socket.AF_UNIX) as conn:
        conn.settimeout(4)
        conn.connect(str(SOCKET))
        conn.sendall(action.encode("ascii") + b"\n")
        with conn.makefile("rb") as stream:
            response = json.loads(stream.readline(2048))
    if not response.get("ok"):
        raise RuntimeError("Pairing control did not respond")
    return response["result"]


def wait_for_socket(path):
    for _ in range(25):
        if path.is_socket():
            return
        time.sleep(0.2)
    raise RuntimeError(f"Socket not available: {path.name}")


def check(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def site_health():
    return run("curl", "--silent", "--show-error", "--max-time", "9", "--noproxy", "*", "--resolve",
               "guildmanager.ru:443:127.0.0.1", "--output", "/dev/null", "--write-out", "%{http_code}",
               "https://guildmanager.ru/healthz")


def deploy():
    original = {path: read_state(path) for path in (NGINX, SETTINGS, AGENT, BOT)}
    check(hashlib.sha256(original[NGINX][0]).hexdigest() == SOURCE["expected_nginx"], "Nginx file changed since inspection")
    check(hashlib.sha256(original[AGENT][0]).hexdigest() == SOURCE["expected_agent"], "Agent file changed since inspection")
    check(hashlib.sha256(original[BOT][0]).hexdigest() == SOURCE["expected_bot"], "Bot file changed since inspection")
    check(not any(p.exists() for p in (LIMITS, UNIT, BASE)), "Android deployment paths already exist")
    check(not run("ss", "-H", "-ltn", "sport = :18743"), "Android API port already occupied")
    check(site_health() == "200", "Guild Manager baseline health check failed")
    config = original[NGINX][0].decode()
    anchor = "    location / {\n"
    check(config.count(anchor) == 1 and config.index(anchor) < config.index("listen 443 ssl") and "/vpn-admin-api/" not in config, "Unexpected HTTPS block layout")
    location = "\n".join("    " + line if line else "" for line in get_file("nginx-location.example.conf").decode().splitlines() if not line.startswith("#"))
    patched_nginx = config.replace(anchor, location + "\n\n" + anchor, 1).encode()
    files = {path: get_file(name) for path, name in [(AGENT, "agent.py"), (BOT, "bot.py"), (BASE / "phone_api.py", "phone_api.py")]}
    for path, content in files.items():
        compile(content, str(path), "exec")
    apk = get_file("Guild-VPN-Control.apk")
    apk_digest = hashlib.sha256(apk).hexdigest()
    check(apk.startswith(b"PK\x03\x04") and apk_digest == SOURCE["apk_sha256"], "Unexpected APK payload")
    before_timestamp = run("systemctl", "show", "awg-quick@awg0", "-p", "ActiveEnterTimestampMonotonic", "--value")
    before_hash = hashlib.sha256(VPN.read_bytes()).digest()
    peers = set(run("awg", "show", "awg0", "peers").split())
    settings = json.loads(original[SETTINGS][0])
    manifest = json.loads((Path(settings["state_dir"]) / "state.json").read_bytes())
    check(not manifest.get("pending"), "An unfinished VPN operation needs attention first")
    backup = Path(tempfile.mkdtemp(prefix="guildvpn-android-", dir="/var/backups"))
    for path, (content, _, _, _) in original.items():
        atomic(backup / path.name, content, 0o600)
    edited = set()
    new_paths = []
    nginx_reloaded = agent_restarted = bot_restarted = False
    try:
        try:
            account = pwd.getpwnam("guildvpnphone")
        except KeyError:
            run("useradd", "--system", "--no-create-home", "--gid", "guildvpn", "--shell", "/usr/sbin/nologin", "guildvpnphone")
            account = pwd.getpwnam("guildvpnphone")
        check(account.pw_uid != pwd.getpwnam("guildvpn").pw_uid and account.pw_gid == grp.getgrnam("guildvpn").gr_gid,
              "Android service account does not match expected isolation")
        BASE.mkdir(mode=0o755)
        BASE.chmod(0o755)
        for path, content in files.items():
            if path in original:
                edited.add(path)
                atomic(path, content, *original[path][1:])
            else:
                atomic(path, content, 0o644)
                new_paths.append(path)
        apk_path = BASE / "Guild-VPN-Control.apk"
        atomic(apk_path, apk, 0o644)
        new_paths.append(apk_path)
        settings["phone_user"] = account.pw_name
        edited.add(SETTINGS)
        atomic(SETTINGS, (json.dumps(settings, indent=2) + "\n").encode(), *original[SETTINGS][1:])
        for path, source in ((UNIT, "guildvpn-phone.service"), (LIMITS, "nginx-limits.conf")):
            atomic(path, get_file(source).replace(b"\r\n", b"\n"), 0o644)
            new_paths.append(path)
        edited.add(NGINX)
        atomic(NGINX, patched_nginx, *original[NGINX][1:])
        run("systemd-analyze", "verify", str(UNIT))
        run("nginx", "-t")
        run("systemctl", "daemon-reload")
        agent_restarted = True
        run("systemctl", "restart", "guildvpn-agent.service")
        wait_for_socket(Path("/run/guildvpn/agent.sock"))
        run("systemctl", "enable", "--now", "guildvpn-phone.service")
        wait_for_socket(SOCKET)
        nginx_reloaded = True
        run("systemctl", "reload", "nginx")
        for _ in range(20):
            try:
                if request("state")[0] == 401:
                    break
            except (RuntimeError, ValueError):
                pass
            time.sleep(0.2)
        else:
            raise RuntimeError("Public Android route does not reject anonymous requests correctly")
        try:
            code = control("issue-code")["code"]
            http, paired = request("pair", body={"code": code})
            check(http == 200 and paired["ok"], "HTTPS pairing failed")
            token = paired["result"]["token"]
            check(request("pair", body={"code": code})[0] == 401, "One-time code was reusable")
            http, snapshot = request("state", token=token)
            check(http == 200 and snapshot["ok"], "Authorized Android request was denied")
            result = snapshot["result"]
            active = sum(row["state"] == "active" for row in result["profiles"])
            check(result["status"]["service"] == "active" and active == len(peers), "Android and live VPN inventories differ")
            check(all("public_key" not in row and "client" not in row for row in result["profiles"]), "Unexpected secret fields in inventory")
        finally:
            control("revoke-phone")
        check(request("state", token=token)[0] == 401, "Revoked session remained active")
        check(site_health() == "200", "Guild Manager health check failed after reload")
        check(before_hash == hashlib.sha256(VPN.read_bytes()).digest(), "VPN configuration changed during deployment")
        check(peers == set(run("awg", "show", "awg0", "peers").split()), "Runtime VPN peer list changed")
        check(before_timestamp == run("systemctl", "show", "awg-quick@awg0", "-p", "ActiveEnterTimestampMonotonic", "--value"), "VPN restarted during deployment")
        bot_restarted = True
        run("systemctl", "restart", "guildvpn-bot.service")
        check(run("systemctl", "is-active", "guildvpn-bot.service") == "active", "Bot service failed to start")
        print(json.dumps({"deployed": True, "active_vpn_profiles": active, "https_pairing": "passed", "anonymous": "denied",
                          "one_time_code": "passed", "revocation": "passed", "site_health": 200, "vpn_restart": False,
                          "apk_sha256": apk_digest, "backup": str(backup)}))
    except Exception:
        if UNIT in new_paths:
            subprocess.run(["systemctl", "disable", "--now", "guildvpn-phone.service"], capture_output=True, timeout=15)
        for path in edited:
            atomic(path, *original[path])
        for path in new_paths:
            path.unlink(missing_ok=True)
        if BASE.is_dir():
            try:
                BASE.rmdir()
            except OSError:
                pass
        subprocess.run(["systemctl", "daemon-reload"], timeout=15)
        if nginx_reloaded:
            subprocess.run(["systemctl", "reload", "nginx"], timeout=15)
        if agent_restarted:
            subprocess.run(["systemctl", "restart", "guildvpn-agent.service"], timeout=15)
        if bot_restarted:
            subprocess.run(["systemctl", "restart", "guildvpn-bot.service"], timeout=15)
        raise


if __name__ == "__main__":
    os.umask(0o077)
    try:
        deploy()
    except RuntimeError as error:
        print(f"Android rollout stopped: {error}", file=sys.stderr)
        sys.exit(1)
    except Exception as error:
        print(f"Android rollout stopped: {type(error).__name__}", file=sys.stderr)
        sys.exit(1)
