"""Android management gateway for Amsterdam 2. Amsterdam 1 remains the pairing authority."""
import http.client
from http.server import ThreadingHTTPServer
import json

from phone_api import AgentClient, Gateway, Handler, PREFIX, Rejected, TOKEN_FORMAT

AUTHORITY = "guildmanager.ru"
ALLOWED_ROUTES = {"state", "create", "change", "export"}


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


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 18743), Handler) as server:
        server.gateway = SecondGateway(ExistingPhoneBinding(), AgentClient("/run/guildvpn/agent.sock"))
        server.serve_forever()
