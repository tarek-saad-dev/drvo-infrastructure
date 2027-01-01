#!/usr/bin/env bash
# Publish the DRVO Software Intelligence explorer (static files) at https://erp.drvotech.com/intel/.
# Runs as root through the existing drvo-automation SSH gateway.
# stdin: line 1 "<sha>" (odoo-20 commit the bundle was built from), line 2 "<pubkey_b64>|-" and "new-login"|"-"
# (one-time RSA public key: a newly generated team login is printed only encrypted to it, because logs are public),
# then a gzip tar of the site folder.
# The explorer is behind HTTP basic auth (/etc/nginx/drvo-intel.htpasswd, user "drvo").
# Unapproved proposals arrive as data/proposals.enc, encrypted to /etc/drvo-intel/proposals-key.pem, which is
# generated here on first use and never leaves the server (its public half is printed as INTEL_PROPOSALS_PUBKEY).
# Touches only /var/www/drvo-intel, /etc/nginx/snippets/drvo-intel.conf and one include line per
# server block of /etc/nginx/sites-available/odoo20.conf. Keeps the current and one previous release.
set -Eeuo pipefail
set +x
umask 022
cd /
(( EUID == 0 && $# == 0 )) || exit 1
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

ROOT=/var/www/drvo-intel
SNIP=/etc/nginx/snippets/drvo-intel.conf
SITE=/etc/nginx/sites-available/odoo20.conf
URL=https://erp.drvotech.com/intel/

IFS=' ' read -r sha || true
[[ "$sha" =~ ^[0-9a-f]{40}$ ]] || { echo INTEL_BAD_SHA; exit 1; }
IFS=' ' read -r pubkey_b64 login_mode || true
[[ "$pubkey_b64" == - || "$pubkey_b64" =~ ^[A-Za-z0-9+/=]{200,2000}$ ]] || { echo INTEL_BAD_PUBKEY; exit 1; }
[[ "${login_mode:--}" == - || "$login_mode" == new-login ]] || { echo INTEL_BAD_LOGIN_MODE; exit 1; }
KEYDIR=/etc/drvo-intel
HTP=/etc/nginx/drvo-intel.htpasswd
[[ -f "$SITE" ]] || { echo INTEL_ODOO_SITE_MISSING; exit 1; }
avail=$(df -BM --output=avail /var/www 2>/dev/null | tail -n1 | tr -dc 0-9)
(( avail >= 500 )) || { echo "INTEL_LOW_DISK avail=${avail}M"; exit 1; }

install -d -m 0755 "$ROOT/releases"
stage=$(mktemp -d "$ROOT/releases/.stage.XXXXXX")
trap 'rm -rf -- "$stage"' EXIT
head -c 104857600 > "$stage/bundle.tgz"          # 100 MB cap
tar -tzf "$stage/bundle.tgz" > "$stage/list" 2>/dev/null || { echo INTEL_BAD_BUNDLE; exit 1; }
if grep -qE '(^/|(^|/)\.\.(/|$))' "$stage/list"; then echo INTEL_UNSAFE_PATHS; exit 1; fi
mkdir "$stage/site"
tar -xzf "$stage/bundle.tgz" -C "$stage/site" --no-same-owner --no-same-permissions
find "$stage/site" -type l -delete
[[ -f "$stage/site/index.html" && -f "$stage/site/data/graph.json" ]] || { echo INTEL_INCOMPLETE_BUNDLE; exit 1; }
rm -f "$stage/site/data/installed.json"           # server facts never go to a public URL

# ---- proposals (encrypted to this server's key)
install -d -m 0700 "$KEYDIR"
if [[ ! -s "$KEYDIR/proposals-key.pem" ]]; then
  ( umask 077; openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:4096 -out "$KEYDIR/proposals-key.pem" 2>/dev/null )
  echo INTEL_PROPOSALS_KEY_CREATED
fi
echo "INTEL_PROPOSALS_PUBKEY=$(openssl pkey -in "$KEYDIR/proposals-key.pem" -pubout 2>/dev/null | base64 -w0)"
if [[ -f "$stage/site/data/proposals.enc" ]]; then
  pk=$(sed -n 1p "$stage/site/data/proposals.enc"); pd=$(sed -n 2p "$stage/site/data/proposals.enc")
  if K=$(printf '%s' "$pk" | base64 -d | openssl pkeyutl -decrypt -inkey "$KEYDIR/proposals-key.pem" -pkeyopt rsa_padding_mode:oaep -pkeyopt rsa_oaep_md:sha256 2>/dev/null) \
     && printf '%s' "$pd" | base64 -d | K="$K" openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -pass env:K -out "$stage/prop.tgz" 2>/dev/null \
     && tar -tzf "$stage/prop.tgz" > "$stage/prop.list" 2>/dev/null && ! grep -qvE '^(\./)?(proposals/?|proposals/[A-Za-z0-9._-]+\.json)$' "$stage/prop.list"; then
    tar -xzf "$stage/prop.tgz" -C "$stage/site/data" --no-same-owner --no-same-permissions
    echo "INTEL_PROPOSALS=$(find "$stage/site/data/proposals" -type f -name '*.json' ! -name index.json | wc -l)"
  else
    echo INTEL_PROPOSALS_DECRYPT_FAILED
  fi
  unset K; rm -f "$stage/site/data/proposals.enc" "$stage/prop.tgz"
fi

# ---- team login (basic auth); a new password is printed only encrypted to the one-time key
new_pw=""
if [[ ! -s "$HTP" || "${login_mode:--}" == new-login ]]; then
  [[ "$pubkey_b64" != - ]] || { echo INTEL_LOGIN_NEEDS_PUBKEY; exit 1; }
  printf '%s' "$pubkey_b64" | base64 -d > "$stage/pub.pem"
  openssl pkey -pubin -in "$stage/pub.pem" -noout 2>/dev/null || { echo INTEL_BAD_PUBKEY; exit 1; }
  new_pw=$(openssl rand -base64 30 | tr -dc 'A-Za-z0-9' | head -c 20)
  nginx_user=$(ps -o user= -C nginx 2>/dev/null | grep -v '^root$' | head -n1); nginx_user=${nginx_user:-www-data}
  ( umask 027; printf 'drvo:%s\n' "$(printf '%s' "$new_pw" | openssl passwd -apr1 -stdin)" > "$HTP.new" )
  chown "root:$(id -gn "$nginx_user")" "$HTP.new"; chmod 0640 "$HTP.new"; mv -f "$HTP.new" "$HTP"
  LK=$(openssl rand -hex 32)
  enc_data=$(printf 'user=drvo\npassword=%s\n' "$new_pw" | LK="$LK" openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -pass env:LK | base64 -w0)
  enc_key=$(printf '%s' "$LK" | openssl pkeyutl -encrypt -pubin -inkey "$stage/pub.pem" -pkeyopt rsa_padding_mode:oaep -pkeyopt rsa_oaep_md:sha256 | base64 -w0)
  unset LK
  echo "INTEL_LOGIN_ENC=$enc_key.$enc_data"
fi
find "$stage/site" -type d -exec chmod 0755 {} + ; find "$stage/site" -type f -exec chmod 0644 {} +
rel="$ROOT/releases/$sha-$(date -u +%Y%m%dT%H%M%SZ)"
mv "$stage/site" "$rel"
prev=$(readlink -f "$ROOT/current" 2>/dev/null || true)
ln -sfn "$rel" "$ROOT/current.new" && mv -Tf "$ROOT/current.new" "$ROOT/current"

if [[ ! -f "$SNIP" ]] || ! grep -q 'drvo-intel/current' "$SNIP" || ! grep -q 'auth_basic_user_file' "$SNIP"; then
  install -d -m 0755 /etc/nginx/snippets
  cat > "$SNIP" <<'NGX'
# DRVO Software Intelligence explorer (static). Managed by drvo-infrastructure ops/drvo-intel-publish.sh
location = /intel { return 301 /intel/; }
location ^~ /intel/ {
    auth_basic "DRVO team";
    auth_basic_user_file /etc/nginx/drvo-intel.htpasswd;
    alias /var/www/drvo-intel/current/;
    index index.html;
    try_files $uri $uri/ =404;
    add_header X-Robots-Tag "noindex, nofollow" always;
    add_header Cache-Control "no-cache" always;
    gzip on;
    gzip_types application/json text/css application/javascript;
}
NGX
  chmod 0644 "$SNIP"
fi
if ! grep -q 'snippets/drvo-intel.conf' "$SITE"; then
  cp -p "$SITE" "$stage/odoo20.conf.bak"
  sed -i -E 's|^([[:space:]]*)server_name[[:space:]]+erp\.drvotech\.com;|&\n\1include snippets/drvo-intel.conf;|' "$SITE"
  if ! nginx -t >"$stage/nginx-t.log" 2>&1; then
    cp -p "$stage/odoo20.conf.bak" "$SITE"
    grep -E 'emerg|error' "$stage/nginx-t.log" | tail -n 3 | sed 's/^/INTEL_NGINX_TEST: /'
    echo INTEL_NGINX_REVERTED; exit 1
  fi
  echo INTEL_NGINX_INCLUDE_ADDED
fi
nginx -t >/dev/null 2>&1 || { echo INTEL_NGINX_INVALID; exit 1; }
systemctl reload nginx
sleep 1
# without the login the page must be refused; with it (when just created) it must load
anon=$(curl -s -o /dev/null -m 20 -w '%{http_code}' --resolve erp.drvotech.com:443:127.0.0.1 "$URL" || true)
if [[ -n "$new_pw" ]]; then
  code=$(curl -s -o /dev/null -m 20 -w '%{http_code}' -u "drvo:$new_pw" --resolve erp.drvotech.com:443:127.0.0.1 "$URL" || true)
  data=$(curl -s -o /dev/null -m 20 -w '%{http_code}' -u "drvo:$new_pw" --resolve erp.drvotech.com:443:127.0.0.1 "${URL}data/graph.json" || true)
else
  code=$([[ "$anon" == 401 && -f "$ROOT/current/index.html" ]] && echo 200 || echo "$anon")
  data=$([[ -f "$ROOT/current/data/graph.json" ]] && echo 200 || echo 404)
fi
unset new_pw
odoo=$(curl -s -o /dev/null -m 20 -w '%{http_code}' --resolve erp.drvotech.com:443:127.0.0.1 "https://erp.drvotech.com/web/login" || true)
if [[ "$anon" != 401 || "$code" != 200 || "$data" != 200 ]]; then
  echo "INTEL_HEALTH_FAILED anon=$anon page=$code data=$data"
  if [[ -n "$prev" && -d "$prev" ]]; then ln -sfn "$prev" "$ROOT/current.new" && mv -Tf "$ROOT/current.new" "$ROOT/current"; echo INTEL_ROLLED_BACK; fi
  exit 1
fi
# keep current + one previous release (only this adapter's own release folders)
mapfile -t olds < <(find "$ROOT/releases" -mindepth 1 -maxdepth 1 -type d -name '[0-9a-f]*-*T*Z' -printf '%T@ %p\n' | sort -nr | awk 'NR>2{print $2}')
for d in "${olds[@]}"; do [[ "$d" != "$(readlink -f "$ROOT/current")" ]] && rm -rf -- "$d"; done
echo "INTEL_PUBLISHED url=$URL sha=${sha:0:8} anon=$anon page=$code data=$data proposals=$([[ -d "$ROOT/current/data/proposals" ]] && echo yes || echo no) odoo_login=$odoo size=$(du -sm "$rel" | cut -f1)MB"
