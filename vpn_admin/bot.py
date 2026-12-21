"""Private Telegram UI. Standard library only, runs without root privileges."""
import datetime as dt
import html
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

OWNER = int(os.environ.get("GUILDVPN_OWNER", "0"))
SOCKET = os.environ.get("GUILDVPN_SOCKET", "/run/guildvpn/agent.sock")
PHONE_CONTROL = "/run/guildvpn-phone/control.sock"
ANDROID_APK = Path("/opt/guildvpn-phone/Guild-VPN-Control.apk")
TOKEN = os.environ.get("GUILDVPN_TOKEN", "")
TZ = ZoneInfo("Europe/Moscow")
E = html.escape


class BotError(Exception):
    pass


def rpc(op, **kwargs):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(35)
        sock.connect(SOCKET)
        sock.sendall(json.dumps({"op": op, **kwargs}).encode() + b"\n")
        stream = sock.makefile("rb")
        raw = stream.readline(1048577)
        if len(raw) > 1048576:
            raise BotError("Ответ агента слишком большой")
        data = json.loads(raw)
    if not data.get("ok"):
        raise BotError(data.get("error", "Ошибка агента"))
    return data["result"]


def authorized(update, owner):
    q = update.get("callback_query")
    msg = q.get("message", {}) if q else update.get("message", {})
    sender = q.get("from", {}) if q else msg.get("from", {})
    chat = msg.get("chat", {})
    return owner > 0 and sender.get("id") == owner and chat.get("id") == owner and chat.get("type") == "private" and not sender.get("is_bot", False)


def phone_control(command):
    try:
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(4)
            sock.connect(PHONE_CONTROL)
            sock.sendall(command.encode("ascii") + b"\n")
            with sock.makefile("rb") as stream:
                reply = json.loads(stream.readline(2048))
    except (OSError, ValueError):
        raise BotError("Служба привязки Android недоступна.") from None
    if not reply.get("ok"):
        raise BotError("Служба Android отклонила запрос.")
    return reply["result"]


def api(method, **params):
    req = urllib.request.Request("https://api.telegram.org/bot" + TOKEN + "/" + method, json.dumps(params).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=40) as response:
            result = json.load(response)
    except urllib.error.HTTPError as error:
        # Do not log request URLs: they contain the bot token.
        if error.code == 429:
            raise BotError("Telegram временно ограничил запросы") from None
        raise BotError("Telegram API отклонил запрос") from None
    except Exception:
        raise BotError("Telegram API временно недоступен") from None
    if not result.get("ok"):
        raise BotError("Операция Telegram не подтверждена")
    return result["result"]


def upload(method, field, filename, content, caption, *, protect=True):
    boundary = "guildvpn" + secrets.token_hex(16)
    fields = {"chat_id": str(OWNER), "caption": caption, "protect_content": "true" if protect else "false"}
    body = b""
    for key, value in fields.items():
        body += ("--" + boundary + '\r\nContent-Disposition: form-data; name="' + key + '"\r\n\r\n' + value + "\r\n").encode()
    body += ("--" + boundary + '\r\nContent-Disposition: form-data; name="' + field + '"; filename="' + filename + '"\r\nContent-Type: application/octet-stream\r\n\r\n').encode() + content + ("\r\n--" + boundary + "--\r\n").encode()
    request = urllib.request.Request("https://api.telegram.org/bot" + TOKEN + "/" + method, body, {"Content-Type": "multipart/form-data; boundary=" + boundary})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            result = json.load(response)
    except Exception:
        raise BotError("Отправка файла не подтверждена") from None
    if not result.get("ok"):
        raise BotError("Telegram не подтвердил отправку")
    return result["result"]


def rows(*items):
    return {"inline_keyboard": [[{"text": title, "callback_data": action} for title, action in row] for row in items]}


def expiry(value):
    return dt.datetime.fromtimestamp(value, TZ).strftime("%d.%m.%Y %H:%M МСК") if value else "Бессрочно"


def age(value):
    if value is None:
        return "нет зарегистрированного handshake"
    if value < 60:
        return str(value) + " сек назад"
    if value < 3600:
        return str(value // 60) + " мин назад"
    if value < 86400:
        return str(value // 3600) + " ч назад"
    return str(value // 86400) + " дн назад"


class Bot:
    def __init__(self, path):
        if OWNER <= 0 or not TOKEN:
            raise BotError("Владелец и токен должны быть настроены до запуска")
        self.path = Path(path)
        self.state = json.loads(self.path.read_text()) if self.path.exists() else {"offset": int(os.environ.get("GUILDVPN_OFFSET", "0")), "pending": {}, "input": None, "draft": {}, "delete": []}
        self.message_id = None
        self.initialized = False
        self.last_health = None
        self.last_monitor = 0
        self.save()

    def save(self):
        temp = self.path.with_suffix(".tmp")
        with open(temp, "w") as stream:
            os.fchmod(stream.fileno(), 0o600)
            json.dump(self.state, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, self.path)

    def say(self, text, buttons=None):
        params = {"chat_id": OWNER, "text": text, "parse_mode": "HTML", "protect_content": True}
        if buttons:
            params["reply_markup"] = buttons
        if self.message_id:
            try:
                api("editMessageText", message_id=self.message_id, **params)
                return
            except BotError:
                pass
        api("sendMessage", **params)

    def confirm(self, title, action, data=None):
        nonce = secrets.token_hex(8)
        self.state["pending"] = {nonce: {"until": time.time() + 180, "action": action, "data": data or {}}}
        self.save()
        self.say(title + "\n\nПодтверждение действует 3 минуты.", rows([("Подтвердить", "yes:" + nonce)], [("Отмена", "home")]))

    def list_profiles(self):
        return rpc("profiles")

    def get(self, pid):
        found = next((p for p in self.list_profiles() if p["id"] == pid), None)
        if not found:
            raise BotError("Профиль не найден")
        return found

    def home(self):
        self.state["input"] = None
        self.state["pending"] = {}
        self.save()
        self.say("<b>Управление вашим VPN</b>\n\nПриватный бот: доступ только владельцу.\nВыберите действие. Проверки выполняются по запросу и раз в минуту.\n\nНи один профиль не меняется без вашего действия.", rows(
            [("◉ Состояние", "status"), ("♙ Пользователи", "users:0")],
            [("＋ Добавить доступ", "add")],
            [("⌕ Диагностика", "check"), ("⇅ Трафик", "traffic")],
            [("Уведомления", "notices"), ("История", "history")],
            [("Резервные копии", "backups")],
            [("Обслуживание", "maintenance"), ("Доступ и защита", "security")],
            [("Справка", "help")]))

    def status(self):
        s = rpc("status")
        dns = "\n".join(E(host) + ": " + E(value) for host, value in s["dns"].items())
        self.say("<b>Состояние VPN</b>\n\nСлужба: <b>" + E(s["service"]) + "</b>\nИнтерфейс: " + E(s["interface"]) + "\nПрофилей: " + str(s["profiles"]) + "\nРазрешённых: " + str(s["active"]) + "\nHandshake за 5 минут: " + str(s["recent"]) + "\n\n<b>DNS внутри VPN</b>\n" + dns + "\n\nДиск: " + str(s["disk_percent"]) + "% занят\nПамять: " + str(s["memory_available_mib"]) + " МиБ доступно\n\n" + ("⚠ Требуется сверка конфигурации\n" if s["config_drift"] or s["pending"] else "") + "Внешний VPN-тест: ещё не подключён.\nСвежий handshake не равен полной проверке интернета.\n\n" + expiry(s["at"]), rows([("Проверить ещё раз", "status")], [("Главное меню", "home")]))

    def users(self, page=0, query=""):
        profiles = self.list_profiles()
        if query:
            profiles = [p for p in profiles if query.lower() in (p["name"] + " " + p["owner"]).lower()]
        page = max(0, min(page, max(0, (len(profiles) - 1) // 6)))
        icons = {"active": "🟢", "paused": "⏸", "revoked": "⛔"}
        keys = [[(icons[p["state"]] + " " + p["name"] + (" / " + p["owner"] if p["owner"] != "Не назначен" else ""), "p:" + p["id"])] for p in profiles[page*6:page*6+6]]
        if len(profiles) > 6 and not query:
            keys.append([("‹", "users:" + str(max(0, page-1))), (str(page+1) + "/" + str((len(profiles)+5)//6), "users:" + str(page)), ("›", "users:" + str(page+1))])
        keys += [[("Поиск", "search"), ("＋ Добавить", "add")], [("Главное меню", "home")]]
        self.say("<b>Пользователи и устройства</b>\nНайдено: " + str(len(profiles)) + "\n\nПрофили без подписей не означают разных людей. Назначьте владельцев в карточках устройств.", rows(*keys))

    def card(self, pid):
        p = self.get(pid)
        names = {"active": "Разрешён", "paused": "Приостановлен", "revoked": "Отозван"}
        keys = [[("Подписать", "rename:"+pid), ("Назначить владельца", "owner:"+pid)], [("Срок доступа", "expiry:"+pid), ("Конфигурация", "config:"+pid)]]
        if p["state"] != "revoked":
            keys += [[("Приостановить" if p["state"] == "active" else "Возобновить", ("pause:" if p["state"] == "active" else "resume:")+pid)], [("Отозвать устройство", "revoke:"+pid)]]
        keys += [[("Все устройства владельца", "owned:"+pid)], [("‹ К списку", "users:0"), ("Главное меню", "home")]]
        self.say("<b>" + E(p["name"]) + "</b>\n\nВладелец: " + E(p["owner"]) + "\nДоступ: " + names[p["state"]] + "\nСрок: " + expiry(p["expires"]) + "\n\nПоследний handshake: " + age(p["handshake_age"]) + "\nПолучено сервером: %.2f ГБ\nОтправлено сервером: %.2f ГБ" % (p["rx"]/1e9, p["tx"]/1e9) + "\n\nСчётчики накопленные, не расход за месяц.", rows(*keys))

    def configuration(self, pid, *, created=False):
        profile = self.get(pid)
        if not profile["has_client"] or profile["state"] == "revoked":
            self.say("Исходный клиентский файл не сохранён либо доступ отозван.", rows([("К профилю", "p:"+pid)]))
            return
        title = "Доступ создан" if created else "Выдача конфигурации"
        self.say("<b>" + title + "</b>\n\nУстройство: " + E(profile["name"]) +
                 "\nВыберите формат. Файл и QR содержат ключ VPN. Сообщение с конфигурацией удалится через 2 минуты.",
                 rows([("Файл .conf", "file:"+pid), ("QR-код (.png)", "qr:"+pid)], [("К профилю", "p:"+pid)]))

    def ask(self, step, prompt, pid=None):
        self.state["input"] = {"step": step, "id": pid}
        self.save()
        self.say(prompt + "\n\nОтправьте ответ сообщением. /cancel — отмена.", rows([("Отмена", "home")]))

    def expiry_menu(self, pid):
        self.say("<b>Срок доступа</b>\n\nВыберите новый срок от текущего момента. Истёкший приостановленный профиль после продления возобновляется отдельной кнопкой.", rows([("7 дней", "days:"+pid+":7"), ("30 дней", "days:"+pid+":30")], [("90 дней", "days:"+pid+":90"), ("Бессрочно", "days:"+pid+":0")], [("Указать дату", "date:"+pid)], [("Главное меню", "home")]))

    def input_message(self, text):
        ctx = self.state.get("input")
        if not ctx:
            self.home()
            return
        text = text.strip()
        if not text or len(text) > 64 or any(ord(c)<32 for c in text):
            self.say("Введите от 1 до 64 знаков без переносов строк.")
            return
        step, pid = ctx["step"], ctx.get("id")
        if step == "search":
            self.state["input"] = None
            self.users(query=text)
        elif step == "new_owner":
            self.state["draft"] = {"owner": text}
            self.ask("new_device", "<b>Новое устройство</b>\nКак назвать устройство для " + E(text) + "?")
        elif step == "new_device":
            self.state["draft"]["name"] = text
            self.state["input"] = None
            self.expiry_menu("new")
        elif step in ("name", "owner"):
            self.state["input"] = None
            self.confirm("Изменить подпись профиля на <b>" + E(text) + "</b>?", "change", {"id": pid, "kind": step, "value": text})
        elif step == "date":
            try:
                value = int(dt.datetime.strptime(text, "%Y-%m-%d").replace(hour=23, minute=59, tzinfo=TZ).timestamp())
                if value <= time.time():
                    raise ValueError()
            except ValueError:
                self.say("Нужна будущая дата в формате ГГГГ-ММ-ДД. /cancel — отмена.")
                return
            self.state["input"] = None
            self.set_expiry(pid, value)
        self.save()

    def set_expiry(self, pid, value):
        if pid == "new":
            self.state["draft"]["expires"] = value
            draft = self.state["draft"]
            self.confirm("<b>Создать доступ?</b>\n\nВладелец: " + E(draft["owner"]) + "\nУстройство: " + E(draft["name"]) + "\nСрок: " + expiry(value) + "\n\nAmneziaWG, отдельный профиль. Другие подключения сохранятся.", "create", dict(draft))
        else:
            self.confirm("Изменить срок доступа на " + expiry(value) + "?", "change", {"id": pid, "kind": "expires", "value": value})

    def confirmed(self, nonce):
        action = self.state["pending"].pop(nonce, None)
        self.save()
        if not action or action["until"] < time.time():
            self.say("Подтверждение истекло или уже использовано. Откройте действие заново.", rows([("Главное меню", "home")]))
            return
        name, data = action["action"], action["data"]
        if name in ("create", "change", "restore"):
            result = rpc(name, **data, operation=nonce)
            if name == "restore":
                self.say("Подписи восстановлены. Последующие отзывы, сроки и приостановки сохранены.", rows([("Главное меню", "home")]))
            elif name == "create":
                self.configuration(result["id"], created=True)
            else:
                self.card(result["id"])
        elif name == "revoke_owner":
            # Each individual revoke has a deterministic operation ID for retries.
            for i, pid in enumerate(data["ids"]):
                if self.get(pid)["state"] != "revoked":
                    rpc("change", id=pid, kind="revoked", operation=nonce+"_"+str(i))
            self.users()
        elif name in ("file", "qr"):
            content = rpc("export", id=data["id"])
            if name == "file":
                msg = upload("sendDocument", "document", content["filename"], content["content"].encode(), "Профиль VPN. Не пересылайте посторонним. Сообщение будет удалено через 2 минуты; скачанный файл продолжит работать до отзыва доступа.")
            else:
                try:
                    png = subprocess.run(["qrencode", "-t", "PNG", "-s", "8", "-o", "-"],
                                         input=content["content"].encode(), capture_output=True,
                                         check=True, timeout=5).stdout
                except (OSError, subprocess.SubprocessError):
                    self.say("Не удалось создать QR-код. Можно получить файл .conf.", rows([("Файл .conf", "file:"+data["id"])], [("К профилю", "p:"+data["id"])]))
                    return
                filename = Path(content["filename"]).with_suffix(".png").name
                msg = upload("sendDocument", "document", filename, png, "QR для AmneziaWG содержит ключ VPN. Сообщение будет удалено через 2 минуты.")
            self.state["delete"].append({"at": time.time()+120, "id": msg["message_id"]})
            self.save()
            self.say("Конфигурация отправлена только в этот личный чат. Удаление сообщения не отзывает скачанный профиль.", rows([("К профилю", "p:"+data["id"])]))
        elif name == "restart":
            rpc("restart")
            self.status()
        elif name == "android_revoke":
            phone_control("revoke-phone")
            self.say("Доступ телефона отозван. Для новой привязки отправьте /android.", rows([("Главное меню", "home")]))

    def android_code(self):
        code = phone_control("issue-code")["code"]
        message = api("sendMessage", chat_id=OWNER, protect_content=True, disable_notification=True,
                      parse_mode="HTML", text=("<b>Привязка Guild VPN на Android</b>\n\n"
                      "В приложении откройте «Доступ» → «Привязать телефон» и подтвердите блокировку экрана.\n\n"
                      "Вставьте этот одноразовый код в приложение:\n<code>" + E(code) + "</code>\n\n"
                      "Код действует 10 минут. Успешная привязка отключит ранее привязанный телефон. Код никому не передавайте."),
                      reply_markup={"inline_keyboard": [[{"text": "Скопировать код", "copy_text": {"text": code}}]]})
        self.state["delete"].append({"at": time.time() + 600, "id": message["message_id"]})
        self.save()

    def callback(self, action):
        parts = action.split(":")
        kind = parts[0]
        pid = parts[1] if len(parts)>1 else None
        if kind == "home": self.home()
        elif kind in ("status", "check"): self.status()
        elif kind == "users": self.users(int(pid))
        elif kind == "p": self.card(pid)
        elif kind == "add": self.ask("new_owner", "<b>Новый доступ · шаг 1</b>\nВведите имя владельца.")
        elif kind == "search": self.ask("search", "Имя владельца или название устройства?")
        elif kind in ("rename", "owner"):
            self.get(pid)
            self.ask("name" if kind == "rename" else "owner", "Введите новое название устройства." if kind == "rename" else "Введите имя владельца. Одинаковое имя объединяет устройства в списке.", pid)
        elif kind == "expiry": self.expiry_menu(pid)
        elif kind == "days": self.set_expiry(pid, int(time.time())+int(parts[2])*86400 if int(parts[2]) else None)
        elif kind == "date": self.ask("date", "Дата окончания: ГГГГ-ММ-ДД, до 23:59 МСК.", pid)
        elif kind in ("pause", "resume", "revoke"):
            p = self.get(pid)
            label = {"pause": "Приостановить", "resume": "Возобновить", "revoke": "Отозвать"}[kind]
            self.confirm(label+" доступ для <b>"+E(p["name"])+"</b>?"+("\nСтарый файл перестанет работать. Для возврата понадобится новый профиль." if kind=="revoke" else ""), "change", {"id": pid, "kind": {"pause":"paused","resume":"active","revoke":"revoked"}[kind]})
        elif kind == "owned":
            p = self.get(pid)
            if p["owner"] == "Не назначен":
                self.say("Сначала назначьте владельца профилю.", rows([("К профилю", "p:"+pid)])); return
            group = [x for x in self.list_profiles() if x["owner"] == p["owner"]]
            self.say("<b>Устройства: "+E(p["owner"])+"</b>", rows(*[[(x["name"],"p:"+x["id"])] for x in group], [("Отозвать все устройства", "revokeall:"+pid)], [("Главное меню", "home")]))
        elif kind == "revokeall":
            p = self.get(pid)
            if p["owner"] == "Не назначен": raise BotError("Сначала назначьте владельца")
            ids = [x["id"] for x in self.list_profiles() if x["owner"] == p["owner"] and x["state"] != "revoked"]
            self.confirm("Отозвать все устройства владельца <b>"+E(p["owner"])+"</b>? Всего: "+str(len(ids)), "revoke_owner", {"ids": ids})
        elif kind == "config":
            self.configuration(pid)
        elif kind in ("file", "qr"):
            self.confirm("Отправить секретную конфигурацию <b>"+E(self.get(pid)["name"])+"</b> в этот личный Telegram-чат? Telegram получит копию файла.", kind, {"id":pid})
        elif kind == "yes": self.confirmed(pid)
        elif kind == "traffic":
            pp=self.list_profiles()
            self.say("<b>Накопленный трафик</b>\n\nПолучено сервером: %.2f ГБ\nОтправлено сервером: %.2f ГБ\n\nНе месячный расход. Счётчики сбрасываются при пересоздании интерфейса или профиля. Периодическая история пока не собирается."%(sum(x["rx"] for x in pp)/1e9,sum(x["tx"] for x in pp)/1e9), rows([("По устройствам", "users:0")], [("Главное меню", "home")]))
        elif kind == "history":
            records=rpc("history")[:15]
            self.say("<b>Журнал действий</b>\n\n"+"\n\n".join(E(x["at"][:19])+" UTC\n"+E(x["action"]) for x in records) if records else "Журнал пока пуст.", rows([("Главное меню", "home")]))
        elif kind in ("notices", "toggle"):
            if kind=="toggle":
                flags=rpc("notices");rpc("notices",key=pid,value=not flags[pid])
            flags=rpc("notices")
            titles={"dns":"Проблемы DNS","service":"Недоступность VPN","expiry":"Окончание доступа"}
            self.say("<b>Уведомления</b>\n\nПроверка раз в минуту. Авария подтверждается двумя последовательными сбоями. Если упадёт весь сервер, бот также не сможет отправлять сообщения — внешний монитор ещё не подключён.", rows(*[[(('✓ ' if flags[k] else '○ ')+v,'toggle:'+k)] for k,v in titles.items()],[("Главное меню","home")]))
        elif kind == "backups":
            items=rpc("backup_list")[:5]
            self.say("<b>Локальные зашифрованные копии</b>\n\nКопии на этом же сервере не защищают от его полной потери. Ключ восстановления хранится отдельно от архивов на сервере. Вынос за пределы сервера ещё не настроен.", rows([("Создать копию", "backup")], *[[(x,"copy:"+x)] for x in items], [("Главное меню","home")]))
        elif kind == "backup":
            result=rpc("backup");self.say("Зашифрованная локальная копия создана: "+E(result["id"]),rows([("К копиям","backups")]))
        elif kind == "copy":
            self.confirm("Восстановить <b>подписи владельцев и устройств</b> из копии "+E(pid)+"?\n\nОтзывы, сроки, паузы и новые профили сохраняются. Полное аварийное восстановление VPN выполняется отдельно, чтобы случайно не вернуть отозванный доступ.", "restore", {"backup":pid})
        elif kind == "maintenance":
            self.say("<b>Обслуживание</b>\n\nПерезапуск только VPN-службы прервёт текущие VPN-соединения. Сайт и Discord-бот не перезапускаются.",rows([("Перезапустить VPN", "restart")],[("Главное меню","home")]))
        elif kind == "restart": self.confirm("Перезапустить VPN-службу? Подключения всех VPN-клиентов могут прерваться. Перед запуском создаётся копия.","restart")
        elif kind == "security":
            self.say("<b>Доступ и защита</b>\n\nВладелец: ваш подтверждённый Telegram ID.\nДругие аккаунты: игнорируются.\nГруппы: игнорируются.\nПубличная регистрация: отсутствует.\nСмена владельца из Telegram: запрещена.\nБот работает без root; у агента фиксированный список операций.\n\nВидимость профиля бота в поиске Telegram не даёт прав управления.",rows([("Главное меню","home")]))
        elif kind == "help":
            self.say("<b>Справка</b>\n\n/start — меню\n/status — состояние\n/users — устройства\n/add — новый доступ\n/check — диагностика\n/cancel — отмена\n\nПауза обратима. Отзыв требует нового профиля. Сроки указаны по Москве. Один профиль — одно устройство, но копирование файла нельзя надёжно запретить.\n\nQR и .conf импортируйте в совместимый клиент AmneziaWG. При сбое бота сохраняется обычный доступ по SSH.",rows([("Главное меню","home")]))
        else: raise BotError("Неизвестная или устаревшая кнопка")

    def process(self, update):
        if not authorized(update, OWNER):
            return
        callback=update.get("callback_query")
        self.message_id=callback["message"]["message_id"] if callback else None
        if callback:
            api("answerCallbackQuery",callback_query_id=callback["id"])
            self.callback(callback.get("data", ""))
        else:
            text=update["message"].get("text", "")
            actions={"/start":"home","/cancel":"home","/status":"status","/users":"users:0","/add":"add","/check":"check","/help":"help"}
            if text == "/android":
                self.android_code()
            elif text == "/android_app":
                try:
                    apk = ANDROID_APK.read_bytes()
                except OSError:
                    raise BotError("Файл Android пока недоступен.") from None
                upload("sendDocument", "document", ANDROID_APK.name, apk,
                       "Guild VPN Control для Android 8 и новее. После установки запросите код командой /android.", protect=False)
            elif text == "/android_revoke":
                self.confirm("Отозвать доступ привязанного телефона и отменить выданный код?", "android_revoke")
            elif text in actions:self.callback(actions[text])
            elif text.startswith('/start '):self.home()
            else:self.input_message(text)

    def monitor(self):
        if time.time()-self.last_monitor<60:return
        self.last_monitor=time.time()
        self.message_id=None
        flags=rpc("notices")
        status=rpc("status")
        health={"service":status["service"]=="active", "dns":all(v=="NOERROR" for v in status["dns"].values())}
        if not hasattr(self,"health_counts"):
            self.health_counts={k:{"value":v,"count":1,"reported":v} for k,v in health.items()}
            # Existing failures should still be reported after the next confirming check.
            for k,v in health.items():self.health_counts[k]["reported"]=True
        for key,value in health.items():
            item=self.health_counts[key]
            item["count"]=item["count"]+1 if item["value"]==value else 1
            item["value"]=value
            if item["count"]>=2 and item["reported"]!=value:
                if flags[key]:
                    self.say(("🟢 Восстановление: " if value else "⚠ Требует внимания: ")+("VPN-служба" if key=="service" else "DNS внутри VPN"),rows([("Диагностика","check")]))
                item["reported"]=value
        events=rpc("events")
        if events:
            selected=[x["text"] for x in events if flags.get(x["type"],False)]
            if selected:self.say("<b>События VPN</b>\n\n"+"\n".join(E(x) for x in selected[:20]),rows([("Пользователи","users:0")]))
            rpc("ack_events",count=len(events))

    def run(self):
        me=api("getMe")
        if not me.get("is_bot"):raise BotError("Неверный токен")
        hook=api("getWebhookInfo")
        if hook.get("url"):raise BotError("У бота уже настроен webhook, требуется ручная проверка")
        api("setMyCommands",commands=[])
        commands = [("start", "Главное меню"), ("status", "Состояние VPN"), ("users", "Пользователи и устройства"),
                    ("add", "Добавить доступ"), ("check", "Диагностика"), ("android_app", "Скачать приложение Android"),
                    ("android", "Привязать телефон Android"),
                    ("android_revoke", "Отозвать доступ телефона"), ("cancel", "Отмена"), ("help", "Справка")]
        api("setMyCommands", scope={"type": "chat", "chat_id": OWNER},
            commands=[{"command": command, "description": description} for command, description in commands])
        self.message_id=None
        self.home()
        while True:
            try:
                updates=api("getUpdates",offset=self.state["offset"],timeout=20,allowed_updates=["message","callback_query"])
                for update in updates:
                    try:self.process(update)
                    except (BotError,OSError,ValueError,KeyError) as error:
                        if authorized(update,OWNER):
                            self.say(E(str(error)) if isinstance(error,BotError) else "Операция не завершена. Обновите состояние и проверьте журнал.",rows([("Главное меню","home")]))
                    self.state["offset"]=update["update_id"]+1
                    self.save()
                now=time.time()
                for item in self.state["delete"][:]:
                    if item["at"]<=now:
                        try:
                            api("deleteMessage", chat_id=OWNER, message_id=item["id"])
                        except BotError:
                            item["attempts"] = item.get("attempts", 0) + 1
                            if item["attempts"] < 3:
                                item["at"] = now + 60
                                self.save()
                                continue
                        self.state["delete"].remove(item)
                        self.save()
                self.monitor()
            except Exception:
                print("Bot loop temporary failure (secret details suppressed)",flush=True)
                time.sleep(5)


if __name__ == "__main__":
    os.umask(0o077)
    Bot(os.environ.get("GUILDVPN_BOT_STATE", "/var/lib/guildvpn-bot/state.json")).run()
