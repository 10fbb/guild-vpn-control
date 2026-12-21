"""Read-only deployment/security checks; no credentials printed."""
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0,"/opt/guildvpn")
from bot import rpc

def as_user(user, args):
    return subprocess.run(["runuser","-u",user,"--",*args],capture_output=True,timeout=15).returncode

assert as_user("guildvpn",["test","-r","/etc/amnezia/amneziawg/awg0.conf"])!=0
assert as_user("guildvpn",["test","-r","/etc/guildvpn/bot.env"])!=0
assert as_user("guildvpn",["test","-r","/var/lib/guildvpn-agent/state.json"])!=0
assert as_user("guildvpn",["test","-w","/opt/guildvpn/bot.py"])!=0
assert as_user("nobody",["python3","-c","import socket;s=socket.socket(socket.AF_UNIX);s.connect('/run/guildvpn/agent.sock')"])!=0
assert as_user("guildvpn",["python3","-c","import sys;sys.path.insert(0,'/opt/guildvpn');from bot import rpc;assert isinstance(rpc('profiles'), list)"])==0
profiles=rpc("profiles")
active_count=sum(p["state"]=="active" for p in profiles)
state=json.loads(Path("/var/lib/guildvpn-bot/state.json").read_text())
service={name:subprocess.check_output(["systemctl","is-active",name],text=True).strip() for name in ("guildvpn-agent","guildvpn-bot","awg-quick@awg0")}
print(json.dumps({"services":service,"unprivileged_bot_cannot_read_server_keys_or_token_file":True,"unprivileged_bot_cannot_modify_code":True,"other_local_users_cannot_access_agent":True,"authorized_service_can_access_agent":True,"active_profiles":active_count,"revoked_profiles":len([p for p in profiles if p["state"]=="revoked"]),"telegram_offset_persisted":state["offset"]>0,"pending_configuration":rpc("status")["pending"]}))
