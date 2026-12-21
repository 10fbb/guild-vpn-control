"""Read-only checks for the installed Android release. Does not issue pairing codes."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import urllib.request


def run(*items):
    return subprocess.check_output(items, text=True, timeout=15).strip()


env = dict(line.split("=", 1) for line in Path("/etc/guildvpn/bot.env").read_text().splitlines() if "=" in line)
try:
    owner = int(env["GUILDVPN_OWNER"])
    bot_url = "https://api.telegram.org/bot" + env["GUILDVPN_TOKEN"] + "/getMyCommands"
    scopes = {"owner": {"type": "chat", "chat_id": owner}, "public": {"type": "default"}}
    results = {}
    for label, scope in scopes.items():
        request = urllib.request.Request(bot_url, json.dumps({"scope": scope}).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=12) as response:
            data = json.load(response)
        assert data["ok"]
        results[label] = {command["command"] for command in data["result"]}
    assert {"android_app", "android", "android_revoke"} <= results["owner"]
    assert results["public"] == set()
except Exception:
    print("Telegram command scope check failed (credentials suppressed)", file=sys.stderr)
    sys.exit(1)

isolation = subprocess.run(["runuser", "-u", "guildvpnphone", "--", "test", "-r", "/etc/guildvpn/bot.env"], capture_output=True, timeout=10)
assert isolation.returncode == 1
restricted = """import json,socket
with socket.socket(socket.AF_UNIX) as s:
  s.connect('/run/guildvpn/agent.sock')
  s.sendall(b'{"op":"backup_list"}\\n')
  with s.makefile('rb') as f: r=json.loads(f.readline())
assert r['ok'] is False
"""
run("runuser", "-u", "guildvpnphone", "--", "python3", "-c", restricted)
bind = run("ss", "-H", "-ltn", "sport = :18743").splitlines()
assert len(bind) == 1 and bind[0].split()[3] == "127.0.0.1:18743"
assert run("systemctl", "is-active", "nginx", "guildvpn-phone", "guildvpn-agent", "guildvpn-bot", "awg-quick@awg0").splitlines() == ["active"] * 5
assert run("systemctl", "is-enabled", "guildvpn-phone") == "enabled"
apk = Path("/opt/guildvpn-phone/Guild-VPN-Control.apk").read_bytes()
print(json.dumps({"android_commands_in_owner_chat": sorted(results["owner"] & {"android_app", "android", "android_revoke"}),
                  "public_commands": [], "http_listener": "127.0.0.1:18743", "android_agent_scope": "verified",
                  "android_api_user_can_read_bot_token": False, "services": "active", "autostart": "enabled",
                  "apk_sha256": hashlib.sha256(apk).hexdigest()}))
