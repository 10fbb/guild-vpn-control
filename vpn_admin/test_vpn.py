import copy
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import agent
import bot

KEY = "A" * 43 + "="


class Fake:
    def __init__(self):
        self.peers = [KEY]
        self.fail_sync = False
        self.counter = 0

    def __call__(self, args, text=None, timeout=15):
        if args[:2] == ["awg-quick", "strip"]:
            return Path(args[2]).read_text()
        if args[:2] == ["awg", "syncconf"]:
            if self.fail_sync:
                self.fail_sync = False
                raise agent.OperationError("Simulated sync failure")
            self.peers = [agent.fields(p)["publickey"] for p in agent.sections(Path(args[3]).read_text())[1]]
            return ""
        if args[:2] == ["awg", "genkey"]:
            self.counter += 1
            return chr(65+self.counter)*43+"="
        if args[:2] == ["awg", "genpsk"]:
            return "P"*43+"="
        if args[:2] == ["awg", "pubkey"]:
            return chr(75+self.counter)*43+"="
        if args[:2] == ["awg", "show"]:
            if args[3] == "peers": return "\n".join(self.peers)
            if args[3] == "public-key": return "S"*43+"="
            if args[3] == "latest-handshakes": return "\n".join(p+"\t0" for p in self.peers)
            if args[3] == "transfer": return "\n".join(p+"\t0\t0" for p in self.peers)
        raise AssertionError("Unexpected system command: "+str(args))


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix="guildvpn-unit-")
        self.dir=Path(self.temp.name)
        self.config=self.dir/"awg0.conf"
        self.original="[Interface]\nPrivateKey = "+"Z"*43+"=\nAddress = 10.66.66.1/24\nListenPort = 585\nJc = 4\nPostUp = echo untouched\n\n[Peer]\nPublicKey = "+KEY+"\nAllowedIPs = 10.66.66.2/32\n"
        self.config.write_text(self.original)
        self.settings={"state_dir":str(self.dir/"state"),"config_path":str(self.config),"interface":"awg0","client_dns":"10.66.66.1","endpoint":"192.0.2.1:585"}
        self.fake=Fake()
        self.agent=agent.Agent(self.settings,self.fake)
        self.pid=self.agent.state["profiles"][0]["id"]

    def tearDown(self): self.temp.cleanup()
    def call(self,op,**kwargs): return self.agent.dispatch({"op":op,**kwargs})

    def test_import_does_not_change_config(self):
        self.assertEqual(self.config.read_text(),self.original)
        self.assertEqual(self.call("profiles")[0]["has_client"],False)
        self.assertNotIn("public_key",self.call("profiles")[0])

    def test_create_idempotent_and_preserves_old_peer(self):
        data={"owner":"Тест","name":"Телефон","expires":None,"operation":"create_test_123"}
        result=self.call("create",**data)
        self.assertEqual(result,self.call("create",**data))
        self.assertEqual(len(self.fake.peers),2)
        self.assertIn(KEY,self.fake.peers)
        self.assertIn("PostUp = echo untouched",self.config.read_text())
        exported=self.call("export",id=result["id"])["content"]
        self.assertIn("Jc = 4",exported)
        self.assertNotIn("PostUp",exported)
        self.assertNotIn("Z"*43,exported)
        self.assertIn("Address = 10.66.66.3/32",exported)

    def test_pause_resume_revoke(self):
        self.call("change",id=self.pid,kind="paused",operation="pause_test_123")
        self.assertNotIn(KEY,self.fake.peers)
        self.assertNotIn(KEY,self.config.read_text())
        self.call("change",id=self.pid,kind="active",operation="resume_test_123")
        self.assertIn(KEY,self.fake.peers)
        self.call("change",id=self.pid,kind="revoked",operation="revoke_test_123")
        with self.assertRaises(agent.OperationError):self.call("change",id=self.pid,kind="active",operation="revive_test_123")

    def test_drift_blocks_mutation(self):
        self.config.write_text(self.original+"# external edit\n")
        with self.assertRaises(agent.OperationError):self.call("change",id=self.pid,kind="paused",operation="drift_test_123")
        self.assertIn(KEY,self.fake.peers)

    def test_runtime_drift_blocks_mutation(self):
        self.fake.peers.append("X"*43+"=")
        with self.assertRaises(agent.OperationError):self.call("change",id=self.pid,kind="paused",operation="drift_test_123")

    def test_failed_apply_recovers_from_durable_intent(self):
        self.fake.fail_sync=True
        with self.assertRaises(agent.OperationError):self.call("change",id=self.pid,kind="paused",operation="failure_test_123")
        self.assertTrue(json.loads(self.agent.manifest.read_text())["pending"])
        with self.assertRaises(agent.OperationError):self.call("change",id=self.pid,kind="paused",operation="failure_test_123")
        recovered=agent.Agent(self.settings,self.fake)
        self.assertFalse(recovered.state["pending"])
        self.assertNotIn(KEY,self.fake.peers)

    def test_expiry_is_enforced(self):
        self.agent.find(self.pid)["expires"]=int(time.time())-10
        self.agent.save()
        self.agent.expire()
        self.assertEqual(self.agent.find(self.pid)["state"],"paused")
        self.assertNotIn(KEY,self.config.read_text())
        with self.assertRaises(agent.OperationError):self.call("change",id=self.pid,kind="active",operation="expired_test_123")

    def test_backup_cannot_restore_revoked_permission(self):
        bid=self.call("backup")["id"]
        archive=(self.agent.backup_dir/(bid+".fernet")).read_bytes()
        self.assertNotIn(KEY.encode(),archive)
        self.call("change",id=self.pid,kind="revoked",operation="revoke_test_123")
        self.call("restore",backup=bid,operation="restore_test_123")
        self.assertEqual(self.agent.find(self.pid)["state"],"revoked")
        self.assertNotIn(KEY,self.fake.peers)

    def test_expired_peer_removed_before_boot_without_runtime(self):
        self.agent.find(self.pid)["expires"]=int(time.time())-10
        self.agent.save()
        agent.prepare_before_vpn(self.settings)
        self.assertNotIn(KEY,self.config.read_text())
        stored=json.loads(self.agent.manifest.read_text())
        self.assertEqual(stored["profiles"][0]["state"],"paused")
        self.assertFalse(stored["pending"])

    def test_boot_refuses_external_edit(self):
        self.config.write_text(self.original+"# external edit\n")
        with self.assertRaises(agent.OperationError):agent.prepare_before_vpn(self.settings)

    def test_invalid_operation_cannot_execute_command(self):
        with self.assertRaises(agent.OperationError):self.call("shell",command="id")
        with self.assertRaises(agent.OperationError):self.call("restore",backup="../../etc/shadow",operation="restore_test_123")

    def test_invalid_dates_and_labels_do_not_change_state(self):
        with self.assertRaises(agent.OperationError):self.call("change",id=self.pid,kind="owner",value="bad\nname",operation="rename_test_123")
        with self.assertRaises(agent.OperationError):self.call("change",id=self.pid,kind="expires",value=int(time.time())-10,operation="expiry_test_123")
        self.assertEqual(self.config.read_text(),self.original)


class PrivacyTests(unittest.TestCase):
    def message(self,sender=123,chat=123,kind="private"):
        return {"message":{"from":{"id":sender},"chat":{"id":chat,"type":kind},"text":"/status"}}

    def test_only_exact_private_owner_is_authorized(self):
        self.assertTrue(bot.authorized(self.message(),123))
        for update in (self.message(sender=124),self.message(chat=124),self.message(kind="group"),self.message(kind="supergroup"),{}, {"channel_post":{"text":"/status"}}):
            self.assertFalse(bot.authorized(update,123))
        self.assertFalse(bot.authorized(self.message(sender=0,chat=0),0))

    def test_callback_owner_and_private_chat_are_required(self):
        u={"callback_query":{"from":{"id":123},"message":{"chat":{"id":123,"type":"private"}},"data":"restart"}}
        self.assertTrue(bot.authorized(u,123))
        u["callback_query"]["from"]["id"]=456
        self.assertFalse(bot.authorized(u,123))
        u["callback_query"]["from"]["id"]=123
        u["callback_query"]["message"]["chat"]["type"]="group"
        self.assertFalse(bot.authorized(u,123))

    def test_unauthorized_messages_do_not_reach_api_or_agent(self):
        old_owner=bot.OWNER
        bot.OWNER=123
        instance=object.__new__(bot.Bot)
        try:
            for u in (self.message(sender=456),self.message(kind="group"),{"callback_query":{"from":{"id":456},"message":{"chat":{"id":123,"type":"private"}},"data":"restart"}}):
                # Instance deliberately has no fields: any handling beyond auth fails.
                instance.process(u)
        finally:bot.OWNER=old_owner

    def test_android_code_is_delivered_only_to_verified_owner(self):
        instance = object.__new__(bot.Bot)
        instance.state = {"delete": []}
        instance.save = lambda: None
        owner_update = self.message()
        owner_update["message"]["text"] = "/android"
        other_update = self.message(sender=456, chat=456)
        other_update["message"]["text"] = "/android"
        with patch.object(bot, "OWNER", 123), patch.object(bot, "phone_control", return_value={"code": "sample-test-code"}) as control:
            with patch.object(bot, "api", return_value={"message_id": 9}) as telegram:
                instance.process(other_update)
                control.assert_not_called()
                telegram.assert_not_called()
                instance.process(owner_update)
                control.assert_called_once_with("issue-code")
                self.assertEqual(telegram.call_args.args, ("sendMessage",))
                self.assertEqual(telegram.call_args.kwargs["chat_id"], 123)
                self.assertTrue(telegram.call_args.kwargs["protect_content"])
                self.assertEqual(instance.state["delete"][0]["id"], 9)


if __name__=="__main__":unittest.main(verbosity=2)
