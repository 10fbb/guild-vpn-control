"""Publish a verified APK to the existing owner bot without a service restart."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile

APK = Path("/opt/guildvpn-phone/Guild-VPN-Control.apk")
PAIRING = "file:/var/lib/guildvpn-phone/binding.db?mode=ro"
payload = json.load(sys.stdin)


def digest(content):
    return hashlib.sha256(content).hexdigest()


def pairing_state():
    with sqlite3.connect(PAIRING, uri=True) as db:
        return db.execute("SELECT id, token_hash, token_until FROM binding").fetchall()


def atomic_write(path, content, mode):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
            temporary.chmod(mode)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


previous = APK.read_bytes()
new = base64.b64decode(payload["apk"], validate=True)
expected = payload["expected_sha256"]
if not re.fullmatch(r"[a-f0-9]{64}", expected) or digest(previous) != expected:
    raise SystemExit("Current download differs from the verified baseline")
if len(new) > 5_000_000 or not new.startswith(b"PK\x03\x04") or digest(new) != payload["sha256"]:
    raise SystemExit("APK payload did not match the verified build")
before = pairing_state()
backup = Path(tempfile.mkdtemp(prefix="guildvpn-apk-", dir="/var/backups"))
atomic_write(backup / APK.name, previous, 0o600)
try:
    atomic_write(APK, new, 0o644)
    if digest(APK.read_bytes()) != payload["sha256"]:
        raise RuntimeError("Published file checksum mismatch")
except Exception:
    atomic_write(APK, previous, 0o644)
    raise
print(json.dumps({"apk_sha256": digest(new), "pairing_unchanged": pairing_state() == before,
                  "binding_present": any(row[1] for row in before), "previous_apk": str(backup / APK.name)}))
