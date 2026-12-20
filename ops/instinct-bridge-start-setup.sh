#!/usr/bin/env bash
# Fixed temporary portal on the existing HTTPS virtual host. Public source contains only a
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
portal_sha=afb2d33cca6f3d2141eec144c6a92bfd7eb862f9ffcdbdc306049ac2e7f7a924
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
route_verified=false
https_run=/run/drvo-instinct-https
[[ ! -e "$https_run" && ! -L "$https_run" ]] || { echo SETUP_EXISTING_HTTPS_ROUTE_REVIEW_REQUIRED; exit 1; }
install -d -m 0700 -o root -g root "$https_run"
cleanup(){
 if [[ "$route_verified" == true ]];then
   if python3 "$https_run/route.py" remove; then systemctl stop drvo-instinct-https-cleanup.timer >/dev/null 2>&1 || true; rm -f "$https_run/route.py" "$https_run/target" "$https_run/cleanup.sh"; rmdir "$https_run" || true; fi
 else
   rm -f "$https_run/route.py"; rmdir "$https_run" || true
 fi
 if [[ "$started" == true ]];then systemctl stop "$unit" >/dev/null 2>&1 || true;fi
 if [[ -d "$run" && ! -L "$run" ]];then rm -rf -- "$run";fi
 if [[ -d "$bin_dir" && ! -L "$bin_dir" ]];then rm -rf -- "$bin_dir";fi
 rmdir "$state" 2>/dev/null || true
}
trap cleanup EXIT
timeout 30s runuser -u "$user" -- curl -fsSL --retry 1 --max-time 25 'https://raw.githubusercontent.com/tarek-saad-dev/drvo-infrastructure/main/projects/instinct-bridge/setup/portal.cjs' -o "$run/portal.cjs"
printf '%s  %s\n' "$portal_sha" "$run/portal.cjs" | sha256sum -c --status
node --check "$run/portal.cjs"

# Root-owned route helper, exact content verified before execution.
route_sha=2d89dc2129dd149ad23acb58b3fea56fc74736e4b93896eae5239cbf61211b10
curl -fsSL --max-time 25 'https://raw.githubusercontent.com/tarek-saad-dev/drvo-infrastructure/main/projects/instinct-bridge/setup/route.py' -o "$https_run/route.py"
printf '%s  %s\n' "$route_sha" "$https_run/route.py" | sha256sum -c --status
route_verified=true
# Automatic removal independently of the SSH connection and Node process.
cat > "$https_run/cleanup.sh" <<'CLEAN'
#!/bin/bash
set -eu
d=/run/drvo-instinct-https
python3 "$d/route.py" remove
rm -f "$d/route.py" "$d/target" "$d/cleanup.sh"
rmdir "$d"
CLEAN
chmod 0700 "$https_run/cleanup.sh"
systemd-run --quiet --unit=drvo-instinct-https-cleanup --on-active=25m /bin/bash "$https_run/cleanup.sh"
node_bin=$(command -v node)
systemd-run --quiet --unit=drvo-instinct-setup --property="User=$user" --property="Group=$user" \
 --property=RuntimeDirectory=drvo-instinct-setup --property=RuntimeDirectoryMode=0700 \
 --property=RuntimeMaxSec=1500 --property=NoNewPrivileges=yes --property=KillMode=control-group \
 --property=PrivateTmp=yes --property=WorkingDirectory="$run" \
 --setenv="SETUP_TOKEN_HASH=$digest" --setenv="SETUP_BASE_PATH=/_drvo-instinct-setup/" --setenv="HOME=$run" \
 "$node_bin" "$run/portal.cjs"
started=true
for _ in $(seq 1 10); do
 if curl -fsS --max-time 2 http://127.0.0.1:18439/ 2>/dev/null | grep -q 'DRVO |'; then break; fi
 sleep 1
done
curl -fsS --max-time 3 http://127.0.0.1:18439/ | grep -q 'DRVO |'
python3 "$https_run/route.py" add
url=https://agents.drvotech.com/_drvo-instinct-setup/
verified=false
for _ in $(seq 1 12); do
  if curl -fsS --max-time 5 --resolve agents.drvotech.com:443:127.0.0.1 "$url" 2>/dev/null | grep -q 'DRVO |';then verified=true;break;fi
  sleep 2
done
[[ "$verified" == true ]] || { echo 'SETUP_LOCAL_HTTPS_UNVERIFIED'; exit 1; }
trap - EXIT
printf 'SETUP_PUBLIC_URL=%s\n' "$url"
echo 'SETUP_LOCAL_HTTPS_READY_TOKEN_NOT_LOGGED_EXPIRES_25_MIN'
