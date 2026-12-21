"""Isolated tests only: creates a temporary directory, never accesses live VPN."""
import base64
import json
from pathlib import Path
import subprocess
import sys
import tempfile

payload = json.load(sys.stdin)
with tempfile.TemporaryDirectory(prefix="guildvpn-code-tests-") as temporary:
    for name in ("agent.py", "bot.py", "test_vpn.py"):
        (Path(temporary) / name).write_bytes(base64.b64decode(payload[name]))
    result = subprocess.run([sys.executable, "-m", "unittest", "-v", "test_vpn"], cwd=temporary)
    sys.exit(result.returncode)
