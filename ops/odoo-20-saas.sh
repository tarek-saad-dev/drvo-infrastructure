#!/usr/bin/env bash
# Odoo 20 multi-tenant (Odoo-Online style) adapter: one database per customer at <slug>.erp.drvotech.com.
# Runs as root through the existing drvo-automation SSH gateway (same route as odoo-20-deploy.sh).
#
# stdin line 1: "<action> [args...]"   line 2: "<pubkey_b64>" (one-time RSA public key for encrypted output)
#   prepare                                  one-time conversion of the single-database install (idempotent)
#   tenant-create <slug> <apps> <lang> <country> <admin_email>
#   tenant-list
#
# Touches only: odoo20 service/config/filestore/databases, /etc/nginx/sites-*/odoo20-tenants.conf,
# /var/www/odoo20-acme, /etc/nginx/odoo20-tenants.d, /etc/nginx/snippets/odoo20-proxy.conf, Let's Encrypt certificates for *.erp.drvotech.com hosts, /var/backups/odoo20,
# and (prepare, only if missing) the Ubuntu wkhtmltopdf package. Secrets leave the server only encrypted.
set -Eeuo pipefail
set +x
umask 077
cd /
(( EUID == 0 && $# == 0 )) || exit 1
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

BASE=erp.drvotech.com
CONF=/etc/odoo20/odoo.conf
PY=/opt/odoo20/venv/bin/python
BIN=/opt/odoo20/src/odoo-bin
ACME=/var/www/odoo20-acme
BK=/var/backups/odoo20
SITE=/etc/nginx/sites-available/odoo20-tenants.conf
LINK=/etc/nginx/sites-enabled/odoo20-tenants.conf
TDIR=/etc/nginx/odoo20-tenants.d
PROXY=/etc/nginx/snippets/odoo20-proxy.conf
MAIN_DB=erp
OLD_DB=drvo_erp
MAX_TENANTS=15          # shared VPS: hard cap until Odoo moves to dedicated capacity
MIN_DISK_GB=8
MIN_MEM_MB=1500
RESERVED=" erp www admin api app apps mail smtp imap portal test demo odoo static cdn status help support billing "

IFS=' ' read -r action a1 a2 a3 a4 a5 extra || true
IFS=' ' read -r pubkey_b64 || true
[[ -z "${extra:-}" ]] || { echo SAAS_TOO_MANY_ARGS; exit 1; }
[[ "$pubkey_b64" =~ ^[A-Za-z0-9+/=]{200,2000}$ ]] || { echo SAAS_INVALID_PUBKEY; exit 1; }
[[ -f "$CONF" && -x "$PY" && -f "$BIN" ]] || { echo SAAS_ODOO20_NOT_INSTALLED; exit 1; }

tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
printf '%s' "$pubkey_b64" | base64 -d > "$tmp/pub.pem"
openssl rsa -pubin -in "$tmp/pub.pem" -noout >/dev/null 2>&1 || { echo SAAS_BAD_PUBKEY; exit 1; }
secret="$tmp/secret.txt"
: > "$secret"

emit_secret() {  # encrypt everything written to $secret for the caller
  local K enc_data enc_key
  K=$(openssl rand -hex 32)
  export K
  enc_data=$(openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -pass env:K -in "$secret" | base64 -w0)
  enc_key=$(printf '%s' "$K" | openssl pkeyutl -encrypt -pubin -inkey "$tmp/pub.pem" -pkeyopt rsa_padding_mode:oaep -pkeyopt rsa_oaep_md:sha256 | base64 -w0)
  unset K
  echo "ENC_KEY=$enc_key"
  echo "ENC_DATA=$enc_data"
}
odoo_as() { runuser -u odoo20 -- env HOME=/var/lib/odoo20 "$@"; }
psql_ro() { su - postgres -c "PGOPTIONS='-c default_transaction_read_only=on -c statement_timeout=15000' psql -X -q -tA -F '|' -d postgres -c \"$1\""; }
db_exists() { [[ "$(psql_ro "SELECT 1 FROM pg_database WHERE datname = '$1'")" == 1 ]]; }
http_port() { local p; p=$(grep -E '^[[:space:]]*http_port[[:space:]]*=' "$CONF" | tail -n1 | cut -d= -f2 | tr -d '[:space:]'); echo "${p:-8069}"; }
code_local() { curl -s -o /dev/null -m 20 -w '%{http_code}' -H "Host: $1" "http://127.0.0.1:$(http_port)$2" || true; }
code_tls() { curl -s -o /dev/null -m 20 -w '%{http_code}' --resolve "$1:443:127.0.0.1" "https://$1$2" || true; }
wait_up() { local _; for _ in $(seq 1 45); do [[ "$(code_local "$BASE" /web/login)" == 200 ]] && return 0; sleep 2; done; return 1; }
set_conf() {  # set_conf key value — replace or append under [options]
  if grep -qE "^[[:space:]]*$1[[:space:]]*=" "$CONF"; then
    sed -i -E "s|^[[:space:]]*$1[[:space:]]*=.*|$1 = $2|" "$CONF"
  else
    printf '%s = %s\n' "$1" "$2" >> "$CONF"
  fi
}
tenants() { psql_ro "SELECT d.datname FROM pg_database d JOIN pg_roles r ON r.oid = d.datdba WHERE r.rolname = 'odoo20' AND NOT d.datistemplate AND d.datname <> '$MAIN_DB' AND d.datname <> '$OLD_DB' AND d.datname NOT IN ('demo', 'demo_restore_check') ORDER BY 1"; }

# ----------------------------------------------------------------------------- prepare
prepare() {
  systemctl is-active --quiet odoo20.service || { echo SAAS_SERVICE_NOT_ACTIVE; exit 1; }
  [[ -d /etc/nginx/sites-available && -d /etc/nginx/sites-enabled ]] || { echo SAAS_NGINX_LAYOUT_UNKNOWN; exit 1; }
  grep -q 'odoo20_connection_upgrade' /etc/nginx/sites-available/odoo20.conf 2>/dev/null || { echo SAAS_MAIN_SITE_MISSING; exit 1; }
  local avail ts renamed=0
  avail=$(df -BG --output=avail /var/lib | tail -n1 | tr -dc 0-9)
  (( avail >= 5 )) || { echo "SAAS_LOW_DISK avail=${avail}G"; exit 1; }
  ts=$(date -u +%Y%m%dT%H%M%SZ)
  install -d -m 0700 "$BK"
  cp -p "$CONF" "$BK/odoo.conf.pre-saas-$ts"
  local src_db=$MAIN_DB
  db_exists "$OLD_DB" && src_db=$OLD_DB
  if db_exists "$src_db"; then
    su - postgres -c "pg_dump -Fc -d '$src_db'" > "$BK/pre-saas-$ts-$src_db.dump"
    [[ -d "/var/lib/odoo20/filestore/$src_db" ]] && tar -C /var/lib/odoo20/filestore -czf "$BK/pre-saas-$ts-$src_db-filestore.tgz" "$src_db"
    printf 'purpose: rollback point before odoo-20 SaaS conversion\ncreated: %s\nexpires: %s (delete after verified operation)\n' \
      "$ts" "$(date -u -d '+14 days' +%F)" > "$BK/pre-saas-$ts.README"
    echo "SAAS_BACKUP_OK db=$(du -k "$BK/pre-saas-$ts-$src_db.dump" | cut -f1)KB"
  fi

  if ! command -v wkhtmltopdf >/dev/null; then
    if DEBIAN_FRONTEND=noninteractive timeout 600 apt-get install -y -q --no-install-recommends wkhtmltopdf >/dev/null 2>&1; then
      echo "SAAS_WKHTMLTOPDF_INSTALLED $(wkhtmltopdf --version 2>/dev/null | head -n1)"
    else
      echo SAAS_WKHTMLTOPDF_INSTALL_FAILED
    fi
  else
    echo SAAS_WKHTMLTOPDF_PRESENT
  fi

  rollback() {
    trap - ERR
    set +e
    echo "SAAS_PREPARE_ROLLBACK at_line=${1:-?} cmd=${2:0:80}"
    cp -p "$BK/odoo.conf.pre-saas-$ts" "$CONF"
    if (( renamed )); then
      systemctl stop odoo20.service
      odoo_as "$PY" "$BIN" db -c "$CONF" rename "$MAIN_DB" "$OLD_DB" >/dev/null 2>&1 || echo SAAS_ROLLBACK_RENAME_FAILED
    fi
    rm -f "$LINK" "$SITE" "$PROXY"
    nginx -t >/dev/null 2>&1 && systemctl reload nginx
    systemctl restart odoo20.service
    wait_up && echo SAAS_ROLLBACK_HEALTHY || echo SAAS_ROLLBACK_UNHEALTHY
    exit 1
  }

  trap 'rollback "$LINENO" "$BASH_COMMAND"' ERR   # any failure from here on restores config, database name and nginx
  if db_exists "$OLD_DB" && ! db_exists "$MAIN_DB"; then
    systemctl stop odoo20.service
    if odoo_as "$PY" "$BIN" db -c "$CONF" rename "$OLD_DB" "$MAIN_DB" >/dev/null 2>&1; then
      renamed=1; echo "SAAS_MAIN_DB_RENAMED $OLD_DB->$MAIN_DB"
    else
      echo SAAS_RENAME_FAILED; rollback rename "db rename"
    fi
  fi
  set_conf list_db False
  set_conf dbfilter '^%d$'
  chown root:odoo20 "$CONF"; chmod 0640 "$CONF"

  install -d -m 0755 "$ACME"
  if [[ ! -f "$SITE" ]]; then
    local port; port=$(http_port)
    install -d -m 0755 "$TDIR" /etc/nginx/snippets
    cat > "$PROXY" <<NGXEOF
# odoo20 proxy settings shared by tenant server blocks (managed by ops/odoo-20-saas.sh)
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
NGXEOF
    chmod 0644 "$PROXY"
    cat > "$SITE" <<NGXEOF
# odoo20 tenants: <slug>.$BASE, one database per tenant (dbfilter ^%d\$). Managed by ops/odoo-20-saas.sh
# Port 80: ACME HTTP-01 challenges and redirect. Port 443: one static server block per tenant in $TDIR.
server {
    listen 80;
    server_name "~^(?<odoo20_tenant>[a-z][a-z0-9]{2,30})\.erp\.drvotech\.com\$";
    location ^~ /.well-known/acme-challenge/ { root $ACME; default_type text/plain; }
    location / { return 301 https://\$host\$request_uri; }
}
include $TDIR/*.conf;
NGXEOF
    chmod 0644 "$SITE"
    ln -sfn "$SITE" "$LINK"
    if ! nginx -t >"$tmp/nginx-t.log" 2>&1; then
      grep -E 'emerg|error' "$tmp/nginx-t.log" | tail -n 3 | sed 's/^/SAAS_NGINX_TEST: /'
      rollback nginx-test "nginx -t"
    fi
    systemctl reload nginx
    echo SAAS_NGINX_TENANTS_SITE_CREATED
  fi

  systemctl restart odoo20.service
  wait_up || rollback health "wait_up"
  local pub mgr
  pub=$(curl -s -o /dev/null -m 20 -w '%{http_code}' "https://$BASE/web/login" || true)
  mgr=$(curl -s -m 20 -H "Host: $BASE" "http://127.0.0.1:$(http_port)/web/database/manager" | grep -c 'disabled by the administrator' || true)
  [[ "$pub" == 200 && "$mgr" -ge 1 ]] || { echo "SAAS_ACCEPTANCE_FAILED public=$pub manager_disabled=$mgr"; rollback acceptance "checks"; }
  trap - ERR
  echo "SAAS_PREPARE_OK public=$pub database_manager=disabled dbfilter=^%d\$ main_db=$MAIN_DB"
  echo "backup=$BK/pre-saas-$ts-$src_db.dump" >> "$secret"
}

# ----------------------------------------------------------------------------- tenant-create
tenant_create() {
  local slug=$a1 apps=$a2 lang=$a3 country=$a4 email=$a5 host
  [[ "$slug" =~ ^[a-z][a-z0-9]{2,30}$ ]] || { echo SAAS_BAD_SLUG; exit 1; }
  [[ "$RESERVED" != *" $slug "* ]] || { echo SAAS_RESERVED_SLUG; exit 1; }
  [[ "$apps" =~ ^[a-z0-9_]+(,[a-z0-9_]+){0,40}$ ]] || { echo SAAS_BAD_APPS; exit 1; }
  [[ "$lang" =~ ^[a-z]{2,3}(_[A-Za-z0-9]{2,4})?$ ]] || { echo SAAS_BAD_LANG; exit 1; }
  [[ "$country" =~ ^[A-Z]{2}$ ]] || { echo SAAS_BAD_COUNTRY; exit 1; }
  [[ "$email" =~ ^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}$ ]] || { echo SAAS_BAD_EMAIL; exit 1; }
  grep -qE '^[[:space:]]*dbfilter[[:space:]]*=[[:space:]]*\^%d\$' "$CONF" || { echo SAAS_NOT_PREPARED; exit 1; }
  [[ -f "$LINK" ]] || { echo SAAS_NOT_PREPARED; exit 1; }
  local m
  for m in ${apps//,/ }; do
    [[ "$m" != test_* ]] || { echo "SAAS_APP_NOT_ALLOWED $m"; exit 1; }
    [[ -f "/opt/odoo20/src/addons/$m/__manifest__.py" || -f "/opt/odoo20/src/odoo/addons/$m/__manifest__.py" ]] || { echo "SAAS_UNKNOWN_APP $m"; exit 1; }
  done
  db_exists "$slug" && { echo SAAS_TENANT_EXISTS; exit 1; }
  local count avail mem me got
  count=$(tenants | grep -c . || true)
  (( count < MAX_TENANTS )) || { echo "SAAS_CAPACITY_LIMIT tenants=$count max=$MAX_TENANTS"; exit 1; }
  avail=$(df -BG --output=avail /var/lib | tail -n1 | tr -dc 0-9)
  (( avail >= MIN_DISK_GB )) || { echo "SAAS_LOW_DISK avail=${avail}G min=${MIN_DISK_GB}G"; exit 1; }
  mem=$(awk '/^MemAvailable/{print int($2/1024)}' /proc/meminfo)
  (( mem >= MIN_MEM_MB )) || { echo "SAAS_LOW_MEMORY avail=${mem}MB"; exit 1; }
  host="$slug.$BASE"
  me=$(ip -4 route get 1.1.1.1 | grep -oP 'src \K\S+')
  got=$(getent ahostsv4 "$host" | awk 'NR==1{print $1}' || true)
  [[ "$got" == "$me" ]] || { echo "SAAS_DNS_NOT_READY host=$host expected=$me got=${got:-none}"; exit 1; }

  local created=0
  fail() { echo "SAAS_TENANT_FAILED step=$1"; if (( created )); then odoo_as "$PY" "$BIN" db -c "$CONF" drop "$slug" >/dev/null 2>&1 && echo SAAS_TENANT_CLEANED; fi; exit 1; }
  local start; start=$(date +%s)
  local tmp_pw; tmp_pw=$(openssl rand -hex 12)
  timeout 900 runuser -u odoo20 -- env HOME=/var/lib/odoo20 "$PY" "$BIN" db -c "$CONF" init "$slug" --language "$lang" --country "$country" \
    --username "$email" --password "$tmp_pw" >/dev/null 2>"$tmp/init.err" || fail init
  created=1
  # shellcheck disable=SC2086
  timeout 1800 runuser -u odoo20 -- env HOME=/var/lib/odoo20 "$PY" "$BIN" module install -c "$CONF" -d "$slug" ${apps//,/ } >/dev/null 2>"$tmp/mod.err" || fail modules
  local pw; pw=$(openssl rand -base64 24 | tr -dc 'A-Za-z0-9' | head -c 20)
  # The password goes in a root-only file that the root shell feeds on stdin: never on a command line or in an environment.
  cat > "$tmp/setpw.py" <<PYEOF
u = env['res.users'].search([('login', '=', '$email')], limit=1)
u.write({'password': '$pw'})
env.cr.commit()
print('T_PW_SET' if u else 'T_PW_MISSING')
PYEOF
  out=$(runuser -u odoo20 -- env HOME=/var/lib/odoo20 "$PY" "$BIN" shell -c "$CONF" -d "$slug" --no-http < "$tmp/setpw.py" 2>/dev/null | grep -o 'T_PW_[A-Z]*' || true)
  rm -f "$tmp/setpw.py"
  [[ "$out" == T_PW_SET ]] || fail password
  [[ "$(code_local "$host" /web/login)" == 200 ]] || fail http
  if [[ ! -f "/etc/letsencrypt/live/$host/fullchain.pem" ]]; then
    timeout 180 certbot certonly --webroot -w "$ACME" -d "$host" --non-interactive --agree-tos --keep-until-expiring -q >/dev/null 2>&1 || fail certificate
  fi
  cat > "$TDIR/$slug.conf" <<NGXEOF
server {
    listen 443 ssl;
    server_name $host;
    ssl_certificate /etc/letsencrypt/live/$host/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/$host/privkey.pem;
    include $PROXY;
}
NGXEOF
  chmod 0644 "$TDIR/$slug.conf"
  if ! nginx -t >/dev/null 2>&1; then rm -f "$TDIR/$slug.conf"; fail nginx; fi
  systemctl reload nginx
  sleep 1
  [[ "$(code_tls "$host" /web/login)" == 200 ]] || { rm -f "$TDIR/$slug.conf"; nginx -t >/dev/null 2>&1 && systemctl reload nginx; fail https; }
  local nmods size
  nmods=$(su - postgres -c "PGOPTIONS='-c default_transaction_read_only=on' psql -X -tA -d '$slug' -c \"SELECT count(*) FROM ir_module_module WHERE state = 'installed'\"")
  size=$(psql_ro "SELECT pg_database_size('$slug')/1048576")
  echo "SAAS_TENANT_OK modules=$nmods db_mb=$size seconds=$(( $(date +%s) - start )) tenants=$((count + 1))/$MAX_TENANTS"
  printf 'url=https://%s\nlogin=%s\npassword=%s\n' "$host" "$email" "$pw" >> "$secret"
}

# ----------------------------------------------------------------------------- tenant-list
tenant_list() {
  local t n=0
  for t in $(tenants); do
    [[ "$t" =~ ^[a-z][a-z0-9]{2,30}$ ]] || continue
    n=$((n + 1))
    local mods size exp=""
    mods=$(su - postgres -c "PGOPTIONS='-c default_transaction_read_only=on' psql -X -tA -d '$t' -c \"SELECT count(*) FROM ir_module_module WHERE state = 'installed'\"" 2>/dev/null || echo '?')
    size=$(psql_ro "SELECT pg_database_size('$t')/1048576")
    [[ -f "/etc/letsencrypt/live/$t.$BASE/cert.pem" ]] && exp=$(openssl x509 -in "/etc/letsencrypt/live/$t.$BASE/cert.pem" -noout -enddate | cut -d= -f2)
    echo "tenant=$t|modules=$mods|db_mb=$size|cert_expires=$exp" >> "$secret"
  done
  echo "SAAS_TENANTS=$n max=$MAX_TENANTS"
}

case "$action" in
  prepare) [[ -z "${a1:-}" ]] || { echo SAAS_BAD_ARGS; exit 1; }; prepare ;;
  tenant-create) tenant_create ;;
  tenant-list) [[ -z "${a1:-}" ]] || { echo SAAS_BAD_ARGS; exit 1; }; tenant_list ;;
  *) echo SAAS_UNKNOWN_ACTION; exit 1 ;;
esac
emit_secret
echo SAAS_OK
