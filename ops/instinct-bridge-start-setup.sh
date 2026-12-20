#!/usr/bin/env bash
# Fixed temporary portal and quick tunnel. Public source contains only a
# SHA-256 digest of a high-entropy single-use token, never the token.
set -Eeuo pipefail
set +x
umask 077
cd /
(( EUID == 0 && $# == 0 )) || exit 1
export PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin
root=/opt/drvo-instinct-bridge
state=/var/lib/drvo-instinct-bridge
run=/run/drvo-instinct-setup
bin_dir="$root/.setup-bin"
user=drvo-instinct
unit=drvo-instinct-setup.service
digest=26adf1d9b94e8166c029c6b100f014a04db16adb1b1e0fd34b2a9e5adf97aac1
portal_sha=2c882fb95c42f8fe8272422a33b6fe5e144cb28b3039730a9c2eb16b931aca5e
# Prior portal has never accepted a user until a verified URL is delivered.
# Report narrowly-scoped service errors, with URLs, UUIDs and network addresses redacted.
diagnose(){
  journalctl -u "$unit" -n 35 --no-pager -o cat 2>/dev/null |
  sed -E 's#https?://[^[:space:]]+#[url]#g; s/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/[id]/g; s/([0-9]{1,3}\.){3}[0-9]{1,3}/[ip]/g' |
  grep -Ei 'error|failed|unknown flag|unrecognized|not found|denied|exit|exception|stopped|cannot|ready|timeout|invalid|EADDR|ENOENT|EACCES|SyntaxError|TypeError' | tail -15 || true
}
exec 9>/run/lock/drvo-instinct-stage.lock
flock -n 9 || exit 1
diagnose
[[ "$(cat "$root/release/.release-sha")" == 5a33d8aa5f851aa8bc8dbad644e029960f0de93b ]]
[[ "$(stat -c %U "$root/release")" == root ]]
getent passwd "$user" >/dev/null
load=$(systemctl show "$unit" -p LoadState --value || true)
active=$(systemctl show "$unit" -p ActiveState --value || true)
transient=$(systemctl show "$unit" -p Transient --value || true)
printf 'SETUP_PREFLIGHT_UNIT_LOAD=%s ACTIVE=%s TRANSIENT=%s\n' "$load" "$active" "$transient"
if [[ "$load" != not-found ]];then
 if [[ "$transient" == yes && "$active" == failed ]];then
   systemctl reset-failed "$unit"
 else
   echo 'SETUP_EXISTING_UNIT_REVIEW_REQUIRED';exit 1
 fi
fi
if pgrep -u "$user" >/dev/null;then echo 'SETUP_USER_PROCESS_PRESENT';exit 1;fi
# Only stale directories from the failed setup can be removed; never erase session data.
if [[ -d "$state" && ! -L "$state" ]];then
  rmdir -- "$state" 2>/dev/null || { echo 'SETUP_STATE_EXISTS_REVIEW_REQUIRED';exit 1; }
fi
[[ ! -e "$state" && ! -L "$state" ]] || { echo 'SETUP_STATE_UNEXPECTED';exit 1; }
for stale in "$run" "$bin_dir";do
  if [[ -d "$stale" && ! -L "$stale" && "$(stat -c %U "$stale")" == "$user" ]];then
    rm -rf -- "$stale"
  fi
  [[ ! -e "$stale" && ! -L "$stale" ]] || { echo 'SETUP_TEMP_DIRECTORY_REVIEW_REQUIRED';exit 1; }
done
if ss -H -ltn 'sport = :18439' | grep -q .; then echo 'SETUP_PORT_IN_USE'; exit 1; fi
df -Pk /run | awk 'NR==2 {if($4<131072)exit 1}'
awk '/^MemAvailable:/ {if($2<524288)exit 1}' /proc/meminfo
install -d -m 0700 -o "$user" -g "$user" "$run" "$state"
started=false
cleanup(){
 if [[ "$started" == true ]];then systemctl stop "$unit" >/dev/null 2>&1 || true;fi
 if [[ -d "$run" && ! -L "$run" ]];then rm -rf -- "$run";fi
 if [[ -d "$bin_dir" && ! -L "$bin_dir" ]];then rm -rf -- "$bin_dir";fi
 rmdir "$state" 2>/dev/null || true
}
trap cleanup EXIT
timeout 30s runuser -u "$user" -- curl -fsSL --retry 1 --max-time 25 'https://raw.githubusercontent.com/tarek-saad-dev/drvo-infrastructure/main/projects/instinct-bridge/setup/portal.cjs' -o "$run/portal.cjs"
printf '%s  %s\n' "$portal_sha" "$run/portal.cjs" | sha256sum -c --status
node --check "$run/portal.cjs"
# Reuse the system binary when present. Otherwise use a verified, disposable vendor binary.
cf=$(command -v cloudflared || true)
temporary_cf=false
if [[ -z "$cf" ]];then
 case "$(uname -m)" in
  x86_64) arch=amd64; cf_sha=758796d8fdea3c095a6899865e50a7a80b99d12d63a6e0e881ac14dcb1da51c2;;
  aarch64) arch=arm64; cf_sha=4dcab96c353485a9b7f3919c2762f2875560553469460c821a696b6f16e2d947;;
  *) echo 'UNSUPPORTED_TUNNEL_ARCH'; exit 1;;
 esac
 if findmnt -no OPTIONS --target "$root" | tr "," "\n" | grep -qx noexec; then echo "SETUP_PROJECT_NOEXEC"; exit 1; fi
 install -d -m 0700 -o "$user" -g "$user" "$bin_dir"
 cf="$bin_dir/cloudflared"
 temporary_cf=true
 timeout 60s runuser -u "$user" -- curl -fsSL --retry 1 --max-time 50 "https://github.com/cloudflare/cloudflared/releases/download/2026.12.2/cloudflared-linux-$arch" -o "$cf"
 printf '%s  %s\n' "$cf_sha" "$cf" | sha256sum -c --status
 chmod 0700 "$cf"
 runuser -u "$user" -- "$cf" --version >/dev/null
fi
node_bin=$(command -v node)
# Both processes share one transient unit and are stopped by the time limit or portal exit.
systemd-run --quiet --unit=drvo-instinct-setup --property="User=$user" --property="Group=$user" \
 --property=RuntimeDirectory=drvo-instinct-setup --property=RuntimeDirectoryMode=0700 \
 --property=RuntimeMaxSec=1500 --property=NoNewPrivileges=yes --property=KillMode=control-group \
 --property=PrivateTmp=yes --property=WorkingDirectory="$run" \
 --setenv="SETUP_TOKEN_HASH=$digest" --setenv="HOME=$run" \
 /bin/bash -c 'set -eu; "$1" "$2/portal.cjs" & p=$!; "$3" tunnel --no-autoupdate --protocol http2 --url http://127.0.0.1:18439 & c=$!; cleanup(){ kill "$p" "$c" 2>/dev/null || true; if [[ "$4" == true ]];then rm -f -- "$3";fi; }; trap cleanup EXIT; trap "exit 0" TERM INT; wait -n "$p" "$c"' _ "$node_bin" "$run" "$cf" "$temporary_cf"
started=true
url=
for _ in $(seq 1 18); do
 systemctl is-active --quiet "$unit" || { echo 'SETUP_UNIT_STOPPED'; diagnose; exit 1; }
 url=$(journalctl -u "$unit" -n 80 --no-pager -o cat | grep -Eo 'https://[a-z0-9-]+\.trycloudflare\.com' | tail -1 || true)
 if [[ -n "$url" ]] && curl -fsS --max-time 5 http://127.0.0.1:18439/ | grep -q 'DRVO |' && journalctl -u "$unit" -n 100 --no-pager -o cat | grep -qi "registered tunnel connection"; then break; fi
 url=
 sleep 3
done
[[ -n "$url" ]] || { echo 'SETUP_TUNNEL_UNVERIFIED'; diagnose; exit 1; }
trap - EXIT
printf 'SETUP_PUBLIC_URL=%s\n' "$url"
echo 'SETUP_LOCAL_PORTAL_READY_TUNNEL_REGISTERED_TOKEN_NOT_LOGGED_EXPIRES_25_MIN'
