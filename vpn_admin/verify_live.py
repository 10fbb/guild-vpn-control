"""One temporary profile lifecycle, existing clients untouched. Never prints keys."""
import json
import os
import subprocess
import sys
import time

sys.path.insert(0,"/opt/guildvpn")
from bot import rpc

before=set(subprocess.check_output(["awg","show","awg0","peers"],text=True).split())
original=rpc("profiles")
pid=None
result={"original_profiles":len(original)}
try:
    pid=rpc("create",owner="Служебная проверка",name="Проверка запуска · не использовать",expires=int(time.time())+600,operation="initial_live_create_20261220")["id"]
    client=rpc("export",id=pid)
    result["client_config_available"]=client["content"].startswith("[Interface]\nPrivateKey = ")
    after_create=set(subprocess.check_output(["awg","show","awg0","peers"],text=True).split())
    assert before.issubset(after_create) and len(after_create)==len(before)+1
    result["creation_preserved_all_existing_peers"]=True
    rpc("change",id=pid,kind="paused",operation="initial_live_pause_20261220")
    assert set(subprocess.check_output(["awg","show","awg0","peers"],text=True).split())==before
    result["pause_verified"]=True
    rpc("change",id=pid,kind="active",operation="initial_live_resume_20261220")
    assert len(subprocess.check_output(["awg","show","awg0","peers"],text=True).split())==len(before)+1
    result["resume_verified"]=True
finally:
    if pid:
        rpc("change",id=pid,kind="revoked",operation="initial_live_revoke_20261220")
        result["test_profile_revoked"]=True
final=set(subprocess.check_output(["awg","show","awg0","peers"],text=True).split())
assert final==before
assert all(p["state"]=="active" for p in rpc("profiles") if p["id"] in {x["id"] for x in original})
result["original_runtime_peers_unchanged"]=True
result["runtime_peer_count"]=len(final)
result["test_profile_id"]=pid
print(json.dumps(result,ensure_ascii=False))
