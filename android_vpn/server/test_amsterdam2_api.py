import tempfile
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from amsterdam2_api import AUTHORITY, Amsterdam2Gateway, ExistingPhoneBinding, LocalBinding, SecondGateway
from phone_api import Rejected, fingerprint


class SecondGatewayTests(unittest.TestCase):
    token = "emulator-owner-with-no-live-access"

    def setUp(self):
        self.store = ExistingPhoneBinding()
        self.agent = Mock(return_value={})
        self.gateway = SecondGateway(self.store, self.agent)

    def authority_response(self, factory, status, body=b""):
        response = factory.return_value.getresponse.return_value
        response.status = status
        response.headers.get_content_type.return_value = "application/json"
        response.read.return_value = body

    @patch("amsterdam2_api.http.client.HTTPSConnection")
    def test_allowed_request_only_checks_binding_on_primary(self, factory):
        self.authority_response(factory, 400, '{"ok":false,"error":"Неверный профиль устройства."}'.encode())
        self.gateway.dispatch("export", "POST", self.token, {"id": "ab12ab12ab12"})
        factory.assert_called_once_with(AUTHORITY, timeout=5)
        factory.return_value.request.assert_called_once_with("POST", "/vpn-admin-api/v1/export", body=b"{}", headers={
            "Authorization": "Bearer " + self.token, "Content-Type": "application/json", "Accept": "application/json",
        })
        self.agent.assert_called_once_with("export", id="ab12ab12ab12")

    @patch("amsterdam2_api.http.client.HTTPSConnection")
    def test_only_exact_validation_response_authorizes(self, factory):
        for status, body, expected in [(401, b"", 401), (400, b"{}", 503), (200, b"{}", 503), (429, b"", 503)]:
            with self.subTest(status=status):
                self.authority_response(factory, status, body)
                with self.assertRaises(Rejected) as rejected:
                    self.gateway.dispatch("state", "GET", self.token, {})
                self.assertEqual(rejected.exception.status, expected)
        self.agent.assert_not_called()

    @patch("amsterdam2_api.http.client.HTTPSConnection")
    def test_invalid_token_and_pairing_controls_do_not_contact_primary(self, factory):
        with self.assertRaises(Rejected) as unauthorized:
            self.gateway.dispatch("state", "GET", "", {})
        self.assertEqual(unauthorized.exception.status, 401)
        for route in ("pair", "disconnect", "notices"):
            with self.assertRaises(Rejected) as unavailable:
                self.gateway.dispatch(route, "POST", self.token, {})
            self.assertEqual(unavailable.exception.status, 404)
        factory.assert_not_called()
        self.agent.assert_not_called()


class IndependentBindingTests(unittest.TestCase):
    primary_token = "primary-session-token-not-for-production"
    secondary_token = "a" * 43
    replacement = "b" * 43

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = LocalBinding(Path(directory.name) / "test.db")
        self.primary = Mock()
        self.agent = Mock(return_value={})
        self.api = Amsterdam2Gateway(self.primary, self.store, self.agent)

    def test_existing_phone_enrolls_and_can_manage_with_primary_offline(self):
        self.api.dispatch("local-enroll", "POST", self.primary_token, {"candidate": self.secondary_token})
        self.primary.authorize.assert_called_once_with(self.primary_token)
        self.primary.reset_mock()
        self.primary.authorize.side_effect = Rejected(503, "primary offline")
        self.api.dispatch("local-state", "GET", self.secondary_token, {})
        op = "11b7b9aa-1251-4730-9e2b-55cd3021a83a"
        self.api.dispatch("local-create", "POST", self.secondary_token, {"name": "Test", "owner": "Owner", "operation": op})
        self.api.dispatch("local-change", "POST", self.secondary_token, {"id": "ab12ab12ab12", "kind": "revoked", "operation": op})
        self.api.dispatch("local-export", "POST", self.secondary_token, {"id": "ab12ab12ab12"})
        self.agent.assert_any_call("create", name="Test", owner="Owner", expires=None, operation=op)
        self.agent.assert_any_call("change", id="ab12ab12ab12", kind="revoked", value=None, operation=op)
        self.agent.assert_any_call("export", id="ab12ab12ab12")
        self.primary.authorize.assert_not_called()
        with self.store.open() as db:
            self.assertEqual(db.execute("SELECT token_hash FROM binding").fetchone()[0], fingerprint(self.secondary_token))

    def test_manual_code_activates_and_recovers_without_primary(self):
        self.primary.authorize.side_effect = Rejected(503, "primary offline")
        code = self.store.issue_code()
        self.api.dispatch("local-pair", "POST", "", {"candidate": self.secondary_token, "code": code})
        self.api.dispatch("local-state", "GET", self.secondary_token, {})
        with self.assertRaises(Rejected) as refused:
            self.api.dispatch("local-pair", "POST", "", {"candidate": self.replacement, "code": code})
        self.assertEqual(refused.exception.status, 401)
        self.primary.authorize.assert_not_called()

    def test_revocation_removes_local_and_legacy_access(self):
        code = self.store.issue_code()
        self.api.dispatch("local-pair", "POST", "", {"candidate": self.secondary_token, "code": code})
        self.api.dispatch("local-disconnect", "POST", self.secondary_token, {})
        for route, method, token, body, status in (
            ("local-state", "GET", self.secondary_token, {}, 401),
            ("state", "GET", self.primary_token, {}, 409),
            ("local-enroll", "POST", self.primary_token, {"candidate": self.replacement}, 409),
        ):
            with self.assertRaises(Rejected) as refused:
                self.api.dispatch(route, method, token, body)
            self.assertEqual(refused.exception.status, status)
        self.primary.authorize.assert_not_called()
