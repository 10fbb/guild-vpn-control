"""Initial deployment. Receives sources and secrets through encrypted SSH stdin."""
import base64
import grp
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import pwd
import re
import subprocess
import sys

payload = json.load(sys.stdin)
os.umask(0o077)
base = Path("/opt/guildvpn")
etc = Path("/etc/guildvpn")
units = Path("/etc/systemd/system")
dropin = units / "awg-quick@awg0.service.d" / "guildvpn-prepare.conf"
targets = [base, etc, units/"guildvpn-agent.service", units/"guildvpn-bot.service", units/"guildvpn-prepare.service", dropin]
if any(p.exists() for p in targets):
    raise SystemExit("Initial deployment refuses to overwrite an existing target")
try:
    pwd.getpwnam("guildvpn")
    raise SystemExit("User guildvpn already exists; inspect before deployment")
except KeyError:
    pass
owner = payload.get("owner")
if type(owner) is not int or owner <= 0 or not re.fullmatch(r"\d{6,}:[A-Za-z0-9_-]{20,}", payload.get("token", "")):
    raise SystemExit("Owner/token validation failed")
endpoint = payload.get("endpoint", "")
client_dns = str(ipaddress.ip_address(payload["client_dns"]))
expected_peer_count = payload.get("expected_peer_count")
if (not re.fullmatch(r"(?:[A-Za-z0-9.-]+|\[[0-9A-Fa-f:]+\]):[0-9]{1,5}", endpoint)
        or not 1 <= int(endpoint.rsplit(":", 1)[1]) <= 65535
        or type(expected_peer_count) is not int or expected_peer_count < 0):
    raise SystemExit("Endpoint or expected peer count is invalid")
config = Path("/etc/amnezia/amneziawg/awg0.conf")
before = hashlib.sha256(config.read_bytes()).hexdigest()
runtime_before = subprocess.check_output(["awg","show","awg0","peers"],text=True).split()
if len(runtime_before) != expected_peer_count:
    raise SystemExit("Peer inventory changed: inspect before deploying")
subprocess.run(["python3","-c","from cryptography.fernet import Fernet"],check=True)
for executable in ("awg","awg-quick","qrencode","dig"):
    import shutil
    if not shutil.which(executable):raise SystemExit("Required preinstalled tool missing: "+executable)
subprocess.run(["useradd","--system","--user-group","--home-dir","/var/lib/guildvpn-bot","--shell","/usr/sbin/nologin","guildvpn"],check=True)
account=pwd.getpwnam("guildvpn")
base.mkdir(mode=0o755)
os.chmod(base,0o755)
etc.mkdir(mode=0o750)
os.chmod(etc,0o750)
os.chown(etc,0,account.pw_gid)
for name in ("agent.py","bot.py"):
    content=base64.b64decode(payload["files"][name])
    compile(content,name,"exec")
    (base/name).write_bytes(content)
    os.chmod(base/name,0o644)
settings={"interface":"awg0","config_path":str(config),"state_dir":"/var/lib/guildvpn-agent","socket":"/run/guildvpn/agent.sock","bot_user":"guildvpn","endpoint":endpoint,"client_dns":client_dns,"owner_id":owner}
(etc/"settings.json").write_text(json.dumps(settings))
os.chmod(etc/"settings.json",0o640)
os.chown(etc/"settings.json",0,account.pw_gid)
(etc/"bot.env").write_text("GUILDVPN_TOKEN="+payload["token"]+"\nGUILDVPN_OWNER="+str(payload["owner"])+"\nGUILDVPN_OFFSET="+str(payload["offset"])+"\nPYTHONUNBUFFERED=1\n")
os.chmod(etc/"bot.env",0o600)
state=Path(settings["state_dir"])
state.mkdir(mode=0o700)
bot_state=Path("/var/lib/guildvpn-bot")
bot_state.mkdir(mode=0o700)
os.chown(bot_state,account.pw_uid,account.pw_gid)
sys.path.insert(0,str(base))
from agent import Agent
agent=Agent(settings)
agent.backup()
if len(agent.state["profiles"]) != expected_peer_count or hashlib.sha256(config.read_bytes()).hexdigest() != before:
    raise SystemExit("Import unexpectedly changed VPN config; refusing startup")
prepare_unit="""[Unit]
Description=Enforce VPN profile expiry before first VPN start
Before=awg-quick@awg0.service

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 /opt/guildvpn/agent.py prepare
RemainAfterExit=yes
UMask=0077
NoNewPrivileges=yes
ProtectHome=yes
PrivateTmp=yes
ProtectSystem=strict
ReadWritePaths=/var/lib/guildvpn-agent /etc/amnezia/amneziawg

[Install]
WantedBy=multi-user.target
"""
agent_unit="""[Unit]
Description=Guild VPN restricted local management agent
After=network.target awg-quick@awg0.service
Wants=awg-quick@awg0.service

[Service]
Type=simple
User=root
Group=guildvpn
ExecStart=/usr/bin/python3 /opt/guildvpn/agent.py
Restart=on-failure
RestartSec=5
RuntimeDirectory=guildvpn
RuntimeDirectoryMode=0750
UMask=0077
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
LockPersonality=yes
ReadWritePaths=/var/lib/guildvpn-agent /etc/amnezia/amneziawg /run/guildvpn
RestrictAddressFamilies=AF_UNIX AF_NETLINK AF_INET AF_INET6
CapabilityBoundingSet=CAP_NET_ADMIN CAP_CHOWN CAP_DAC_OVERRIDE CAP_FOWNER

[Install]
WantedBy=multi-user.target
"""
bot_unit="""[Unit]
Description=Private Guild VPN Telegram bot
After=network-online.target guildvpn-agent.service
Wants=network-online.target guildvpn-agent.service

[Service]
Type=simple
User=guildvpn
Group=guildvpn
EnvironmentFile=/etc/guildvpn/bot.env
ExecStart=/usr/bin/python3 /opt/guildvpn/bot.py
Restart=on-failure
RestartSec=5
UMask=0077
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
LockPersonality=yes
CapabilityBoundingSet=
ReadWritePaths=/var/lib/guildvpn-bot
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6

[Install]
WantedBy=multi-user.target
"""
for name,content in [("guildvpn-prepare.service",prepare_unit),("guildvpn-agent.service",agent_unit),("guildvpn-bot.service",bot_unit)]:
    (units/name).write_text(content)
    os.chmod(units/name,0o644)
dropin.parent.mkdir(mode=0o755,exist_ok=True)
dropin.write_text("[Unit]\nRequires=guildvpn-prepare.service\nAfter=guildvpn-prepare.service\n")
os.chmod(dropin,0o644)
subprocess.run(["systemd-analyze","verify",str(units/"guildvpn-prepare.service"),str(units/"guildvpn-agent.service"),str(units/"guildvpn-bot.service")],check=True)
subprocess.run(["systemctl","daemon-reload"],check=True)
subprocess.run(["systemctl","start","guildvpn-prepare.service"],check=True)
subprocess.run(["systemctl","enable","--now","guildvpn-agent.service","guildvpn-bot.service"],check=True)
after=hashlib.sha256(config.read_bytes()).hexdigest()
runtime_after=subprocess.check_output(["awg","show","awg0","peers"],text=True).split()
print(json.dumps({"installed":True,"vpn_config_unchanged":before==after,"existing_peers_unchanged":set(runtime_before)==set(runtime_after),"peer_count":len(runtime_after),"private_owner":payload["owner"]}))
