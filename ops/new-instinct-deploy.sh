#!/usr/bin/env bash
# Deploys the new-instinct containers. Runs as root through the existing drvo-automation gateway.
# stdin: "<40-char sha> <domain or ->" on the first line, then a gzip tar with deploy/ and images.tar.
# Images are built on the CI runner, so nothing is compiled or installed on this host.
# Touches only: containers and images named new-instinct-*, /opt/new-instinct, /etc/new-instinct,
# /var/lib/new-instinct, the new-instinct user, and one nginx site for the given domain.
set -Eeuo pipefail
set +x
umask 077
cd /
(( EUID == 0 && $# == 0 )) || exit 1
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
IFS=' ' read -r sha domain
[[ "$sha" =~ ^[0-9a-f]{40}$ ]] || { echo NEW_INSTINCT_INVALID_SHA; exit 1; }
[[ "$domain" == - || "$domain" =~ ^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}$ ]] || { echo NEW_INSTINCT_INVALID_DOMAIN; exit 1; }
root=/opt/new-instinct; etc=/etc/new-instinct; state=/var/lib/new-instinct; port=3510; uid=10001
exec 9>/run/lock/new-instinct-deploy.lock
flock -n 9 || { echo NEW_INSTINCT_LOCK_BUSY; exit 1; }

avail() { df -Pk /var/lib | awk 'NR==2 {print $4}'; }
echo "DISK_AVAILABLE_KIB_BEFORE=$(avail)"
if (( $(avail) <= 10485760 )); then
  # Make room from this project's own superseded release only. The running one stays and is the rollback.
  live=$(readlink "$root/current" 2>/dev/null || true); live=${live##*/}
  if [[ "$live" =~ ^[0-9a-f]{40}$ ]]; then
    for d in "$root"/releases/*/; do
      old=$(basename "$d")
      [[ "$old" =~ ^[0-9a-f]{40}$ && "$old" != "$live" ]] || continue
      # Without --force docker keeps any image a container still uses.
      docker image rm "new-instinct-agent:$old" "new-instinct-desktop:$old" "new-instinct-phone:$old" "new-instinct-worker-cli:$old" >/dev/null 2>&1 || true
      rm -rf -- "${root:?}/releases/$old"
      echo NEW_INSTINCT_SUPERSEDED_RELEASE_REMOVED
    done
  fi
  echo "DISK_AVAILABLE_KIB_AFTER_OWN_CLEANUP=$(avail)"
fi
(( $(avail) > 10485760 )) || { echo NEW_INSTINCT_LOW_DISK; exit 1; }
awk '/^MemAvailable:/ {print "MEM_AVAILABLE_KIB="$2; if($2<4194304) exit 1}' /proc/meminfo || { echo NEW_INSTINCT_LOW_MEMORY; exit 1; }
if ss -H -ltn "sport = :$port" | grep . >/dev/null && ! docker ps --format '{{.Names}}' | grep -q '^new-instinct-agent-1$'; then echo NEW_INSTINCT_PORT_CONFLICT; exit 1; fi
owner=$(getent passwd "$uid" | cut -d: -f1 || true)
[[ -z "$owner" || "$owner" == new-instinct ]] || { echo NEW_INSTINCT_UID_CONFLICT; exit 1; }
[[ -n "$owner" ]] || useradd --system --uid "$uid" --user-group --no-create-home --home-dir "$state" --shell /usr/sbin/nologin new-instinct

install -d -m 0755 "$root" "$root/releases"
stage=$(mktemp -d "$root/.stage.XXXXXXXX")
previous=$(readlink "$root/current" 2>/dev/null || true); previous=${previous##*/}
[[ "$previous" =~ ^[0-9a-f]{40}$ ]] || previous=
switched=false
up() { RELEASE=$1 docker compose --project-directory "$root/releases/$1" -f "$root/releases/$1/compose.yml" up -d --remove-orphans --pull never >/dev/null 2>&1; }
finish() {
  rc=$?; trap - EXIT
  rm -rf -- "$stage"
  if (( rc != 0 )) && [[ $switched == true ]]; then
    if [[ -n "$previous" && "$previous" != "$sha" ]]; then
      up "$previous" && ln -sfn "$root/releases/$previous" "$root/current" && echo "NEW_INSTINCT_ROLLED_BACK=$previous"
    else
      RELEASE=$sha docker compose -f "$root/releases/$sha/compose.yml" stop >/dev/null 2>&1 || true
      echo NEW_INSTINCT_STOPPED_NO_PREVIOUS
    fi
  fi
  exit "$rc"
}
trap finish EXIT

tar -xzf - -C "$stage" --no-same-owner --no-same-permissions
[[ -f "$stage/images.tar" && -f "$stage/deploy/compose.yml" ]]
# Images this project owns now, so replaced ones can be removed by id once the new ones pass.
owned() { docker image ls --no-trunc -q --filter "reference=new-instinct-*"; docker ps -a --no-trunc --filter label=com.docker.compose.project=new-instinct --format '{{.ID}}' | xargs -r docker inspect -f '{{.Image}}'; }
before=$(owned | sort -u)
docker load -q -i "$stage/images.tar" >/dev/null
for i in agent desktop phone; do docker image inspect "new-instinct-$i:$sha" >/dev/null; done
if [[ -f "$stage/deploy/Dockerfile.worker-cli" ]]; then docker image inspect "new-instinct-worker-cli:$sha" >/dev/null; fi
rm -f "$stage/images.tar"
rm -rf -- "${root:?}/releases/$sha"
mv "$stage/deploy" "$root/releases/$sha"
chmod -R u+rwX,go-w "$root/releases/$sha"
echo NEW_INSTINCT_IMAGES_LOADED

install -d -m 0700 "$etc"
bash "$root/releases/$sha/make-env.sh" "$etc"
install -d -m 0750 -o new-instinct -g new-instinct "$state" "$state/data" "$state/workspace" "$state/desk" "$state/phone" "$state/cli-auth"

switched=true
up "$sha"
RELEASE=$sha bash "$root/releases/$sha/smoke.sh"
ln -sfn "$root/releases/$sha" "$root/current"
echo "NEW_INSTINCT_RUNNING_SHA=$(docker exec new-instinct-agent-1 printenv INSTINCT_RELEASE)"

# Keep only this release, at the owner's request to save disk. While a deploy runs, the one it replaces
# is the rollback; it goes once the new one has passed. Older ones are rebuilt from their commit.
for d in "$root"/releases/*/; do
  old=$(basename "$d")
  [[ "$old" =~ ^[0-9a-f]{40}$ && "$old" != "$sha" ]] || continue
  rm -rf -- "${root:?}/releases/$old"
  docker image rm "new-instinct-agent:$old" "new-instinct-desktop:$old" "new-instinct-phone:$old" "new-instinct-worker-cli:$old" >/dev/null 2>&1 || true
done
# Untagged leftovers. Matched by this project's own entrypoints, so no other project's image is touched;
# docker refuses to remove one that is still in use.
for id in $before $(docker image ls --no-trunc -q --filter dangling=true); do
  [[ "$(docker image inspect -f '{{len .RepoTags}}' "$id" 2>/dev/null || echo 1)" == 0 ]] || continue
  case "$(docker image inspect -f '{{json .Config.Entrypoint}}' "$id")" in
    '["tini","-g","--","/opt/desktop/start.sh"]'|'["tini","-g","--","/opt/phone/start.sh"]'|'["/app/deploy/entrypoint.sh"]'|'["node","/app/worker-cli-daemon.mjs"]') docker image rm "$id" >/dev/null 2>&1 && echo NEW_INSTINCT_OLD_IMAGE_REMOVED || true ;;
  esac
done
switched=false

if [[ "$domain" != - ]]; then
  site=/etc/nginx/sites-available/new-instinct.conf; link=/etc/nginx/sites-enabled/new-instinct.conf
  grep -rlE "include +/etc/nginx/sites-enabled/" /etc/nginx/nginx.conf >/dev/null || { echo NEW_INSTINCT_NGINX_LAYOUT_UNKNOWN; exit 1; }
  if nginx -T 2>/dev/null | awk '/^# configuration file /{f=$4} /server_name/{print f, $0}' | grep -v 'new-instinct' | grep -F -- "$domain" >/dev/null; then echo NEW_INSTINCT_DOMAIN_IN_USE; exit 1; fi
  me=$(ip -4 route get 1.1.1.1 | grep -oP 'src \K\S+'); got=$(getent ahostsv4 "$domain" | awk 'NR==1{print $1}' || true)
  if [[ "$got" != "$me" ]]; then echo "NEW_INSTINCT_DNS_NOT_READY"; exit 0; fi
  if [[ ! -f "$site" ]]; then
    cat > "$site" <<EOF
map \$http_upgrade \$new_instinct_connection { default upgrade; '' close; }
server {
    listen 80;
    server_name $domain;
    client_max_body_size 1m;
    access_log off;
    location / {
        proxy_pass http://127.0.0.1:$port;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection \$new_instinct_connection;
        proxy_read_timeout 3600s;
        proxy_buffering off;
    }
}
EOF
    chmod 0644 "$site"; ln -s "$site" "$link"
    if ! nginx -t >/dev/null 2>&1; then rm -f "$link" "$site"; echo NEW_INSTINCT_NGINX_INVALID_REVERTED; exit 1; fi
    systemctl reload nginx
  fi
  if [[ ! -f "/etc/letsencrypt/live/$domain/fullchain.pem" ]] || ! grep -q ssl_certificate "$site"; then
    # Uses the ACME account already registered on this host; fails rather than registering a new one.
    certbot --nginx -n -d "$domain" --redirect >/dev/null 2>&1 || { echo NEW_INSTINCT_CERTIFICATE_FAILED; exit 1; }
    nginx -t >/dev/null 2>&1 && systemctl reload nginx
  fi
  curl -fsS --max-time 10 --resolve "$domain:443:127.0.0.1" "https://$domain/health" | grep '"ok":true' >/dev/null
  echo NEW_INSTINCT_HTTPS_VERIFIED
fi
echo "DISK_AVAILABLE_KIB_AFTER=$(avail)"
echo "NEW_INSTINCT_DEPLOY_COMPLETE sha=$sha"
