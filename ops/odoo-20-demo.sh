#!/usr/bin/env bash
# DRVO finance sales preview: one isolated demonstration database "demo" on the existing odoo20 service,
# served at demo.drvotech.com (dbfilter ^%d$ picks the database from the first host label).
# Runs as root through the existing drvo-automation SSH gateway (same route as odoo-20-deploy.sh / odoo-20-saas.sh).
#
# stdin line 1: "<action> [arg]"   line 2: "<pubkey_b64>" (one-time RSA public key; secrets leave the server encrypted)
#   facts                 read-only: resources, DNS, tools, config, demo state. Changes nothing.
#   setup                 add custom_addons to addons_path (rollback on failure), install rtlcss if missing,
#                         create database demo with drvo_finance_demo, set demo passwords, save a baseline,
#                         and configure nginx + TLS when DNS is ready. Idempotent.
#   domain                nginx + TLS for demo.drvotech.com only (run once DNS points here).
#   passwords             new random passwords for the demo users (encrypted output).
#   upgrade               install new / upgrade the DRVO add-ons in database demo after a code deploy; refreshes the baseline
#                         only while the demo is still in its seeded state.
#   status                read-only health of erp, /intel/ and the demo.
#   verify-restore        restore the baseline into a scratch database, check the scenario, drop the scratch copy.
#   reset CONFIRM-DEMO    drop and restore database demo from the baseline. Only ever touches "demo".
#
# Touches only: /etc/odoo20/odoo.conf (addons_path line, backed up first), the odoo20 service (restart), database
# "demo" and its filestore, scratch database "demo_restore_check" (verify-restore only), /var/backups/odoo20/demo,
# /etc/nginx/sites-*/odoo20-demo.conf, the Let's Encrypt certificate for demo.drvotech.com, and (setup, only if
# missing) the Ubuntu nodejs/npm packages plus the global npm package rtlcss.
set -Eeuo pipefail
set +x
umask 077
cd /
(( EUID == 0 && $# == 0 )) || exit 1
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

DB=demo
HOST=demo.drvotech.com
MAIN_HOST=erp.drvotech.com
CONF=/etc/odoo20/odoo.conf
SRC=/opt/odoo20/src
PY=/opt/odoo20/venv/bin/python
BIN=$SRC/odoo-bin
CUSTOM=$SRC/custom_addons
FILESTORE=/var/lib/odoo20/filestore
BK=/var/backups/odoo20/demo
ACME=/var/www/odoo20-acme
PROXY=/etc/nginx/snippets/odoo20-proxy.conf
SITE=/etc/nginx/sites-available/odoo20-demo.conf
LINK=/etc/nginx/sites-enabled/odoo20-demo.conf
CHECK_DB=demo_restore_check
ADMIN_LOGIN=admin@demo.drvotech.com
DEMO_LOGINS="ahmed.mahmoud@demo.drvotech.com mohamed.khaled@demo.drvotech.com tarek.saad@demo.drvotech.com"
MIN_DISK_GB=6
MIN_MEM_MB=1500

IFS=' ' read -r action arg extra || true
IFS=' ' read -r pubkey_b64 || true
[[ -z "${extra:-}" ]] || { echo DEMO_TOO_MANY_ARGS; exit 1; }
[[ "$pubkey_b64" =~ ^[A-Za-z0-9+/=]{200,2000}$ ]] || { echo DEMO_INVALID_PUBKEY; exit 1; }
[[ -f "$CONF" && -x "$PY" && -f "$BIN" ]] || { echo DEMO_ODOO20_NOT_INSTALLED; exit 1; }

exec 9>/run/lock/odoo-20-deploy.lock       # same lock as the deploy adapter: never run alongside a deploy
flock -w 60 9 || { echo DEMO_LOCK_BUSY; exit 1; }

tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
printf '%s' "$pubkey_b64" | base64 -d > "$tmp/pub.pem"
openssl rsa -pubin -in "$tmp/pub.pem" -noout >/dev/null 2>&1 || { echo DEMO_BAD_PUBKEY; exit 1; }
secret="$tmp/secret.txt"
: > "$secret"

emit_secret() {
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
psql_ro() { su - postgres -c "PGOPTIONS='-c default_transaction_read_only=on -c statement_timeout=15000' psql -X -q -tA -F '|' -d ${2:-postgres} -c \"$1\""; }
db_exists() { [[ "$(psql_ro "SELECT 1 FROM pg_database WHERE datname = '$1'")" == 1 ]]; }
http_port() { local p; p=$(grep -E '^[[:space:]]*http_port[[:space:]]*=' "$CONF" | tail -n1 | cut -d= -f2 | tr -d '[:space:]'); echo "${p:-8069}"; }
code_local() { curl -s -o /dev/null -m 20 -w '%{http_code}' -H "Host: $1" "http://127.0.0.1:$(http_port)$2" || true; }
code_tls() { curl -s -o /dev/null -m 20 -w '%{http_code}' --resolve "$1:443:127.0.0.1" "https://$1$2" || true; }
wait_main() { local _; for _ in $(seq 1 45); do [[ "$(code_local "$MAIN_HOST" /web/login)" == 200 ]] && return 0; sleep 2; done; return 1; }
conf_get() { grep -E "^[[:space:]]*$1[[:space:]]*=" "$CONF" | tail -n1 | cut -d= -f2- | sed -E 's/^[[:space:]]+|[[:space:]]+$//g'; }
disk_gb() { df -BG --output=avail /var/lib | tail -n1 | tr -dc 0-9; }
mem_mb() { awk '/^MemAvailable/{print int($2/1024)}' /proc/meminfo; }
my_ip() { ip -4 route get 1.1.1.1 | grep -oP 'src \K\S+'; }
dns_ip() { getent ahostsv4 "$1" | awk 'NR==1{print $1}' || true; }
newpw() { openssl rand -base64 30 | tr -dc 'A-Za-z0-9' | head -c 20; }

# ----------------------------------------------------------------------------- read-only
facts() {
  echo "DEMO_FACT disk_avail_gb=$(disk_gb) disk_used_pct=$(df --output=pcent / | tail -n1 | tr -dc 0-9) inodes_used_pct=$(df --output=ipcent / | tail -n1 | tr -dc 0-9)"
  echo "DEMO_FACT mem_avail_mb=$(mem_mb) swap_used_mb=$(free -m | awk '/^Swap/{print $3}') load=$(cut -d' ' -f1-3 /proc/loadavg) cpus=$(nproc)"
  echo "DEMO_FACT iowait_pct=$(awk '/^cpu /{t=$2+$3+$4+$5+$6+$7+$8; printf "%.1f", ($6*100)/t}' /proc/stat)"
  echo "DEMO_FACT pg_data_mb=$(du -sm /var/lib/postgresql 2>/dev/null | cut -f1) filestore_mb=$(du -sm "$FILESTORE" 2>/dev/null | cut -f1) odoo_log_mb=$(du -sm /var/log/odoo20 2>/dev/null | cut -f1) backups_odoo20_mb=$(du -sm /var/backups/odoo20 2>/dev/null | cut -f1)"
  echo "DEMO_FACT journal_mb=$(journalctl --disk-usage 2>/dev/null | grep -oE '[0-9.]+[MG]' | head -n1) apt_cache_mb=$(du -sm /var/cache/apt 2>/dev/null | cut -f1) docker=$(command -v docker >/dev/null && echo present || echo absent)"
  echo "DEMO_FACT runtime_sha=$(runuser -u odoo20 -- git -C "$SRC" rev-parse HEAD 2>/dev/null || echo unknown) custom_addons_in_tree=$([[ -f $CUSTOM/drvo_finance_demo/__manifest__.py ]] && echo yes || echo no)"
  echo "DEMO_FACT addons_path_has_custom=$([[ ",$(conf_get addons_path)," == *",$CUSTOM,"* ]] && echo yes || echo no) dbfilter=$(conf_get dbfilter) list_db=$(conf_get list_db) workers=$(conf_get workers)"
  echo "DEMO_FACT node=$(command -v node >/dev/null && node --version || echo absent) npm=$(command -v npm >/dev/null && npm --version 2>/dev/null || echo absent) rtlcss=$(command -v rtlcss >/dev/null && rtlcss --version 2>/dev/null | head -n1 || echo absent)"
  echo "DEMO_FACT nginx=$(nginx -v 2>&1 | cut -d/ -f2) certbot=$(certbot --version 2>/dev/null | cut -d' ' -f2) proxy_snippet=$([[ -f $PROXY ]] && echo yes || echo no) acme_dir=$([[ -d $ACME ]] && echo yes || echo no)"
  echo "DEMO_FACT dns_host=${HOST} resolves_to=$(dns_ip "$HOST") server_ip=$(my_ip) cert=$([[ -f /etc/letsencrypt/live/$HOST/fullchain.pem ]] && echo yes || echo no) site=$([[ -f $SITE ]] && echo yes || echo no)"
  local conflict
  conflict=$(nginx -T 2>/dev/null | awk '/^# configuration file /{f=$4} /server_name/{print f, $0}' | grep -v 'odoo20-demo' | grep -cE "(^|[[:space:]])demo\.drvotech\.com([[:space:];]|$)" || true)
  echo "DEMO_FACT nginx_server_name_conflicts=$conflict"
  echo "DEMO_FACT demo_db=$(db_exists "$DB" && echo present || echo absent) baseline=$([[ -f $BK/baseline.dump ]] && echo present || echo absent)"
  if db_exists "$DB"; then
    echo "DEMO_FACT demo_modules=$(psql_ro "SELECT string_agg(name||':'||state, ',') FROM ir_module_module WHERE name LIKE 'drvo%'" "$DB") demo_db_mb=$(psql_ro "SELECT pg_database_size('$DB')/1048576")"
  fi
  echo "DEMO_FACT databases=$(psql_ro "SELECT count(*) FROM pg_database WHERE NOT datistemplate")"
}

status() {
  echo "DEMO_STATUS erp_login=$(code_local "$MAIN_HOST" /web/login) erp_https=$(code_tls "$MAIN_HOST" /web/login) intel=$(code_tls "$MAIN_HOST" /intel/)"
  echo "DEMO_STATUS service=$(systemctl is-active odoo20.service || true) demo_db=$(db_exists "$DB" && echo present || echo absent)"
  if db_exists "$DB"; then
    echo "DEMO_STATUS demo_login_local=$(code_local "$HOST" /web/login) demo_https=$(code_tls "$HOST" /web/login)"
    echo "DEMO_STATUS demo_modules=$(psql_ro "SELECT string_agg(name||':'||state, ',') FROM ir_module_module WHERE name LIKE 'drvo%'" "$DB")"
    echo "DEMO_STATUS confirmed_adjustments=$(psql_ro "SELECT count(*) FROM drvo_management_adjustment WHERE state = 'confirmed'" "$DB" 2>/dev/null || echo n/a)"
  fi
  echo "DEMO_STATUS erp_has_drvo_modules=$(psql_ro "SELECT count(*) FROM ir_module_module WHERE name LIKE 'drvo%' AND state = 'installed'" erp 2>/dev/null || echo n/a)"
}

# ----------------------------------------------------------------------------- setup steps
ensure_addons_path() {
  local cur ts
  cur=$(conf_get addons_path)
  if [[ ",$cur," == *",$CUSTOM,"* ]]; then echo DEMO_ADDONS_PATH_OK; return 0; fi
  [[ -f "$CUSTOM/drvo_finance_demo/__manifest__.py" ]] || { echo DEMO_CUSTOM_ADDONS_NOT_DEPLOYED; exit 1; }
  ts=$(date -u +%Y%m%dT%H%M%SZ)
  install -d -m 0700 "$BK"
  cp -p "$CONF" "$BK/odoo.conf.pre-demo-$ts"
  sed -i -E "s|^([[:space:]]*addons_path[[:space:]]*=[[:space:]]*).*|\\1$cur,$CUSTOM|" "$CONF"
  chown root:odoo20 "$CONF"; chmod 0640 "$CONF"
  systemctl restart odoo20.service
  if ! wait_main; then
    cp -p "$BK/odoo.conf.pre-demo-$ts" "$CONF"
    systemctl restart odoo20.service
    wait_main && echo DEMO_ADDONS_PATH_ROLLED_BACK_HEALTHY || echo DEMO_ADDONS_PATH_ROLLBACK_UNHEALTHY
    exit 1
  fi
  echo "DEMO_ADDONS_PATH_ADDED backup=$BK/odoo.conf.pre-demo-$ts"
}

ensure_rtlcss() {
  if command -v rtlcss >/dev/null; then echo DEMO_RTLCSS_PRESENT; return 0; fi
  if ! command -v npm >/dev/null; then
    DEBIAN_FRONTEND=noninteractive timeout 600 apt-get install -y -q --no-install-recommends nodejs npm >/dev/null 2>&1 \
      || { echo DEMO_NODE_INSTALL_FAILED; return 0; }
  fi
  timeout 300 npm install -g --no-fund --no-audit rtlcss@4 >/dev/null 2>&1 || { echo DEMO_RTLCSS_INSTALL_FAILED; return 0; }
  command -v rtlcss >/dev/null && echo "DEMO_RTLCSS_INSTALLED $(rtlcss --version 2>/dev/null | head -n1)" || echo DEMO_RTLCSS_NOT_ON_PATH
}

set_passwords() {  # passwords go through a root-only file fed on stdin: never on a command line or in the environment
  local login pw py=$tmp/setpw.py out
  : > "$py"
  for login in $ADMIN_LOGIN $DEMO_LOGINS; do
    pw=$(newpw)
    printf "u = env['res.users'].search([('login', '=', '%s')], limit=1)\nu.write({'password': '%s'}) if u else None\nprint('PW_SET' if u else 'PW_MISSING')\n" "$login" "$pw" >> "$py"
    printf 'login=%s\npassword=%s\n' "$login" "$pw" >> "$secret"
  done
  echo "env.cr.commit()" >> "$py"
  chown odoo20 "$py"
  out=$(odoo_as "$PY" "$BIN" shell -c "$CONF" -d "$DB" --no-http < "$py" 2>/dev/null | grep -c PW_SET || true)
  rm -f "$py"
  [[ "$out" == 4 ]] || { echo "DEMO_PASSWORDS_FAILED set=$out"; : > "$secret"; exit 1; }
  echo "DEMO_PASSWORDS_SET users=4"
}

save_baseline() {
  install -d -m 0700 "$BK"
  su - postgres -c "pg_dump -Fc -d '$DB'" > "$BK/baseline.dump.new"
  if [[ -d "$FILESTORE/$DB" ]]; then tar -C "$FILESTORE" -czf "$BK/baseline-filestore.tgz.new" "$DB"; else : > "$BK/baseline-filestore.tgz.new"; fi
  mv -f "$BK/baseline.dump.new" "$BK/baseline.dump"
  mv -f "$BK/baseline-filestore.tgz.new" "$BK/baseline-filestore.tgz"
  chmod 0600 "$BK/baseline.dump" "$BK/baseline-filestore.tgz"
  printf 'purpose: initial state of the DRVO finance sales preview demo database, used by reset\ncreated: %s\nkeep: while the demo exists\n' \
    "$(date -u +%FT%TZ)" > "$BK/README"
  echo "DEMO_BASELINE_SAVED db_kb=$(du -k "$BK/baseline.dump" | cut -f1)"
}

create_demo() {
  if db_exists "$DB"; then echo DEMO_DB_PRESENT; return 0; fi
  (( $(disk_gb) >= MIN_DISK_GB )) || { echo "DEMO_LOW_DISK avail=$(disk_gb)G"; exit 1; }
  (( $(mem_mb) >= MIN_MEM_MB )) || { echo "DEMO_LOW_MEMORY avail=$(mem_mb)MB"; exit 1; }
  local start created=0 pw
  start=$(date +%s)
  fail() { echo "DEMO_CREATE_FAILED step=$1"; tail -n 5 "$tmp/$1.err" 2>/dev/null | grep -iE 'error|exception' | head -n 3 | cut -c1-200 | sed 's/^/DEMO_ERR: /'
           if (( created )); then odoo_as "$PY" "$BIN" db -c "$CONF" drop "$DB" >/dev/null 2>&1 && echo DEMO_DB_CLEANED; fi; exit 1; }
  pw=$(newpw)
  timeout 900 runuser -u odoo20 -- env HOME=/var/lib/odoo20 "$PY" "$BIN" db -c "$CONF" init "$DB" --language ar_001 --country EG \
    --username "$ADMIN_LOGIN" --password "$pw" >/dev/null 2>"$tmp/init.err" || fail init
  created=1
  timeout 1800 runuser -u odoo20 -- env HOME=/var/lib/odoo20 "$PY" "$BIN" module install -c "$CONF" -d "$DB" drvo_finance_demo \
    >/dev/null 2>"$tmp/modules.err" || fail modules
  echo "DEMO_DB_CREATED seconds=$(( $(date +%s) - start )) db_mb=$(psql_ro "SELECT pg_database_size('$DB')/1048576")"
}

ensure_domain() {
  local me got
  me=$(my_ip); got=$(dns_ip "$HOST")
  if [[ "$got" != "$me" ]]; then
    echo "DEMO_DNS_NOT_READY record='A demo.drvotech.com -> $me' currently=${got:-none}"
    return 0
  fi
  [[ -f "$PROXY" && -d "$ACME" ]] || { echo DEMO_PROXY_SNIPPET_MISSING; exit 1; }
  local conflict
  conflict=$(nginx -T 2>/dev/null | awk '/^# configuration file /{f=$4} /server_name/{print f, $0}' | grep -v 'odoo20-demo' | grep -cE "(^|[[:space:]])demo\.drvotech\.com([[:space:];]|$)" || true)
  (( conflict == 0 )) || { echo "DEMO_DOMAIN_IN_USE count=$conflict"; exit 1; }
  write_site() {
    {
      printf '# DRVO finance sales preview (database %s). Managed by ops/odoo-20-demo.sh\n' "$DB"
      printf 'server {\n    listen 80;\n    server_name %s;\n' "$HOST"
      printf '    location ^~ /.well-known/acme-challenge/ { root %s; default_type text/plain; }\n' "$ACME"
      printf '    location / { return 301 https://$host$request_uri; }\n}\n'
      if [[ -f "/etc/letsencrypt/live/$HOST/fullchain.pem" ]]; then
        printf 'server {\n    listen 443 ssl;\n    server_name %s;\n' "$HOST"
        printf '    ssl_certificate /etc/letsencrypt/live/%s/fullchain.pem;\n    ssl_certificate_key /etc/letsencrypt/live/%s/privkey.pem;\n' "$HOST" "$HOST"
        printf '    add_header X-Robots-Tag "noindex, nofollow" always;\n    include %s;\n}\n' "$PROXY"
      fi
    } > "$SITE.new"
    chmod 0644 "$SITE.new"
    [[ -f "$SITE" ]] && cp -p "$SITE" "$tmp/site.prev"
    mv -f "$SITE.new" "$SITE"
    ln -sfn "$SITE" "$LINK"
    if ! nginx -t >/dev/null 2>&1; then
      if [[ -f "$tmp/site.prev" ]]; then cp -p "$tmp/site.prev" "$SITE"; else rm -f "$SITE" "$LINK"; fi
      echo DEMO_NGINX_INVALID_REVERTED; exit 1
    fi
    systemctl reload nginx
  }
  write_site
  if [[ ! -f "/etc/letsencrypt/live/$HOST/fullchain.pem" ]]; then
    timeout 180 certbot certonly --webroot -w "$ACME" -d "$HOST" --non-interactive --agree-tos --keep-until-expiring -q >/dev/null 2>&1 \
      || { echo DEMO_CERTIFICATE_FAILED; exit 1; }
    write_site
  fi
  sleep 1
  echo "DEMO_HTTPS login=$(code_tls "$HOST" /web/login) url=https://$HOST"
}

upgrade_addons() {
  # add-ons that newer revisions depend on are installed first, so the upgrade loads cleanly
  timeout 1800 runuser -u odoo20 -- env HOME=/var/lib/odoo20 "$PY" "$BIN" module install -c "$CONF" -d "$DB" drvo_branding \
    >/dev/null 2>"$tmp/install.err" || {
    tail -n 5 "$tmp/install.err" | grep -iE 'error|exception' | head -n 3 | cut -c1-200 | sed 's/^/DEMO_ERR: /'; echo DEMO_UPGRADE_FAILED; exit 1; }
  timeout 1800 runuser -u odoo20 -- env HOME=/var/lib/odoo20 "$PY" "$BIN" module upgrade -c "$CONF" -d "$DB" \
    drvo_branding drvo_project_finance drvo_finance_workspace drvo_finance_demo >/dev/null 2>"$tmp/upgrade.err" || {
    tail -n 5 "$tmp/upgrade.err" | grep -iE 'error|exception' | head -n 3 | cut -c1-200 | sed 's/^/DEMO_ERR: /'; echo DEMO_UPGRADE_FAILED; exit 1; }
  systemctl restart odoo20.service      # workers reload the upgraded registry
  wait_main || { echo DEMO_UPGRADE_MAIN_UNHEALTHY; exit 1; }
}

# ----------------------------------------------------------------------------- restore
restore_into() {  # restore_into <database>: only demo or the scratch check database
  local target=$1
  [[ "$target" == "$DB" || "$target" == "$CHECK_DB" ]] || { echo DEMO_RESTORE_TARGET_REFUSED; exit 1; }
  [[ -s "$BK/baseline.dump" ]] || { echo DEMO_NO_BASELINE; exit 1; }
  su - postgres -c "psql -X -q -v ON_ERROR_STOP=1 -d postgres -c \"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$target' AND pid <> pg_backend_pid();\"" >/dev/null
  su - postgres -c "dropdb --if-exists '$target'"
  su - postgres -c "createdb -O odoo20 '$target'"
  # root opens the root-only baseline and streams it, so /var/backups stays unreadable to postgres
  su - postgres -c "pg_restore --no-owner --role=odoo20 -d '$target'" < "$BK/baseline.dump" 2>"$tmp/restore.err" || {
    grep -iE 'error' "$tmp/restore.err" | head -n 3 | cut -c1-200 | sed 's/^/DEMO_RESTORE_ERR: /'; }
  rm -rf -- "${FILESTORE:?}/$target"
  if [[ -s "$BK/baseline-filestore.tgz" ]]; then
    install -d -m 0750 -o odoo20 -g odoo20 "$tmp/fs"
    tar -C "$tmp/fs" -xzf "$BK/baseline-filestore.tgz"
    mv "$tmp/fs/$DB" "$FILESTORE/$target"
    chown -R odoo20:odoo20 "$FILESTORE/$target"
  fi
}

scenario_check() {  # scenario_check <database>: the approved seeded figures, read-only
  local db=$1 rev exp adj
  rev=$(psql_ro "SELECT round(sum(l.amount)) FROM account_analytic_line l JOIN account_account a ON a.id = l.general_account_id JOIN project_project p ON p.account_id = l.account_id WHERE p.drvo_code = 'PRJ-001' AND a.account_type LIKE 'income%'" "$db")
  exp=$(psql_ro "SELECT round(-sum(l.amount)) FROM account_analytic_line l JOIN account_account a ON a.id = l.general_account_id JOIN project_project p ON p.account_id = l.account_id WHERE p.drvo_code = 'PRJ-001' AND a.account_type LIKE 'expense%'" "$db")
  adj=$(psql_ro "SELECT count(*) FROM drvo_management_adjustment WHERE state = 'confirmed'" "$db")
  echo "DEMO_SCENARIO db=$db prj001_revenue=$rev prj001_expenses=$exp confirmed_adjustments=$adj"
  [[ "$rev" == 15000000 && "$exp" == 8000000 && "$adj" == 0 ]]
}

case "$action" in
  facts) [[ -z "${arg:-}" ]] || { echo DEMO_BAD_ARGS; exit 1; }; facts ;;
  status) [[ -z "${arg:-}" ]] || { echo DEMO_BAD_ARGS; exit 1; }; status ;;
  setup)
    [[ -z "${arg:-}" ]] || { echo DEMO_BAD_ARGS; exit 1; }
    systemctl is-active --quiet odoo20.service || { echo DEMO_SERVICE_NOT_ACTIVE; exit 1; }
    [[ "$(conf_get dbfilter)" == '^%d$' ]] || { echo DEMO_DBFILTER_UNEXPECTED; exit 1; }
    ensure_rtlcss
    ensure_addons_path
    fresh=0; db_exists "$DB" || fresh=1
    create_demo
    if (( fresh )); then
      set_passwords
      save_baseline
    fi
    ensure_domain
    scenario_check "$DB" || echo DEMO_SCENARIO_CHANGED_SINCE_BASELINE
    status
    ;;
  domain) [[ -z "${arg:-}" ]] || { echo DEMO_BAD_ARGS; exit 1; }; db_exists "$DB" || { echo DEMO_DB_MISSING; exit 1; }; ensure_domain ;;
  upgrade)
    [[ -z "${arg:-}" ]] || { echo DEMO_BAD_ARGS; exit 1; }
    db_exists "$DB" || { echo DEMO_DB_MISSING; exit 1; }
    upgrade_addons
    echo "DEMO_UPGRADED modules=$(psql_ro "SELECT string_agg(name||':'||latest_version, ',') FROM ir_module_module WHERE name LIKE 'drvo%'" "$DB")"
    if scenario_check "$DB"; then save_baseline; else echo DEMO_BASELINE_KEPT_DEMO_IN_USE; fi
    status
    ;;
  passwords) [[ -z "${arg:-}" ]] || { echo DEMO_BAD_ARGS; exit 1; }; db_exists "$DB" || { echo DEMO_DB_MISSING; exit 1; }; set_passwords ;;
  verify-restore)
    [[ -z "${arg:-}" ]] || { echo DEMO_BAD_ARGS; exit 1; }
    (( $(disk_gb) >= MIN_DISK_GB )) || { echo "DEMO_LOW_DISK avail=$(disk_gb)G"; exit 1; }
    restore_into "$CHECK_DB"
    ok=0; scenario_check "$CHECK_DB" && ok=1
    su - postgres -c "dropdb --if-exists '$CHECK_DB'"; rm -rf -- "${FILESTORE:?}/$CHECK_DB"
    echo "DEMO_SCRATCH_REMOVED db=$CHECK_DB"
    (( ok )) || { echo DEMO_VERIFY_RESTORE_FAILED; exit 1; }
    echo DEMO_VERIFY_RESTORE_OK
    ;;
  reset)
    [[ "${arg:-}" == CONFIRM-DEMO ]] || { echo DEMO_RESET_NEEDS_CONFIRMATION; exit 1; }
    restore_into "$DB"
    upgrade_addons                          # bring the restored database to the deployed add-on versions (restarts odoo20)
    scenario_check "$DB" || { echo DEMO_RESET_SCENARIO_MISMATCH; exit 1; }
    save_baseline                           # the baseline now carries the current add-on versions
    echo "DEMO_RESET_OK login=$(code_local "$HOST" /web/login)"
    ;;
  *) echo DEMO_UNKNOWN_ACTION; exit 1 ;;
esac
emit_secret
echo DEMO_OK
