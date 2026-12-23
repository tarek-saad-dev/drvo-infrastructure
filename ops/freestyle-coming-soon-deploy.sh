#!/usr/bin/env bash
# Fixed, idempotent deployment of the static Coming Soon page for freestyledevelopmentllc.com.
# Reads verified index.html bytes from stdin, installs only under /var/www/freestyledevelopmentllc.com
# and /etc/nginx/sites-{available,enabled}/freestyledevelopmentllc.com.conf, with automatic rollback.
set -Eeuo pipefail
set +x
umask 022
cd /
(( EUID == 0 && $# == 0 ))
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

domain=freestyledevelopmentllc.com
www_domain=www.freestyledevelopmentllc.com
webroot=/var/www/freestyledevelopmentllc.com
acme_root=/var/www/freestyle-acme
avail="/etc/nginx/sites-available/${domain}.conf"
enabled="/etc/nginx/sites-enabled/${domain}.conf"
cert_dir="/etc/letsencrypt/live/${domain}"
html_sha=6cb5db0cb3732b2bc2a24490d556034cf2db7fa5bcc3f8a3539ddb492844346e

exec 9>/run/lock/drvo-freestyle-coming-soon.lock
flock -n 9

df -Pk /var/www | awk 'NR==2 {print "DISK_AVAILABLE_KIB_BEFORE="$4; if($4<262144) exit 1}'
awk '/^MemAvailable:/ {print "MEM_AVAILABLE_KIB="$2; if($2<262144) exit 1}' /proc/meminfo

# Fail closed if any foreign Nginx vhost already claims freestyledevelopmentllc.com.
python3 - "$domain" "$www_domain" "$avail" "$enabled" <<'PY'
import pathlib, re, sys
targets = {sys.argv[1].lower(), sys.argv[2].lower()}
allowed = {pathlib.Path(sys.argv[3]).resolve(strict=False), pathlib.Path(sys.argv[4]).resolve(strict=False)}
conflicts = []
for folder in ('/etc/nginx/sites-enabled', '/etc/nginx/conf.d'):
    d = pathlib.Path(folder)
    if not d.is_dir():
        continue
    for p in sorted(d.glob('*')):
        try:
            real = p.resolve(strict=True)
        except OSError:
            continue
        if real in allowed or not real.is_file():
            continue
        text = real.read_text(errors='replace')
        names = {
            n.lower()
            for line in re.findall(r'(?m)^\s*server_name\s+([^;#\n]+);', text)
            for n in line.split()
        }
        if names & targets:
            conflicts.append(str(real))
if conflicts:
    print('FREESTYLE_EXISTING_VHOST_REVIEW_REQUIRED=' + ','.join(sorted(set(conflicts))))
    sys.exit(1)
print('FREESTYLE_VHOST_CONFLICT_CHECK=PASS')
PY

stage=$(mktemp -d /tmp/drvo-freestyle-stage.XXXXXXXX)
had_avail=false
had_enabled=false
had_index=false
nginx_changed=false
index_changed=false

if [[ -f "$avail" ]]; then
  cp -a "$avail" "$stage/prev.conf"
  had_avail=true
fi
if [[ -e "$enabled" || -L "$enabled" ]]; then
  had_enabled=true
fi
if [[ -f "$webroot/index.html" ]]; then
  cp -a "$webroot/index.html" "$stage/prev.index.html"
  had_index=true
fi

write_http_conf() {
  cat > "$avail" <<EOF
server {
    listen 80;
    listen [::]:80;
    server_name ${domain} ${www_domain};

    root ${webroot};
    index index.html;

    location ^~ /.well-known/acme-challenge/ {
        root ${acme_root};
        default_type "text/plain";
        allow all;
    }

    location / {
        try_files \$uri \$uri/ /index.html;
    }

    add_header X-Frame-Options "SAMEORIGIN" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header Referrer-Policy "strict-origin-when-cross-origin" always;
}
EOF
  chmod 0644 "$avail"
  chown root:root "$avail"
}

write_https_conf() {
  cat > "$avail" <<EOF
server {
    listen 80;
    listen [::]:80;
    server_name ${domain} ${www_domain};

    location ^~ /.well-known/acme-challenge/ {
        root ${acme_root};
        default_type "text/plain";
        allow all;
    }

    location / {
        return 301 https://${domain}\$request_uri;
    }
}

server {
    listen 443 ssl;
    listen [::]:443 ssl;
    http2 on;
    server_name ${domain} ${www_domain};

    ssl_certificate ${cert_dir}/fullchain.pem;
    ssl_certificate_key ${cert_dir}/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_prefer_server_ciphers off;

    root ${webroot};
    index index.html;

    location / {
        try_files \$uri \$uri/ /index.html;
    }

    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    add_header X-Frame-Options "SAMEORIGIN" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header Referrer-Policy "strict-origin-when-cross-origin" always;
}
EOF
  chmod 0644 "$avail"
  chown root:root "$avail"
}

wait_local_http() {
  local body
  for _ in $(seq 1 12); do
    if body=$(curl -fsS --max-time 5 --resolve "${domain}:80:127.0.0.1" "http://${domain}/" 2>/dev/null) && grep -q 'Freestyle Development LLC' <<< "$body"; then
      return 0
    fi
    sleep 1
  done
  echo "FREESTYLE_HTTP_DIAG_LISTEN=$(ss -H -ltn 'sport = :80' | tr '\n' ';' || true)"
  echo "FREESTYLE_HTTP_DIAG_INCLUDE=$(grep -E 'sites-enabled|conf\.d' /etc/nginx/nginx.conf 2>/dev/null | tr '\n' ';' || true)"
  return 1
}

wait_local_https() {
  local body
  for _ in $(seq 1 12); do
    if body=$(curl -fsS --max-time 5 --resolve "${domain}:443:127.0.0.1" "https://${domain}/" 2>/dev/null) && grep -q 'Freestyle Development LLC' <<< "$body"; then
      return 0
    fi
    sleep 1
  done
  return 1
}

cleanup() {
  local rc=$?
  trap - EXIT
  if [[ "$rc" != 0 ]]; then
    if [[ "$nginx_changed" == true ]]; then
      if [[ "$had_avail" == true ]]; then
        cp -a "$stage/prev.conf" "$avail" || true
      else
        rm -f -- "$avail" || true
      fi
      if [[ "$had_enabled" != true ]]; then
        rm -f -- "$enabled" || true
      fi
      nginx -t >/dev/null 2>&1 && systemctl reload nginx >/dev/null 2>&1 || true
      echo FREESTYLE_NGINX_ROLLBACK_ATTEMPTED
    fi
    if [[ "$index_changed" == true ]]; then
      if [[ "$had_index" == true ]]; then
        cp -a "$stage/prev.index.html" "$webroot/index.html" || true
      else
        rm -f -- "$webroot/index.html" || true
      fi
      echo FREESTYLE_CONTENT_ROLLBACK_ATTEMPTED
    fi
  fi
  rm -rf -- "$stage"
  exit "$rc"
}
trap cleanup EXIT

# Read and verify exact Coming Soon HTML from stdin.
cat > "$stage/index.html"
printf '%s  %s\n' "$html_sha" "$stage/index.html" | sha256sum -c --status
chmod 0644 "$stage/index.html"
chown root:root "$stage/index.html"

install -d -m 0755 -o root -g root "$webroot" "$acme_root"
install -m 0644 -o root -g root "$stage/index.html" "$webroot/.index.html.new"
mv -f "$webroot/.index.html.new" "$webroot/index.html"
index_changed=true

if [[ -f "${cert_dir}/fullchain.pem" && -f "${cert_dir}/privkey.pem" ]]; then
  write_https_conf
else
  write_http_conf
fi

ln -sfn "$avail" "$enabled"
nginx_changed=true
nginx -t
systemctl reload nginx

# Verify local HTTP response before attempting TLS certificate issuance.
if [[ ! -f "${cert_dir}/fullchain.pem" || ! -f "${cert_dir}/privkey.pem" ]]; then
  wait_local_http
  echo FREESTYLE_LOCAL_HTTP_VERIFIED=true

  if command -v certbot >/dev/null 2>&1; then
    if certbot certonly --webroot -w "$acme_root" \
      -d "$domain" -d "$www_domain" \
      --non-interactive --agree-tos --register-unsafely-without-email \
      --keep-until-expiring >/dev/null 2>&1; then
      cp -a "$avail" "$stage/http-working.conf"
      write_https_conf
      if nginx -t && systemctl reload nginx && wait_local_https; then
        echo FREESTYLE_TLS_CERT=issued
      else
        cp -a "$stage/http-working.conf" "$avail"
        nginx -t && systemctl reload nginx
        echo FREESTYLE_TLS_CERT=nginx_upgrade_rolled_back
      fi
    else
      echo FREESTYLE_TLS_CERT=certbot_failed_keeping_http
    fi
  else
    echo FREESTYLE_TLS_CERT=certbot_not_installed_keeping_http
  fi
else
  echo FREESTYLE_TLS_CERT=existing
fi

if [[ -f "${cert_dir}/fullchain.pem" && -f "${cert_dir}/privkey.pem" ]] && grep -q 'listen 443' "$avail"; then
  wait_local_https
  echo FREESTYLE_LOCAL_HTTPS_VERIFIED=true
else
  wait_local_http
  echo FREESTYLE_LOCAL_HTTPS_VERIFIED=false
fi

df -Pk /var/www | awk 'NR==2 {print "DISK_AVAILABLE_KIB_AFTER="$4}'
echo FREESTYLE_COMING_SOON_DEPLOY_COMPLETE
