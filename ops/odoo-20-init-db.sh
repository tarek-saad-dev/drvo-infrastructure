#!/usr/bin/env bash
# Creates the initial Odoo 20.0 database via local HTTP and returns credentials
# encrypted with the caller's one-time RSA-2048 public key (never prints plaintext secrets).
# Runs as root through the existing drvo-automation SSH gateway.
# stdin: "<db_name> <login_email> <pubkey_b64>"
set -Eeuo pipefail
set +x
umask 077
cd /
(( EUID == 0 && $# == 0 )) || exit 1
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

IFS=' ' read -r db_name login_email pubkey_b64
[[ "$db_name" =~ ^[a-z][a-z0-9_]{2,40}$ ]] || { echo ODOO20_INVALID_DB_NAME; exit 1; }
[[ "$login_email" =~ ^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$ ]] || { echo ODOO20_INVALID_EMAIL; exit 1; }
[[ "$pubkey_b64" =~ ^[A-Za-z0-9+/=]+$ ]] || { echo ODOO20_INVALID_PUBKEY; exit 1; }

conf=/etc/odoo20/odoo.conf
[[ -f "$conf" ]] || { echo ODOO20_CONFIG_MISSING; exit 1; }

tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
printf '%s' "$pubkey_b64" | base64 -d > "$tmp/pub.pem"
openssl rsa -pubin -in "$tmp/pub.pem" -noout >/dev/null 2>&1 || { echo ODOO20_BAD_PUBKEY; exit 1; }

admin_passwd=$(awk -F'=' '/^[[:space:]]*admin_passwd[[:space:]]*=/{sub(/^[[:space:]]+/, "", $2); sub(/[[:space:]]+$/, "", $2); print $2; exit}' "$conf")
[[ -n "$admin_passwd" ]] || { echo ODOO20_ADMIN_PASSWD_EMPTY; exit 1; }

exists=$(su - postgres -c "psql -tAc \"SELECT 1 FROM pg_database WHERE datname='$db_name'\"" | tr -d '[:space:]')
if [[ "$exists" == "1" ]]; then
  echo "ODOO20_DB_ALREADY_EXISTS=$db_name"
  exit 1
fi

login_pass="Drvo$(openssl rand -hex 6)!"

echo "ODOO20_CREATING_DB=$db_name"
http_code=$(curl -sS -o "$tmp/create.html" -w '%{http_code}' --max-time 240 \
  -X POST "http://127.0.0.1:8069/web/database/create" \
  --data-urlencode "master_pwd=$admin_passwd" \
  --data-urlencode "name=$db_name" \
  --data-urlencode "login=$login_email" \
  --data-urlencode "password=$login_pass" \
  --data-urlencode "phone=" \
  --data-urlencode "lang=en_US" \
  --data-urlencode "country_code=eg" || echo "000")

echo "ODOO20_CREATE_HTTP=$http_code"
exists_after=$(su - postgres -c "psql -tAc \"SELECT 1 FROM pg_database WHERE datname='$db_name'\"" | tr -d '[:space:]')
if [[ "$exists_after" != "1" ]]; then
  echo ODOO20_DB_CREATE_FAILED
  exit 1
fi
echo "ODOO20_DB_CREATED=$db_name"

login_code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 --resolve "erp.drvotech.com:443:127.0.0.1" "https://erp.drvotech.com/web/login" || echo "000")
echo "ODOO20_LOGIN_HTTP=$login_code"

payload=$(python3 -c 'import json,sys; print(json.dumps({"db":sys.argv[1],"login":sys.argv[2],"password":sys.argv[3],"master_passwd":sys.argv[4],"url":"https://erp.drvotech.com/web/login"}))' \
  "$db_name" "$login_email" "$login_pass" "$admin_passwd")
enc=$(printf '%s' "$payload" | openssl pkeyutl -encrypt -pubin -inkey "$tmp/pub.pem" -pkeyopt rsa_padding_mode:oaep -pkeyopt rsa_oaep_md:sha256 | base64 -w0)
echo "ENC_PAYLOAD=$enc"
echo ODOO20_INIT_OK
