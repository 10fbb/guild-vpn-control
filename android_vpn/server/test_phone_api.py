import base64
import http.client
from http.server import HTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import subprocess

from phone_api import BindingStore, Gateway, Handler, PREFIX


class PhoneGatewayTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.calls = []
        self.store = BindingStore(Path(self.directory.name) / "test.db")
        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.server.gateway = Gateway(self.store, self.fake_agent)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02})
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.thread.join)
        self.addCleanup(self.server.shutdown)

    def fake_agent(self, op, **args):
        self.calls.append((op, args))
        if op == "export":
            return {"filename": "test.conf", "content": "[Interface]\nAddress = 192.0.2.2/32\n"}
        return [] if op in ("profiles", "history") else {}

    def call(self, name, body=None, token=None):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=2)
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        try:
            connection.request("GET" if body is None else "POST", PREFIX + name, None if body is None else json.dumps(body), headers)
            result = connection.getresponse()
            self.assertEqual(result.getheader("Cache-Control"), "no-store")
            return result.status, json.loads(result.read())
        finally:
            connection.close()

    def pair(self):
        code = self.store.issue_code()
        status, response = self.call("pair", {"code": code})
        self.assertEqual(status, 200)
        self.assertEqual(self.call("pair", {"code": code})[0], 401)
        return response["result"]["token"]

    def test_unpaired_phone_cannot_read_or_change_vpn(self):
        self.assertEqual(self.call("state")[0], 401)
        self.assertEqual(self.call("create", {"name": "Тест"})[0], 401)
        self.assertEqual(self.calls, [])

    def test_new_phone_revokes_previous_binding(self):
        old, new = self.pair(), self.pair()
        self.assertEqual(self.call("state", token=old)[0], 401)
        self.assertEqual(self.call("state", token=new)[0], 200)
        self.assertEqual(self.call("disconnect", {}, token=new)[0], 200)
        self.assertEqual(self.call("state", token=new)[0], 401)

    def test_expired_code_is_denied(self):
        code = self.store.issue_code()
        with self.store.open() as db:
            db.execute("UPDATE binding SET pair_until=1")
        self.assertEqual(self.call("pair", {"code": code})[0], 401)
        self.assertEqual(self.calls, [])

    def test_agent_has_an_allowlist_and_drops_extraneous_arguments(self):
        token = self.pair()
        self.assertEqual(self.call("restart", {}, token)[0], 404)
        self.assertEqual(self.call("change", {"id": "invalid", "kind": "paused"}, token)[0], 400)
        self.assertEqual(self.calls, [])
        operation = "11b7b9aa-1251-4730-9e2b-55cd3021a83a"
        status, _ = self.call("change", {"id": "ab12ab12ab12", "kind": "paused", "operation": operation, "op": "restart"}, token)
        self.assertEqual(status, 200)
        self.assertEqual(self.calls, [("change", {"id": "ab12ab12ab12", "kind": "paused", "value": None, "operation": operation})])

    def test_owner_can_export_same_profile_as_config_or_qr(self):
        profile = {"id": "ab12ab12ab12"}
        png = b"\x89PNG\r\n\x1a\nfixture"
        with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, png)) as encode:
            self.assertEqual(self.call("export", {**profile, "format": "qr"})[0], 401)
            encode.assert_not_called()
            token = self.pair()
            status, config = self.call("export", profile, token)
            self.assertEqual(status, 200)
            status, qr = self.call("export", {**profile, "format": "qr"}, token)
            self.assertEqual(status, 200)
            self.assertEqual(encode.call_args.kwargs["input"], config["result"]["content"].encode())
            self.assertEqual(qr["result"], {"filename": "test.png", "png": base64.b64encode(png).decode()})
            self.assertEqual(self.call("export", {**profile, "format": "unknown"}, token)[0], 400)


if __name__ == "__main__":
    unittest.main(verbosity=2)
