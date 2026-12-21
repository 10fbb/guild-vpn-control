"""Run on server over stdin; secrets arrive through stdin, not command arguments."""
import json
import sys
import urllib.request

data = json.load(sys.stdin)
try:
    with urllib.request.urlopen("https://api.telegram.org/bot" + data["token"] + "/getMe", timeout=15) as response:
        identity = json.load(response)
    if identity.get("result", {}).get("username", "").lower() != data["username"].lstrip("@").lower():
        raise ValueError("Wrong bot identity")
    with urllib.request.urlopen("https://api.telegram.org/bot" + data["token"] + "/getWebhookInfo", timeout=15) as response:
        info = json.load(response).get("result", {})
    print(json.dumps({"verified_bot": identity["result"]["username"], "webhook_present": bool(info.get("url")), "pending_updates": info.get("pending_update_count")}), file=sys.stderr)
    body = json.dumps({"timeout": 5, "allowed_updates": ["message", "callback_query"]}).encode()
    request = urllib.request.Request("https://api.telegram.org/bot" + data["token"] + "/getUpdates", body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=15) as response:
        updates = json.load(response)
    matches = [u["message"] for u in updates.get("result", []) if u.get("message", {}).get("text") == "/start bind_" + data["nonce"]]
    matches = [m for m in matches if m["chat"]["type"] == "private" and m["chat"]["id"] == m["from"]["id"] and not m["from"].get("is_bot")]
    owners = {m["from"]["id"] for m in matches}
    if len(owners) != 1:
        print(json.dumps({"binding_found": False, "update_count": len(updates.get("result", [])), "message_types": [list(u.keys()) for u in updates.get("result", [])]}))
        sys.exit(2)
    print(json.dumps({"owner": owners.pop(), "offset": max(u["update_id"] for u in updates["result"]) + 1}))
except Exception as error:
    print("Owner binding failed: " + type(error).__name__ + " (secret details suppressed)", file=sys.stderr)
    sys.exit(1)
