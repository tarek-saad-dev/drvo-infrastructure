#!/usr/bin/env bash
# Deploys Odoo 20.0 from tarek-saad-dev/odoo-20 via systemd + Python 3.12 venv + PostgreSQL.
# Runs as root through the existing drvo-automation SSH gateway.
# stdin: "<40-char sha> <domain or ->"
# Touches only: user odoo20, PG role odoo20, /opt/odoo20, /etc/odoo20, /var/lib/odoo20,
# /var/log/odoo20, /etc/systemd/system/odoo20.service, and (if domain != -) /etc/nginx/sites-*/odoo20.conf.
set -Eeuo pipefail
set +x
umask 077
cd /
(( EUID == 0 && $# == 0 )) || exit 1
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

IFS=' ' read -r sha domain
[[ "$sha" =~ ^[0-9a-f]{40}$ ]] || { echo ODOO20_INVALID_SHA; exit 1; }
[[ "$domain" == - || "$domain" =~ ^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}$ ]] || { echo ODOO20_INVALID_DOMAIN; exit 1; }

exec 9>/run/lock/odoo-20-deploy.lock
flock -n 9 || { echo ODOO20_LOCK_BUSY; exit 1; }

avail() { df -Pk / | awk 'NR==2 {print $4}'; }
echo "DISK_AVAILABLE_KIB_BEFORE=$(avail)"
(( $(avail) > 5242880 )) || { echo ODOO20_LOW_DISK; exit 1; }
awk '/^MemAvailable:/ {print "MEM_AVAILABLE_KIB="$2; if($2<2097152) exit 1}' /proc/meminfo || { echo ODOO20_LOW_MEMORY; exit 1; }

port=8069
if ss -H -ltn "sport = :$port" | grep . >/dev/null && ! systemctl is-active --quiet odoo20.service; then
  echo ODOO20_PORT_CONFLICT
  exit 1
fi

# 1. Dedicated unprivileged system user
if ! id -u odoo20 >/dev/null 2>&1; then
  useradd --system --user-group --create-home --home-dir /var/lib/odoo20 --shell /usr/sbin/nologin odoo20
fi

# 2. Install only missing Ubuntu 24.04 system dependencies for Odoo 20.0
pkgs=(
  git curl ca-certificates openssl
  python3-venv python3-dev build-essential
  libpq-dev libxml2-dev libxslt1-dev libldap2-dev libsasl2-dev
  libssl-dev libjpeg-dev zlib1g-dev libffi-dev libmagic1
)
missing=()
for p in "${pkgs[@]}"; do
  dpkg -s "$p" >/dev/null 2>&1 || missing+=("$p")
done
if (( ${#missing[@]} > 0 )); then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  apt-get install -y -qq --no-install-recommends "${missing[@]}"
  echo "ODOO20_APT_INSTALLED=${#missing[@]}"
fi

# 3. Directories
install -d -m 0755 -o odoo20 -g odoo20 /opt/odoo20 /opt/odoo20/src
install -d -m 0750 -o odoo20 -g odoo20 /var/lib/odoo20 /var/log/odoo20
install -d -m 0750 -o root -g odoo20 /etc/odoo20

# 4. PostgreSQL role + /etc/odoo20/odoo.conf (preserve existing secrets on redeploy)
conf=/etc/odoo20/odoo.conf
if [[ ! -f "$conf" ]]; then
  db_pass=$(openssl rand -hex 20)
  admin_pass=$(openssl rand -hex 16)
  role_exists=$(su - postgres -c "psql -tAc \"SELECT 1 FROM pg_roles WHERE rolname='odoo20'\"" | tr -d '[:space:]')
  if [[ "$role_exists" == "1" ]]; then
    su - postgres -c "psql -v ON_ERROR_STOP=1 -c \"ALTER ROLE odoo20 WITH LOGIN CREATEDB PASSWORD '$db_pass';\"" >/dev/null
  else
    su - postgres -c "psql -v ON_ERROR_STOP=1 -c \"CREATE ROLE odoo20 WITH LOGIN CREATEDB PASSWORD '$db_pass';\"" >/dev/null
  fi
  http_if="0.0.0.0"
  [[ "$domain" != - ]] && http_if="127.0.0.1"
  cat > "$conf" <<EOF
[options]
admin_passwd = $admin_pass
db_host = 127.0.0.1
db_port = 5432
db_user = odoo20
db_password = $db_pass
addons_path = /opt/odoo20/src/odoo/addons,/opt/odoo20/src/addons
data_dir = /var/lib/odoo20
logfile = /var/log/odoo20/odoo.log
http_interface = $http_if
http_port = $port
proxy_mode = True
workers = 2
limit_memory_soft = 2147483648
limit_memory_hard = 2684354560
EOF
  chown root:odoo20 "$conf"
  chmod 0640 "$conf"
  unset db_pass admin_pass
  echo ODOO20_CONFIG_CREATED
else
  echo ODOO20_CONFIG_PRESERVED
fi

# 5. Fetch exact pinned commit as unprivileged odoo20 user (shallow to save disk)
current_sha=$(su -s /bin/bash odoo20 -c "git -C /opt/odoo20/src rev-parse HEAD 2>/dev/null || true")
if [[ "$current_sha" != "$sha" ]]; then
  su -s /bin/bash odoo20 -c "
  set -Eeuo pipefail
  cd /opt/odoo20/src
  if [[ ! -d .git ]]; then
    git init -q
    git remote add origin https://github.com/tarek-saad-dev/odoo-20.git
  else
    git remote set-url origin https://github.com/tarek-saad-dev/odoo-20.git
  fi
  git fetch --depth 1 -q origin '$sha'
  git checkout --detach --force -q '$sha'
  "
  echo "ODOO20_CHECKOUT_SHA=$sha"
else
  echo "ODOO20_CHECKOUT_UNCHANGED=$sha"
fi

# 6. Python 3.12 virtualenv + requirements as odoo20 user
if [[ "$current_sha" != "$sha" || ! -x /opt/odoo20/venv/bin/python ]]; then
  su -s /bin/bash odoo20 -c "
  set -Eeuo pipefail
  if [[ ! -x /opt/odoo20/venv/bin/python ]]; then
    /usr/bin/python3.12 -m venv /opt/odoo20/venv
  fi
  /opt/odoo20/venv/bin/pip install --no-cache-dir -q --upgrade pip wheel
  /opt/odoo20/venv/bin/pip install --no-cache-dir -q -r /opt/odoo20/src/requirements.txt
  "
  echo ODOO20_VENV_READY
else
  echo ODOO20_VENV_REUSED
fi

# 7. Systemd service
cat > /etc/systemd/system/odoo20.service <<'EOF'
[Unit]
Description=Odoo 20.0 ERP Server
Requires=postgresql.service
After=network.target postgresql.service

[Service]
Type=simple
User=odoo20
Group=odoo20
WorkingDirectory=/opt/odoo20/src
ExecStart=/opt/odoo20/venv/bin/python /opt/odoo20/src/odoo-bin -c /etc/odoo20/odoo.conf
Restart=on-failure
RestartSec=5
LimitNOFILE=65536
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF
chmod 0644 /etc/systemd/system/odoo20.service
systemctl daemon-reload
systemctl enable odoo20.service >/dev/null 2>&1
systemctl restart odoo20.service

# 8. Health check
http_code="000"
for _ in $(seq 1 30); do
  http_code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "http://127.0.0.1:$port/web/database/selector" || echo "000")
  if [[ "$http_code" == "200" ]]; then
    break
  fi
  sleep 2
done
echo "ODOO20_HTTP_STATUS=$http_code"
echo "ODOO20_SERVICE_ACTIVE=$(systemctl is-active odoo20.service || true)"
echo "DISK_AVAILABLE_KIB_AFTER=$(avail)"

if [[ "$http_code" != "200" ]]; then
  journalctl -u odoo20.service -n 40 --no-pager || true
  exit 1
fi

# 9. Optional Nginx site + Let's Encrypt SSL when domain is provided
if [[ "$domain" != - ]]; then
  site=/etc/nginx/sites-available/odoo20.conf
  link=/etc/nginx/sites-enabled/odoo20.conf
  grep -rlE "include +/etc/nginx/sites-enabled/" /etc/nginx/nginx.conf >/dev/null || { echo ODOO20_NGINX_LAYOUT_UNKNOWN; exit 1; }
  domain_re=${domain//./\\.}
  conflict=$(nginx -T 2>/dev/null | awk '/^# configuration file /{f=$4} /server_name/{print f, $0}' | grep -v 'odoo20' | grep -E "(^|[[:space:]])${domain_re}([[:space:];]|$)" | head -n 3 || true)
  if [[ -n "$conflict" ]]; then
    echo "ODOO20_DOMAIN_IN_USE: $conflict"
    exit 1
  fi
  me=$(ip -4 route get 1.1.1.1 | grep -oP 'src \K\S+')
  got=$(getent ahostsv4 "$domain" | awk 'NR==1{print $1}' || true)
  if [[ "$got" != "$me" ]]; then
    echo "ODOO20_DNS_NOT_READY expected=$me got=${got:-none}"
    exit 1
  fi
  if [[ ! -f "$site" ]]; then
    cat > "$site" <<EOF
map \$http_upgrade \$odoo20_connection_upgrade {
    default upgrade;
    ''      close;
}
server {
    listen 80;
    server_name $domain;
    proxy_read_timeout 720s;
    proxy_connect_timeout 720s;
    proxy_send_timeout 720s;
    client_max_body_size 100m;

    location /websocket {
        proxy_pass http://127.0.0.1:8072;
        proxy_http_version 1.1;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection \$odoo20_connection_upgrade;
        proxy_set_header Host \$http_host;
        proxy_set_header X-Forwarded-Host \$http_host;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_set_header X-Real-IP \$remote_addr;
    }

    location / {
        proxy_pass http://127.0.0.1:$port;
        proxy_http_version 1.1;
        proxy_set_header Host \$http_host;
        proxy_set_header X-Forwarded-Host \$http_host;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_set_header X-Real-IP \$remote_addr;
    }
}
EOF
    chmod 0644 "$site"
    ln -sfn "$site" "$link"
    if ! nginx -t >/dev/null 2>&1; then
      rm -f "$link" "$site"
      echo ODOO20_NGINX_INVALID_REVERTED
      exit 1
    fi
    systemctl reload nginx
  fi
  if [[ ! -f "/etc/letsencrypt/live/$domain/fullchain.pem" ]] || ! grep -q ssl_certificate "$site"; then
    certbot --nginx -n -d "$domain" --redirect >/dev/null 2>&1 || { echo ODOO20_CERTIFICATE_FAILED; exit 1; }
    nginx -t >/dev/null 2>&1 && systemctl reload nginx
  fi
  https_code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 --resolve "$domain:443:127.0.0.1" "https://$domain/web/database/selector" || echo "000")
  echo "ODOO20_HTTPS_STATUS=$https_code"
  [[ "$https_code" == "200" ]] || { echo ODOO20_HTTPS_FAILED; exit 1; }
  echo "ODOO20_HTTPS_VERIFIED=$domain"
fi

echo ODOO20_DEPLOY_OK
