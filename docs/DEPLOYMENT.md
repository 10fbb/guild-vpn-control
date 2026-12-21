# Развёртывание и эксплуатация

Проект рассчитан на Linux с systemd, работающим AmneziaWG `awg0` и существующим HTTPS-виртуальным хостом. Установщик сохраняет действующие профили и сверяет конфигурацию до и после установки. Первоначальные скрипты рассчитаны на известную структуру хоста. Для переноса проверьте пути, адреса, файлы Nginx и текущий набор профилей до запуска.

## Сервисы

| Компонент | Путь или служба |
|---|---|
| Существующий AmneziaWG | `awg-quick@awg0.service`, `/etc/amnezia/amneziawg/awg0.conf` |
| Реестр и локальный агент | `guildvpn-agent.service`, `/var/lib/guildvpn-agent/`, `/run/guildvpn/agent.sock` |
| Проверка перед запуском VPN | `guildvpn-prepare.service` и drop-in `awg-quick@awg0.service.d/guildvpn-prepare.conf` |
| Личный бот | `guildvpn-bot.service`, `/opt/guildvpn/bot.py`, системный пользователь `guildvpn` |
| Android API | `guildvpn-phone.service`, loopback `127.0.0.1:18743`, системный пользователь `guildvpnphone` |
| Привязка Android | `/var/lib/guildvpn-phone/binding.db`, управляющий сокет `/run/guildvpn-phone/control.sock` |
| Выдача APK ботом | `/opt/guildvpn-phone/Guild-VPN-Control.apk` |

## Первичная настройка

1. Установите AmneziaWG на сервере и отдельно проверьте рабочий VPN. Подготовьте Python, `cryptography`, `awg`, `awg-quick`, `dig` и `qrencode`.
2. Создайте бота через BotFather. Проверьте владельца через одноразовое сообщение в личном чате. `vpn_admin/bootstrap_owner.py` принимает JSON со значениями `token`, `username` и `nonce` на stdin. Результат содержит ID владельца и следующий offset. Подавайте данные через защищённый канал.
3. Подготовьте параметры для `vpn_admin/install.py`: `owner`, `offset`, `token`, `endpoint` (внешний адрес AWG с портом), `client_dns`, `expected_peer_count` и `files` с base64 исходниками `agent.py` и `bot.py`. Передайте JSON через SSH stdin. Скрипт отказывается перетирать установленную копию. Секреты остаются в `/etc/guildvpn/bot.env` с правами 0600.
4. Для Android установите HTTP-шлюз и приватный Unix-сокет управления. Проверьте файлы [systemd](../android_vpn/server/guildvpn-phone.service), [лимитов Nginx](../android_vpn/server/nginx-limits.conf) и [маршрута](../android_vpn/server/nginx-location.example.conf). HTTPS-путь клиента задаёт константа `API` в `VpnClient.java`.
5. `android_vpn/server/deploy.py` подготавливает Android для данного развёртывания. Скрипт проверяет контрольные суммы текущих файлов агента, бота и Nginx, проверяет TLS и сохраняет исходные файлы в `/var/backups/`. Подготовьте JSON с полями `expected_nginx`, `expected_agent`, `expected_bot`, `apk_sha256` и файлами в base64. Имена ключей соответствуют файлам `agent.py`, `bot.py`, `phone_api.py`, `guildvpn-phone.service`, `nginx-location.example.conf`, `nginx-limits.conf` и `Guild-VPN-Control.apk`.
6. Проверьте службы, доступность HTTPS и результат `GET /vpn-admin-api/v1/state` без сессии. Ожидается HTTP 401. Выпустите одноразовый код в личном чате и проверьте своё приложение.

Токен Telegram и ключ подписи APK хранятся отдельно. Профили, QR, базы, реальные APK-ключи и копии VPN не входят в Git. Эмуляторный тест шифрует только искусственную сессию.

## Операции

- `systemctl status guildvpn-agent guildvpn-bot guildvpn-phone awg-quick@awg0` показывает состояние служб.
- `journalctl -u guildvpn-agent -u guildvpn-bot -u guildvpn-phone` показывает журнал реализации. История действий с профилями доступна в админке.
- Перезапуск `guildvpn-bot` обновляет интерфейс Telegram. Замену APK на диске бот подхватывает при следующем `/android_app`.
- `publish_apk.py` атомарно заменяет скачиваемый APK после проверки хешей. На stdin подаётся JSON с `expected_sha256` текущего файла, `sha256` новой сборки и `apk` в base64. Сначала проверьте подпись, пакет, повышенную версию и установку поверх предыдущей сборки.
- Внешние изменения состава peers обнаруживаются агентом. Выполните сверку до последующих изменений. Запуск AmneziaWG зависит от сервиса подготовки сроков. Перед удалением подсистемы сначала сохраните реестр и снимите только её systemd drop-in.

## API телефона

Базовый путь `/vpn-admin-api/v1/`. JSON передаётся по HTTPS. Успешный ответ содержит `ok` и `result`, ошибки содержат `ok: false` и `error`. Для действующей сессии передаётся `Authorization: Bearer …`. Завершившаяся или отозванная сессия получает 401.

| Метод | Путь | Назначение |
|---|---|---|
| POST | `pair` | Обмен одноразового `code` на сессию |
| GET | `state` | Статус, профили, журнал и уведомления |
| POST | `create` | Имя, владелец, срок и идентификатор операции |
| POST | `change` | Изменение срока, подписи или доступа конкретного профиля |
| POST | `export` | Сохранённая конфигурация устройства. `format: "conf"` по умолчанию. При `format: "qr"` ответ содержит `filename` и PNG в поле `png` (Base64) |
| POST | `notices` | Настройка уведомления `dns`, `service` или `expiry` |
| POST | `disconnect` | Отзыв текущей сессии телефона |

## Резервирование и ограничения

Бот создаёт зашифрованные локальные копии и восстанавливает из них подписи. Отозванные доступы и новые профили сохраняются. Полная аварийная процедура требует копии, её ключа и сверки состояния VPN. Потеря VPS одновременно затрагивает VPN, бота и локальные копии. Для такой аварии нужен отдельный монитор и внешнее хранение архивов. При выдаче `.conf` через Telegram учитывайте, что файл содержит VPN-ключ и его скачанную копию можно отключить только отзывом профиля.
