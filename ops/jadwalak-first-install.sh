#!/usr/bin/env bash
# First install only. No existing project or database is modified.
set -Eeuo pipefail
set +x
umask 077
expected=6e5f783b25b2c7c0b1998b08d4d0f83e0e6d1ff6
test "$(id -u)" = 0
[[ "$BUNDLE_SHA" =~ ^[0-9a-f]{64}$ ]]
domain=jadwalak.drvotech.com
exec 9>/run/lock/jadwalak-deploy.lock
flock -n 9
for svc in nginx postgresql; do systemctl is-active --quiet "$svc"; done
nginx -t >/dev/null 2>&1
[[ -z "$(ss -Hlt 'sport = :5055')" ]]
[[ "$(df -Pm / | awk 'NR==2{print $4}')" -ge 2048 ]]
for path in /opt/jadwalak /etc/jadwalak /var/www/jadwalak /var/lib/jadwalak /etc/systemd/system/jadwalak-api.service /etc/nginx/sites-available/jadwalak /etc/nginx/sites-enabled/jadwalak /etc/letsencrypt/live/jadwalak.drvotech.com; do
  [[ ! -e "$path" && ! -L "$path" ]] || { echo JADWALAK_PATH_ALREADY_EXISTS; exit 1; }
done
! getent passwd jadwalak >/dev/null
! getent group jadwalak >/dev/null
nginx -T 2>/dev/null | awk '/server_name[^;]*jadwalak[.]drvotech[.]com/{found=1} END{exit found?1:0}'
pg() { runuser -u postgres -- psql -X -v ON_ERROR_STOP=1 "$@"; }
[[ "$(pg -At -d postgres -c "SELECT count(*) FROM pg_database WHERE datname IN ('jadwalak_prod','jadwalak_restore_check')")" == 0 ]]
[[ "$(pg -At -d postgres -c "SELECT count(*) FROM pg_roles WHERE rolname='jadwalak_prod_app'")" == 0 ]]
echo BEFORE
df -h / | tail -1
free -m | awk '/Mem:/{print "RAM_AVAILABLE_MB=" $7}'
stage=$(mktemp -d /opt/jadwalak-stage.XXXXXX)
started=0
nginx_added=0
restore_created=0
cleanup() {
  rc=$?
  if (( restore_created )); then
    runuser -u postgres -- dropdb --if-exists jadwalak_restore_check >/dev/null 2>&1 || true
  fi
  if (( rc )); then
    if (( started )); then systemctl disable --now jadwalak-api >/dev/null 2>&1 || true; fi
    if (( nginx_added )); then
      rm -f -- /etc/nginx/sites-enabled/jadwalak /etc/nginx/sites-available/jadwalak
      nginx -t >/dev/null 2>&1 && systemctl reload nginx || true
    fi
    echo FIRST_INSTALL_FAILED_DATA_PRESERVED
  fi
  rm -rf -- "$stage"
  exit "$rc"
}
trap cleanup EXIT
systemctl list-units --type=service --state=running --no-legend --plain | awk '{print $1}' | sort > "$stage/before"
timeout 120 cat > "$stage/bundle.tar.gz"
echo "$BUNDLE_SHA  $stage/bundle.tar.gz" | sha256sum --check --status
echo BUNDLE_VERIFIED
python3 - "$stage/bundle.tar.gz" <<'PY'
import sys,tarfile
with tarfile.open(sys.argv[1],"r:gz") as f:
    for m in f:
        p=m.name.split("/")
        if m.name.startswith("/") or ".." in p or not (m.isdir() or m.isfile()) or p[0] not in {"api","web","deploy","SOURCE_SHA"}:
            raise SystemExit("Unexpected archive member")
PY
mkdir "$stage/unpacked"
tar --no-same-owner --no-same-permissions -xzf "$stage/bundle.tar.gz" -C "$stage/unpacked"
test "$(cat "$stage/unpacked/SOURCE_SHA")" = "$expected"
test -x "$stage/unpacked/api/Jadwalak.Api"
test -s "$stage/unpacked/web/index.html"
test -s "$stage/unpacked/deploy/jadwalak-api.service"
useradd --system --user-group --home-dir /var/lib/jadwalak --shell /usr/sbin/nologin jadwalak
install -d -m 0755 /opt/jadwalak /var/www/jadwalak
install -d -m 0700 /etc/jadwalak
mv "$stage/unpacked/api" /opt/jadwalak/api
mv "$stage/unpacked/web" /var/www/jadwalak/web
chmod -R u=rwX,go=rX /opt/jadwalak/api /var/www/jadwalak/web
install -m 0644 "$stage/unpacked/SOURCE_SHA" /opt/jadwalak/SOURCE_SHA
pass=$(openssl rand -hex 32)
# Pass credentials through stdin only; do not emit SQL with passwords.
printf "CREATE ROLE jadwalak_prod_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD '%s';\n" "$pass" | pg -d postgres > /etc/jadwalak/provision.log 2>&1
pg -d postgres -c 'CREATE DATABASE jadwalak_prod OWNER jadwalak_prod_app' >/dev/null
pg -d postgres -c 'REVOKE CONNECT ON DATABASE jadwalak_prod FROM PUBLIC' >/dev/null
pg -d jadwalak_prod -c 'CREATE EXTENSION IF NOT EXISTS btree_gist' >/dev/null
printf '%s\n' 'ASPNETCORE_ENVIRONMENT=Production' 'JADWALAK_ALLOWED_ORIGINS=https://jadwalak.drvotech.com' "JADWALAK_DB_CONNECTION=Host=127.0.0.1;Port=5432;Database=jadwalak_prod;Username=jadwalak_prod_app;Password=$pass" > /etc/jadwalak/api.env
chmod 0600 /etc/jadwalak/api.env
unset pass
# First-install backup and isolated restore rehearsal on this actual PG host.
runuser -u postgres -- pg_dump -Fc jadwalak_prod > /etc/jadwalak/pre-migration.dump
runuser -u postgres -- createdb -O jadwalak_prod_app jadwalak_restore_check
restore_created=1
pg -d postgres -c 'REVOKE CONNECT ON DATABASE jadwalak_restore_check FROM PUBLIC' >/dev/null
runuser -u postgres -- pg_restore -e -d jadwalak_restore_check < /etc/jadwalak/pre-migration.dump >/dev/null 2>&1
test "$(pg -At -d jadwalak_restore_check -c "SELECT count(*) FROM pg_tables WHERE schemaname='public'")" = 0
runuser -u postgres -- dropdb jadwalak_restore_check
restore_created=0
echo PRE_MIGRATION_RESTORE_OK
# systemd loads the protected env file, no passwords passed in args.
systemd-run --quiet --wait --collect --unit=jadwalak-migrate -p User=jadwalak -p Group=jadwalak -p EnvironmentFile=/etc/jadwalak/api.env -p WorkingDirectory=/opt/jadwalak/api -p StandardOutput=null -p StandardError=null /opt/jadwalak/api/Jadwalak.Api --migrate
test "$(pg -At -d jadwalak_prod -c "SELECT string_agg(left(id,4),',' ORDER BY id) FROM schema_migrations")" = 0001,0002,0003,0004,0005,0006
echo MIGRATIONS_6_OK
install -m 0644 "$stage/unpacked/deploy/jadwalak-api.service" /etc/systemd/system/jadwalak-api.service
systemd-analyze verify /etc/systemd/system/jadwalak-api.service >/dev/null 2>&1
systemctl daemon-reload
started=1
systemctl enable --now jadwalak-api >/dev/null 2>&1
curl -fsS --retry 15 --retry-connrefused --retry-delay 1 http://127.0.0.1:5055/health | python3 -c 'import json,sys; v=json.load(sys.stdin); assert v["status"]==v["database"]=="ok"'
echo API_LOCAL_OK
# HTTP only serves ACME challenge until HTTPS is ready.
cat > /etc/nginx/sites-available/jadwalak <<'HTTP'
server {
    listen 80;
    listen [::]:80;
    server_name jadwalak.drvotech.com;
    root /var/www/jadwalak/web;
    location /.well-known/acme-challenge/ { try_files $uri =404; }
    location / { return 503; }
}
HTTP
nginx_added=1
ln -s /etc/nginx/sites-available/jadwalak /etc/nginx/sites-enabled/jadwalak
nginx -t >/dev/null 2>&1
systemctl reload nginx
timeout 160 certbot certonly --webroot -w /var/www/jadwalak/web -d "$domain" --non-interactive --agree-tos --register-unsafely-without-email --no-directory-hooks > /etc/jadwalak/certbot.log 2>&1
test -s /etc/letsencrypt/live/jadwalak.drvotech.com/fullchain.pem
cat > /etc/nginx/sites-available/jadwalak <<'HTTPS'
server {
    listen 80;
    listen [::]:80;
    server_name jadwalak.drvotech.com;
    root /var/www/jadwalak/web;
    location /.well-known/acme-challenge/ { try_files $uri =404; }
    location / { return 301 https://jadwalak.drvotech.com$request_uri; }
}
server {
    listen 443 ssl;
    listen [::]:443 ssl;
    server_name jadwalak.drvotech.com;
    ssl_certificate /etc/letsencrypt/live/jadwalak.drvotech.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/jadwalak.drvotech.com/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    root /var/www/jadwalak/web;
    index index.html;
    client_max_body_size 10m;
    location = /health { proxy_pass http://127.0.0.1:5055/health; }
    location = /v1/auth/challenges { return 403; }
    location = /v1/auth/verify { return 403; }
    location /v1/ {
        proxy_pass http://127.0.0.1:5055;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 60s;
    }
    location = /index.html { add_header Cache-Control "no-store"; }
    location = /flutter_service_worker.js { add_header Cache-Control "no-store"; }
    location / { try_files $uri $uri/ /index.html; }
}
HTTPS
nginx -t >/dev/null 2>&1
systemctl reload nginx
curl -fsS --max-time 15 "https://$domain/health" | python3 -c 'import json,sys; v=json.load(sys.stdin); assert v["status"]==v["database"]=="ok"'
curl -fsS --max-time 15 "https://$domain/" | grep -qi flutter
curl -fsS --max-time 30 "https://$domain/main.dart.js" -o "$stage/live.js"
grep -qF "https://$domain/v1" "$stage/live.js"
! grep -Eq '127[.]0[.]0[.]1:5055|localhost:8088' "$stage/live.js"
systemctl list-units --type=service --state=running --no-legend --plain | awk '{print $1}' | sort > "$stage/after"
test -z "$(comm -23 "$stage/before" "$stage/after")"
for svc in jadwalak-api nginx postgresql; do systemctl is-active --quiet "$svc"; done
echo "RELEASE=$expected"
echo HTTPS_WEB_API_OK
echo ORIGINAL_SERVICES_STILL_RUNNING
du -sh /opt/jadwalak /var/www/jadwalak
systemctl show jadwalak-api -p MemoryCurrent
df -h / | tail -1
free -m | awk '/Mem:/{print "RAM_AVAILABLE_MB=" $7}'
rm -f /etc/jadwalak/pre-migration.dump /etc/jadwalak/provision.log
 echo FIRST_INSTALL_OK
