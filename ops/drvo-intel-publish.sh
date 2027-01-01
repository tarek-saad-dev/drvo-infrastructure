#!/usr/bin/env bash
# Publish the DRVO Software Intelligence explorer (static files) at https://erp.drvotech.com/intel/.
# Runs as root through the existing drvo-automation SSH gateway.
# stdin: line 1 "<sha>" (odoo-20 commit the bundle was built from), line 2 "keep|replace|remove" (public preview of
# proposals: keep the one already published, use data/proposals/ from this bundle, or drop it), then a gzip tar of the
# site folder. The page is public (no login); server facts (installed.json) are never published.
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
IFS=' ' read -r pv_mode || true
[[ "$pv_mode" == keep || "$pv_mode" == replace || "$pv_mode" == remove ]] || { echo INTEL_BAD_PREVIEW_MODE; exit 1; }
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

# ---- public preview of proposals (only *.json directly under data/proposals)
pdir="$stage/site/data/proposals"
if [[ "$pv_mode" == replace ]]; then
  [[ -f "$pdir/index.json" ]] || { echo INTEL_PREVIEW_MISSING; exit 1; }
elif [[ "$pv_mode" == keep && -d "$ROOT/current/data/proposals" ]]; then
  rm -rf -- "$pdir"; cp -r "$ROOT/current/data/proposals" "$pdir"
else
  rm -rf -- "$pdir"
fi
if [[ -d "$pdir" ]]; then
  find "$pdir" -mindepth 1 ! \( -type f -name '*.json' -path "$pdir/*" \) -prune -exec rm -rf -- {} +
  find "$pdir" -mindepth 2 -exec rm -rf -- {} + 2>/dev/null || true
fi
rm -f "$stage/site/data/proposals.enc"
# ---- clean up the retired team login and proposal key (nothing secret stays behind)
rm -f /etc/nginx/drvo-intel.htpasswd
rm -rf /etc/drvo-intel
find "$stage/site" -type d -exec chmod 0755 {} + ; find "$stage/site" -type f -exec chmod 0644 {} +
rel="$ROOT/releases/$sha-$(date -u +%Y%m%dT%H%M%SZ)"
mv "$stage/site" "$rel"
prev=$(readlink -f "$ROOT/current" 2>/dev/null || true)
ln -sfn "$rel" "$ROOT/current.new" && mv -Tf "$ROOT/current.new" "$ROOT/current"

if [[ ! -f "$SNIP" ]] || ! grep -q 'drvo-intel/current' "$SNIP" || grep -q 'auth_basic' "$SNIP"; then
  install -d -m 0755 /etc/nginx/snippets
  cat > "$SNIP" <<'NGX'
# DRVO Software Intelligence explorer (static). Managed by drvo-infrastructure ops/drvo-intel-publish.sh
location = /intel { return 301 /intel/; }
location ^~ /intel/ {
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
code=$(curl -s -o /dev/null -m 20 -w '%{http_code}' --resolve erp.drvotech.com:443:127.0.0.1 "$URL" || true)
data=$(curl -s -o /dev/null -m 20 -w '%{http_code}' --resolve erp.drvotech.com:443:127.0.0.1 "${URL}data/graph.json" || true)
pv=404; [[ -d "$ROOT/current/data/proposals" ]] && pv=$(curl -s -o /dev/null -m 20 -w '%{http_code}' --resolve erp.drvotech.com:443:127.0.0.1 "${URL}data/proposals/index.json" || true)
inst=$(curl -s -o /dev/null -m 20 -w '%{http_code}' --resolve erp.drvotech.com:443:127.0.0.1 "${URL}data/installed.json" || true)
odoo=$(curl -s -o /dev/null -m 20 -w '%{http_code}' --resolve erp.drvotech.com:443:127.0.0.1 "https://erp.drvotech.com/web/login" || true)
if [[ "$code" != 200 || "$data" != 200 || "$inst" == 200 || ( -d "$ROOT/current/data/proposals" && "$pv" != 200 ) ]]; then
  echo "INTEL_HEALTH_FAILED page=$code data=$data preview=$pv installed_json=$inst"
  if [[ -n "$prev" && -d "$prev" ]]; then ln -sfn "$prev" "$ROOT/current.new" && mv -Tf "$ROOT/current.new" "$ROOT/current"; echo INTEL_ROLLED_BACK; fi
  exit 1
fi
# keep current + one previous release (only this adapter's own release folders)
mapfile -t olds < <(find "$ROOT/releases" -mindepth 1 -maxdepth 1 -type d -name '[0-9a-f]*-*T*Z' -printf '%T@ %p\n' | sort -nr | awk 'NR>2{print $2}')
for d in "${olds[@]}"; do [[ "$d" != "$(readlink -f "$ROOT/current")" ]] && rm -rf -- "$d"; done
echo "INTEL_PUBLISHED url=$URL sha=${sha:0:8} page=$code data=$data preview=$pv installed_json=$inst odoo_login=$odoo size=$(du -sm "$rel" | cut -f1)MB"
