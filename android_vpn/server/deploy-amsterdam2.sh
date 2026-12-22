#!/usr/bin/env bash
# Run as root on Amsterdam 2 with agent.py, phone_api.py and amsterdam2_api.py in the staging directory.
set -euo pipefail
umask 077
ip -4 -o addr show dev ens192 | grep -qw '185.206.249.192/24'
systemctl is-active --quiet awg-quick@awg0
test ! -e /etc/guildvpn/settings.json
test -s /etc/letsencrypt/live/185.206.249.192/fullchain.pem

getent group guildvpn >/dev/null || groupadd --system guildvpn
id -u guildvpnphone >/dev/null 2>&1 || useradd --system --gid guildvpn --no-create-home --shell /usr/sbin/nologin guildvpnphone
install -d -m 0700 /etc/guildvpn /var/lib/guildvpn-agent
install -d -m 0755 /opt/guildvpn /opt/guildvpn-phone /etc/systemd/system/awg-quick@awg0.service.d
install -m 0644 agent.py /opt/guildvpn/agent.py
install -m 0644 phone_api.py amsterdam2_api.py /opt/guildvpn-phone/
cat >/etc/guildvpn/settings.json <<'EOF'
{
  "interface": "awg0",
  "config_path": "/etc/amnezia/amneziawg/awg0.conf",
  "state_dir": "/var/lib/guildvpn-agent",
  "socket": "/run/guildvpn/agent.sock",
  "bot_user": "guildvpnphone",
  "phone_user": "guildvpnphone",
  "endpoint": "185.206.249.192:585",
  "client_dns": "10.77.77.1"
}
EOF

PYTHONPATH=/opt/guildvpn python3 -B - <<'PY'
import json
from pathlib import Path
import subprocess
from agent import Agent, fields, sections

settings = json.loads(Path('/etc/guildvpn/settings.json').read_text())
profile = Path('/root/guildvpn-new/profiles/GuildVPN-New.conf').read_text()
head, blocks = sections(profile)
private = fields(head)['privatekey']
public = subprocess.run(['awg', 'pubkey'], input=private + '\n', text=True, capture_output=True, check=True).stdout.strip()
agent = Agent(settings)
agent.check_drift()
device = next(p for p in agent.state['profiles'] if p['public_key'] == public)
server_peer = fields(device['block'])
assert len(blocks) == 1 and fields(blocks[0])['presharedkey'] == server_peer['presharedkey']
assert fields(head)['address'] == server_peer['allowedips']
device.update(name='Личное устройство', owner='Владелец', client=profile)
agent.save()
PY

cat >/etc/systemd/system/guildvpn-prepare.service <<'EOF'
[Unit]
Description=Enforce Amsterdam 2 VPN profile expiry before startup
Before=awg-quick@awg0.service

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 -B /opt/guildvpn/agent.py prepare
RemainAfterExit=yes
UMask=0077
NoNewPrivileges=yes
ProtectHome=yes
PrivateTmp=yes
ProtectSystem=strict
ReadWritePaths=/var/lib/guildvpn-agent /etc/amnezia/amneziawg
EOF
cat >/etc/systemd/system/awg-quick@awg0.service.d/guildvpn-prepare.conf <<'EOF'
[Unit]
Requires=guildvpn-prepare.service
After=guildvpn-prepare.service
EOF
cat >/etc/systemd/system/guildvpn-agent.service <<'EOF'
[Unit]
Description=Amsterdam 2 VPN restricted local management agent
After=awg-quick@awg0.service
Requires=awg-quick@awg0.service

[Service]
User=root
Group=guildvpn
ExecStart=/usr/bin/python3 -B /opt/guildvpn/agent.py
Restart=on-failure
RestartSec=5
RuntimeDirectory=guildvpn
RuntimeDirectoryMode=0750
UMask=0077
NoNewPrivileges=yes
ProtectHome=yes
PrivateTmp=yes
ProtectSystem=strict
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
ReadWritePaths=/var/lib/guildvpn-agent /etc/amnezia/amneziawg /run/guildvpn
RestrictAddressFamilies=AF_UNIX AF_NETLINK AF_INET AF_INET6
CapabilityBoundingSet=CAP_NET_ADMIN CAP_CHOWN CAP_DAC_OVERRIDE CAP_FOWNER

[Install]
WantedBy=multi-user.target
EOF
cat >/etc/systemd/system/guildvpn-amsterdam2-api.service <<'EOF'
[Unit]
Description=Amsterdam 2 Android VPN management gateway
After=network-online.target guildvpn-agent.service
Wants=network-online.target
Requires=guildvpn-agent.service

[Service]
User=guildvpnphone
Group=guildvpn
ExecStart=/usr/bin/python3 -B /opt/guildvpn-phone/amsterdam2_api.py
Restart=on-failure
RestartSec=5
StateDirectory=guildvpn-amsterdam2
StateDirectoryMode=0700
UMask=0077
NoNewPrivileges=yes
ProtectHome=yes
PrivateTmp=yes
ProtectSystem=strict
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6
CapabilityBoundingSet=
InaccessiblePaths=/etc/guildvpn /var/lib/guildvpn-agent /etc/amnezia/amneziawg

[Install]
WantedBy=multi-user.target
EOF

cat >/etc/nginx/conf.d/guildvpn-amsterdam2.conf <<'EOF'
limit_req_zone $binary_remote_addr zone=guildvpn_secondary_per_ip:1m rate=2r/s;
limit_req_zone $server_addr zone=guildvpn_secondary_total:1m rate=2r/s;
server {
    listen 185.206.249.192:443 ssl default_server;
    server_name 185.206.249.192;
    ssl_certificate /etc/letsencrypt/live/185.206.249.192/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/185.206.249.192/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    access_log off;
    location ^~ /vpn-admin-api/v1/ {
        limit_req zone=guildvpn_secondary_per_ip burst=6 nodelay;
        limit_req zone=guildvpn_secondary_total burst=8 nodelay;
        limit_req_status 429;
        client_max_body_size 4k;
        client_body_timeout 5s;
        proxy_read_timeout 30s;
        proxy_cache off;
        proxy_set_header Authorization $http_authorization;
        proxy_pass http://127.0.0.1:18743;
    }
    location / { return 404; }
}
EOF
cat >/etc/systemd/system/guildvpn-certbot.service <<'EOF'
[Unit]
Description=Renew the Android IP certificate on Amsterdam 2
After=network-online.target nginx.service
Wants=network-online.target nginx.service

[Service]
Type=oneshot
ExecStart=/opt/guildvpn-certbot/bin/certbot renew --quiet --deploy-hook "/usr/bin/systemctl reload nginx"
EOF
cat >/etc/systemd/system/guildvpn-certbot.timer <<'EOF'
[Unit]
Description=Renew the Amsterdam 2 certificate twice daily

[Timer]
OnCalendar=*-*-* 02,14:00:00
Persistent=true

[Install]
WantedBy=timers.target
EOF
chmod 0644 /etc/systemd/system/guildvpn-{prepare,agent,amsterdam2-api,certbot}.service \
    /etc/systemd/system/guildvpn-certbot.timer /etc/systemd/system/awg-quick@awg0.service.d/guildvpn-prepare.conf \
    /etc/nginx/conf.d/guildvpn-amsterdam2.conf
systemctl daemon-reload
nginx -t
systemctl enable --now guildvpn-agent guildvpn-amsterdam2-api guildvpn-certbot.timer
for _ in $(seq 1 10); do
    status=$(curl -s --max-time 1 -o /dev/null -w '%{http_code}' http://127.0.0.1:18743/vpn-admin-api/v1/state || true)
    if [ "$status" = 401 ]; then break; fi
    sleep 1
done
test "$status" = 401
systemctl reload nginx
ufw allow in on ens192 to 185.206.249.192 port 443 proto tcp comment 'Guild VPN Android HTTPS'
systemctl is-active guildvpn-agent guildvpn-amsterdam2-api guildvpn-certbot.timer awg-quick@awg0
