#!/usr/bin/env bash
# Read-only Odoo 20 module inventory for DRVO Software Intelligence.
# Runs as root through the existing drvo-automation SSH gateway (same route as odoo-20-deploy.sh).
# stdin: "<pubkey_b64>"  — the caller's one-time RSA public key (PEM, base64).
# Every query runs in a READ ONLY transaction with a statement timeout; nothing is written,
# no role, grant, service or file outside a private temp dir is created or changed.
# Plain output is limited to counts; module names and database names are returned only
# encrypted (AES-256 data key wrapped with RSA-OAEP), because workflow logs may be public.
set -Eeuo pipefail
set +x
umask 077
cd /
(( EUID == 0 && $# == 0 )) || exit 1
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

IFS=" " read -r pubkey_b64 || true
[[ "$pubkey_b64" =~ ^[A-Za-z0-9+/=]{200,2000}$ ]] || { echo ODOO20_INV_INVALID_PUBKEY; exit 1; }
[[ -f /etc/odoo20/odoo.conf ]] || { echo ODOO20_INV_CONFIG_MISSING; exit 1; }

tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
printf '%s' "$pubkey_b64" | base64 -d > "$tmp/pub.pem"
openssl rsa -pubin -in "$tmp/pub.pem" -noout >/dev/null 2>&1 || { echo ODOO20_INV_BAD_PUBKEY; exit 1; }

ro() {  # ro <db> <sql>  — read-only, bounded, no psqlrc
  su - postgres -c "PGOPTIONS='-c default_transaction_read_only=on -c statement_timeout=15000' psql -X -q -v ON_ERROR_STOP=1 -tA -F '|' -d '$1' -c \"$2\""
}

out="$tmp/inventory.txt"
echo "SERVICE_ACTIVE=$(systemctl is-active odoo20.service 2>/dev/null || true)" > "$out"
echo "RUNTIME_SHA=$(su -s /bin/bash odoo20 -c 'git -C /opt/odoo20/src rev-parse HEAD 2>/dev/null' 2>/dev/null || true)" >> "$out"
dbs=$(ro postgres "SELECT d.datname FROM pg_database d JOIN pg_roles r ON r.oid = d.datdba WHERE r.rolname = 'odoo20' AND NOT d.datistemplate ORDER BY 1")
ndb=0; total=0
for db in $dbs; do
  [[ "$db" =~ ^[a-z][a-z0-9_]{2,40}$ ]] || { echo "SKIPPED_DB_NAME_UNSAFE" >> "$out"; continue; }
  has=$(ro "$db" "SELECT to_regclass('public.ir_module_module') IS NOT NULL")
  [[ "$has" == t ]] || { echo "DB=$db|not-odoo" >> "$out"; continue; }
  ndb=$((ndb + 1))
  echo "DB=$db" >> "$out"
  echo "TABLES=$(ro "$db" "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'")" >> "$out"
  echo "MODELS=$(ro "$db" "SELECT count(*) FROM ir_model")" >> "$out"
  ro "$db" "SELECT 'MODULE=' || name || '|' || state || '|' || coalesce(latest_version, '') FROM ir_module_module WHERE state IN ('installed', 'to upgrade', 'to install', 'to remove') ORDER BY name LIMIT 2000" >> "$out"
  n=$(grep -c '^MODULE=' "$out" || true); total=$n
done

echo "ODOO20_INV_DATABASES=$ndb"
echo "ODOO20_INV_MODULE_ROWS=$total"
echo "ODOO20_INV_SERVICE_ACTIVE=$(systemctl is-active odoo20.service 2>/dev/null || true)"
K=$(openssl rand -hex 32)
export K
enc_data=$(openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -pass env:K -in "$out" | base64 -w0)
enc_key=$(printf '%s' "$K" | openssl pkeyutl -encrypt -pubin -inkey "$tmp/pub.pem" -pkeyopt rsa_padding_mode:oaep -pkeyopt rsa_oaep_md:sha256 | base64 -w0)
unset K
echo "ENC_KEY=$enc_key"
echo "ENC_DATA=$enc_data"
echo ODOO20_INV_OK
