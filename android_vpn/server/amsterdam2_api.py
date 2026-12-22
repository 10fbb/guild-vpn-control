"""Android gateway with a separate binding for Amsterdam 2."""
import argparse
import http.client
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import time

from phone_api import AgentClient, BindingStore, Gateway, Handler, PREFIX, Rejected, TOKEN_FORMAT, fingerprint

AUTHORITY = "guildmanager.ru"
ALLOWED_ROUTES = {"state", "create", "change", "export"}
LOCAL_ROUTES = ALLOWED_ROUTES | {"disconnect"}
SESSION_LIFETIME = 30 * 86400
STATE_DB = Path("/var/lib/guildvpn-amsterdam2/binding.db")


class ExistingPhoneBinding:
    def authorize(self, token):
        if not TOKEN_FORMAT.fullmatch(token):
            raise Rejected(401, "Нужна действующая привязка телефона.")
        connection = http.client.HTTPSConnection(AUTHORITY, timeout=5)
        try:
            # A missing profile ID is rejected after authentication and before the old VPN agent is called.
            connection.request("POST", PREFIX + "export", body=b"{}", headers={
                "Authorization": "Bearer " + token,
                "Content-Type": "application/json",
                "Accept": "application/json",
            })
            response = connection.getresponse()
            if response.status == 401:
                raise Rejected(401, "Амстердам 1 не подтвердил привязку телефона.")
            if response.status == 400 and response.headers.get_content_type() == "application/json":
                body = response.read(1025)
                if len(body) <= 1024 and json.loads(body) == {
                    "ok": False, "error": "Неверный профиль устройства."
                }:
                    return
        except (OSError, http.client.HTTPException, ValueError):
            pass
        finally:
            connection.close()
        raise Rejected(503, "Не удалось проверить привязку через Амстердам 1. Повторите попытку.")


class SecondGateway(Gateway):
    def dispatch(self, route, method, token, body):
        if route not in ALLOWED_ROUTES:
            raise Rejected(404, "Действие недоступно на Амстердаме 2.")
        return super().dispatch(route, method, token, body)


class LocalBinding(BindingStore):
    def __init__(self, database):
        super().__init__(database)
        with self.open() as db:
            db.execute("CREATE TABLE IF NOT EXISTS activation (id INTEGER PRIMARY KEY CHECK(id=1), claimed INTEGER NOT NULL)")
            db.execute("INSERT OR IGNORE INTO activation(id,claimed) VALUES(1,0)")

    def allow_bootstrap(self):
        with self.open() as db:
            return not db.execute("SELECT claimed FROM activation WHERE id=1").fetchone()[0]

    def authorize(self, token):
        super().authorize(token)
        now = int(time.time())
        with self.open() as db:
            db.execute("UPDATE binding SET token_until=? WHERE id=1 AND token_hash=? AND token_until>? AND token_until<=?",
                       (now + SESSION_LIFETIME, fingerprint(token), now, now + SESSION_LIFETIME - 86400))

    def claim(self, candidate, code=None, *, automatic=False):
        if not isinstance(candidate, str) or len(candidate) != 43 or not TOKEN_FORMAT.fullmatch(candidate):
            raise Rejected(400, "Неверный ключ активации.")
        if not automatic and (not isinstance(code, str) or not TOKEN_FORMAT.fullmatch(code)):
            raise Rejected(401, "Код Амстердама 2 неверен или истёк.")
        now = int(time.time())
        candidate_hash = fingerprint(candidate)
        with self.open() as db:
            db.execute("BEGIN IMMEDIATE")
            pair_hash, pair_until, token_hash, token_until = db.execute(
                "SELECT pair_hash, pair_until, token_hash, token_until FROM binding WHERE id=1").fetchone()
            if token_hash == candidate_hash and token_until and token_until > now:
                return {}
            if automatic:
                claimed = db.execute("SELECT claimed FROM activation WHERE id=1").fetchone()[0]
                if claimed or (pair_until and pair_until > now):
                    raise Rejected(409, "Введите отдельный код Амстердама 2.")
            elif pair_hash != fingerprint(code) or not pair_until or pair_until <= now:
                raise Rejected(401, "Код Амстердама 2 неверен или истёк.")
            db.execute("UPDATE binding SET pair_hash=NULL,pair_until=NULL,token_hash=?,token_until=? WHERE id=1",
                       (candidate_hash, now + SESSION_LIFETIME))
            db.execute("UPDATE activation SET claimed=1 WHERE id=1")
        return {}

    def revoke(self, token=None):
        with self.open() as db:
            db.execute("BEGIN IMMEDIATE")
            if token is not None:
                db.execute("UPDATE binding SET token_hash=NULL,token_until=NULL WHERE id=1 AND token_hash=?",
                           (fingerprint(token),))
            else:
                db.execute("UPDATE binding SET pair_hash=NULL,pair_until=NULL,token_hash=NULL,token_until=NULL WHERE id=1")
            db.execute("UPDATE activation SET claimed=1 WHERE id=1")
        return {}


class Amsterdam2Gateway:
    def __init__(self, primary, local, agent):
        self.primary = primary
        self.local = local
        self.local_gateway = Gateway(local, agent)
        self.legacy_gateway = SecondGateway(primary, agent)

    def dispatch(self, route, method, token, body):
        if route == "local-enroll" and method == "POST":
            if not self.local.allow_bootstrap():
                raise Rejected(409, "Введите отдельный код Амстердама 2.")
            self.primary.authorize(token)
            return self.local.claim(body.get("candidate"), automatic=True)
        if route == "local-pair" and method == "POST":
            return self.local.claim(body.get("candidate"), code=body.get("code"))
        if route.startswith("local-"):
            action = route.removeprefix("local-")
            if action in LOCAL_ROUTES:
                return self.local_gateway.dispatch(action, method, token, body)
            raise Rejected(404, "Действие недоступно на Амстердаме 2.")
        if not self.local.allow_bootstrap():
            raise Rejected(409, "Обновите приложение для доступа к Амстердаму 2.")
        return self.legacy_gateway.dispatch(route, method, token, body)


class Amsterdam2Handler(Handler):
    routes = Handler.routes + tuple("local-" + route for route in sorted(LOCAL_ROUTES | {"enroll", "pair"}))


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("serve", "issue-code", "revoke-phone"), default="serve", nargs="?")
    args = parser.parse_args()
    local = LocalBinding(STATE_DB)
    if args.command == "issue-code":
        print(local.issue_code())
    elif args.command == "revoke-phone":
        local.revoke()
        print("Привязка Амстердама 2 отозвана.")
    else:
        with ThreadingHTTPServer(("127.0.0.1", 18743), Amsterdam2Handler) as server:
            server.gateway = Amsterdam2Gateway(ExistingPhoneBinding(), local, AgentClient("/run/guildvpn/agent.sock"))
            server.serve_forever()


if __name__ == "__main__":
    main()
