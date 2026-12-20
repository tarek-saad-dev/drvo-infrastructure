#!/usr/bin/env bash
# Stage one exact reviewed prototype. No application activation, no network listener,
# no database, no changes to existing services, no authentication/session data.
set -Eeuo pipefail
set +x
umask 077
cd /
(( EUID == 0 && $# == 0 )) || exit 1
root=/opt/drvo-instinct-bridge
user=drvo-instinct
sha=5a33d8aa5f851aa8bc8dbad644e029960f0de93b
remote=https://github.com/tarek-saad-dev/drvo-infrastructure.git
exec 9>/run/lock/drvo-instinct-stage.lock
flock -n 9 || { echo 'BRIDGE_STAGE_LOCK_BUSY'; exit 1; }
# Mandatory resource and runtime checks precede every write.
df -Pk /opt | awk 'NR==2 {print "DISK_AVAILABLE_KIB_BEFORE="$4; if($4<524288) exit 1}'
awk '/^MemAvailable:/ {print "MEM_AVAILABLE_KIB="$2; if($2<524288) exit 1}' /proc/meminfo
export PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin
command -v node >/dev/null && command -v npm >/dev/null && command -v git >/dev/null
node -e 'if(Number(process.versions.node.split(".")[0])<22)process.exit(1)'
node --version
# Refuse any unexpected existing project, account or active unit.
[[ ! -e "$root" && ! -L "$root" ]] || { echo 'BRIDGE_PROJECT_ALREADY_PRESENT_REVIEW_REQUIRED'; exit 1; }
if getent passwd "$user" >/dev/null; then echo 'BRIDGE_USER_ALREADY_PRESENT_REVIEW_REQUIRED'; exit 1; fi
if getent group "$user" >/dev/null; then echo 'BRIDGE_GROUP_ALREADY_PRESENT_REVIEW_REQUIRED'; exit 1; fi
if [[ "$(systemctl show drvo-instinct-bridge.service -p LoadState --value)" != not-found ]]; then echo 'BRIDGE_UNIT_ALREADY_PRESENT'; exit 1; fi
# Fresh unprivileged system identity, no supplemental groups, no shell, no credentials.
useradd --system --user-group --no-create-home --home-dir "$root" --shell /usr/sbin/nologin "$user"
install -d -m 0750 -o root -g "$user" "$root"
stage=$(mktemp -d "$root/.candidate.XXXXXXXX")
chown "$user:$user" "$stage"
cleanup(){
  if [[ -n "${stage:-}" && "$stage" == "$root"/.candidate.* && -d "$stage" && ! -L "$stage" ]]; then
    rm -rf -- "$stage"
  fi
  if [[ ! -e "$root/release" && -d "$root" && ! -L "$root" ]]; then
    if rmdir -- "$root" && ! pgrep -u "$user" >/dev/null; then userdel "$user" || true; fi
  fi
}
trap cleanup EXIT
runuser -u "$user" -- env HOME="$stage" GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 git -C "$stage" init -q src
timeout 90s runuser -u "$user" -- env HOME="$stage" GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 git -C "$stage/src" fetch -q --depth=1 --no-tags "$remote" "$sha"
[[ "$(runuser -u "$user" -- git -C "$stage/src" rev-parse FETCH_HEAD)" == "$sha" ]]
runuser -u "$user" -- mkdir "$stage/app"
runuser -u "$user" -- bash -c 'set -euo pipefail; git -C "$1/src" archive "$2:projects/instinct-bridge" | tar -xf - -C "$1/app"' _ "$stage" "$sha"
# Build only as the isolated user with task-scoped cache, no npm lifecycle scripts.
timeout 150s runuser -u "$user" -- env HOME="$stage" npm_config_cache="$stage/npm-cache" npm_config_audit=false npm_config_fund=false npm --prefix "$stage/app" ci --ignore-scripts
runuser -u "$user" -- env HOME="$stage" npm_config_cache="$stage/npm-cache" npm --prefix "$stage/app" test
runuser -u "$user" -- node --check "$stage/app/bridge.cjs"
runuser -u "$user" -- bash -c 'cd "$1/app"; node -e "require(\"teleproto\");import(\"@whiskeysockets/baileys\").then(x=>{if(typeof x.default!==\"function\")process.exit(1)})"' _ "$stage"
# Release is immutable to runtime user; no process has been started.
chown -R --no-dereference root:"$user" "$stage/app"
chmod -R g+rX,o-rwx "$stage/app"
printf '%s\n' "$sha" > "$stage/app/.release-sha"
chmod 0640 "$stage/app/.release-sha"
chown root:"$user" "$stage/app/.release-sha"
mv -- "$stage/app" "$root/release"
du -sk "$root/release" | awk '{print "BRIDGE_RELEASE_KIB="$1}'
cleanup
stage=
df -Pk /opt | awk 'NR==2 {print "DISK_AVAILABLE_KIB_AFTER="$4}'
echo "BRIDGE_STAGED_SHA=$sha"
echo 'BRIDGE_STAGE_COMPLETE_NO_SERVICE_ACTIVATION'
