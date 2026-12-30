#!/usr/bin/env bash
set -Eeuo pipefail
set +x
umask 077
expected=6e5f783b25b2c7c0b1998b08d4d0f83e0e6d1ff6
test "$(id -u)" = 0
domain=jadwalak.drvotech.com
exec 9>/run/lock/jadwalak-deploy.lock
flock -n 9
test "$(cat /opt/jadwalak/SOURCE_SHA)" = "$expected"
test -f /etc/jadwalak/pre-migration.dump
test -f /etc/jadwalak/api.env
test "$(stat -c %a /etc/jadwalak/api.env)" = 600
test -x /opt/jadwalak/api/Jadwalak.Api
test -s /var/www/jadwalak/web/index.html
test -f /etc/systemd/system/jadwalak-api.service
for svc in nginx postgresql; do systemctl is-active --quiet "$svc"; done
! systemctl is-active --quiet jadwalak-api
[[ -z "$(ss -Hlt 'sport = :5055')" ]]
for path in /etc/nginx/sites-available/jadwalak /etc/nginx/sites-enabled/jadwalak /etc/nginx/sites-enabled/jadwalak.conf /etc/nginx/conf.d/jadwalak.conf; do
  [[ ! -e "$path" && ! -L "$path" ]] || exit 1
done
nginx -t >/dev/null 2>&1
nginx -T 2>/dev/null | awk '/server_name[^;]*jadwalak[.]drvotech[.]com/{found=1} END{exit found?1:0}'
pg() { runuser -u postgres -- psql -X -v ON_ERROR_STOP=1 "$@"; }
test "$(pg -At -d jadwalak_prod -c "SELECT string_agg(left(id,4),',' ORDER BY id) FROM schema_migrations")" = 0001,0002,0003,0004,0005,0006
echo EXISTING_MIGRATED_RELEASE_OK
cert_reason() {
  local p=/etc/jadwalak/certbot.log
  if [[ ! -f "$p" ]]; then echo CERTBOT_LOG_NOT_FOUND
  elif grep -qi 'unrecognized arguments' "$p"; then echo CERTBOT_ARGUMENT_ERROR
  elif grep -qi 'too many' "$p"; then echo CERTBOT_RATE_LIMIT
  elif grep -qiE 'another instance|lock' "$p"; then echo CERTBOT_LOCKED
  elif grep -qiE 'unauthorized|invalid response|challenge failed|timeout during connect' "$p"; then echo CERTBOT_CHALLENGE_ERROR
  elif grep -qi 'successfully received certificate' "$p"; then echo CERTBOT_CERT_RECEIVED
  else echo CERTBOT_OTHER_OR_EXISTING; fi
}
cert_reason
stage=$(mktemp -d /opt/jadwalak-finish.XXXXXX)
nginx_added=0
started=0
cleanup() {
  rc=$?
  if (( rc )); then
    if (( started )); then systemctl disable --now jadwalak-api >/dev/null 2>&1 || true; fi
    if (( nginx_added )); then
      rm -f /etc/nginx/sites-enabled/jadwalak /etc/nginx/sites-enabled/jadwalak.conf /etc/nginx/conf.d/jadwalak.conf /etc/nginx/sites-available/jadwalak
      nginx -t >/dev/null 2>&1 && systemctl reload nginx || true
    fi
    echo HTTPS_FINISH_FAILED_DATA_PRESERVED
  fi
  rm -f -- /var/www/jadwalak/web/.well-known/acme-challenge/jadwalak-preflight
  rm -rf -- "$stage"
  exit "$rc"
}
trap cleanup EXIT
systemctl list-units --type=service --state=running --no-legend --plain | awk '{print $1}' | sort > "$stage/before"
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
found=0
for link in /etc/nginx/sites-enabled/jadwalak /etc/nginx/sites-enabled/jadwalak.conf /etc/nginx/conf.d/jadwalak.conf; do
  [[ -d "$(dirname "$link")" ]] || continue
  ln -s /etc/nginx/sites-available/jadwalak "$link"
  if nginx -T 2>/dev/null | awk '/server_name[^;]*jadwalak[.]drvotech[.]com/{found=1} END{exit found?0:1}'; then
    echo JADWALAK_VHOST_INCLUDED
    found=1
    break
  fi
  rm -f "$link"
done
test "$found" = 1
nginx -t >/dev/null 2>&1
systemctl reload nginx
echo HTTP_CONFIG_OK
sleep 2
install -d -m 0755 /var/www/jadwalak/web/.well-known/acme-challenge
printf '%s' jadwalak-acme-ok > /var/www/jadwalak/web/.well-known/acme-challenge/jadwalak-preflight
chmod 0644 /var/www/jadwalak/web/.well-known/acme-challenge/jadwalak-preflight
test "$(curl -fsS --noproxy '*' --retry 15 --retry-all-errors --retry-delay 1 --max-time 8 "http://$domain/.well-known/acme-challenge/jadwalak-preflight")" = jadwalak-acme-ok
echo PUBLIC_ACME_ROUTE_OK
rm -f /var/www/jadwalak/web/.well-known/acme-challenge/jadwalak-preflight
if ! test -s /etc/letsencrypt/live/jadwalak.drvotech.com/fullchain.pem; then
  if ! timeout 160 certbot certonly --webroot -w /var/www/jadwalak/web -d "$domain" --non-interactive --agree-tos --register-unsafely-without-email --no-directory-hooks > /etc/jadwalak/certbot.log 2>&1; then
    cert_reason
    exit 1
  fi
fi
echo CERTIFICATE_PRESENT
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
echo HTTPS_CONFIG_OK
sleep 2
curl -fsS --noproxy '*' --retry 15 --retry-all-errors --retry-delay 1 --max-time 8 "https://$domain/health" | python3 -c 'import json,sys; v=json.load(sys.stdin); assert v["status"]==v["database"]=="ok"'
echo PUBLIC_API_HEALTH_OK
curl -fsS --noproxy '*' --retry 15 --retry-all-errors --retry-delay 1 --max-time 8 "https://$domain/" -o "$stage/index.html"
grep -qi flutter "$stage/index.html"
echo PUBLIC_WEB_INDEX_OK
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
