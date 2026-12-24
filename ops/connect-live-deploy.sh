#!/usr/bin/env bash
# Deploy or update DRVO Connect live multi-tenant service on Hostinger VPS.
# Completely isolated from drvo-instinct-bridge.service and drvo-connect-preview.service.
set -Eeuo pipefail
set +x
umask 077
export PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin
(( EUID == 0 && $# == 1 ))
sha=$1
[[ "$sha" =~ ^[a-f0-9]{40}$ ]]

root=/opt/drvo-connect-live
state_base=/var/lib/drvo-connect-live
cfg_dir=/etc/drvo-connect-live
unit=/etc/systemd/system/drvo-connect-live.service
service=drvo-connect-live.service
user=drvo-connect-live
port=18443

exec 9>/run/lock/drvo-connect-live.lock
flock -n 9

systemctl is-active --quiet nginx
systemctl is-active --quiet drvo-instinct-bridge.service

nodebin=$(readlink -f "$(command -v node)")
[[ "$nodebin" == /usr/bin/node || "$nodebin" == /usr/local/bin/node ]]
"$nodebin" -e "require('node:sqlite');if(Number(process.versions.node.split('.')[0])<22)process.exit(1)"

df -Pk /opt | awk 'NR==2 {print "DISK_AVAILABLE_KIB_BEFORE="$4;if($4<524288)exit 1}'
awk '/^MemAvailable:/ {print "MEM_AVAILABLE_KIB="$2;if($2<393288)exit 1}' /proc/meminfo

if ! getent passwd "$user" >/dev/null; then
  useradd --system --user-group --home-dir "$state_base" --shell /usr/sbin/nologin "$user"
fi

install -d -m 0700 -o "$user" -g "$user" "$state_base" "$state_base/control" "$state_base/state" "$state_base/routing"
install -d -m 0755 -o root -g root "$cfg_dir"

if [[ ! -f "$cfg_dir/master-key" ]]; then
  "$nodebin" -e 'const fs=require("node:fs"),c=require("node:crypto");fs.writeFileSync(process.argv[1],c.randomBytes(32),{mode:0o600,flag:"wx"})' "$cfg_dir/master-key"
  chown "$user:$user" "$cfg_dir/master-key"
  chmod 0600 "$cfg_dir/master-key"
fi

if [[ ! -f "$cfg_dir/approvals.json" ]]; then
  printf '{"version":1,"approvals":[]}\n' > "$cfg_dir/approvals.json"
  chown root:root "$cfg_dir/approvals.json"
  chmod 0644 "$cfg_dir/approvals.json"
fi

stage=$(mktemp -d /opt/.drvo-connect-live-stage.XXXXXXXX)
cleanup() {
  local rc=$?
  trap - EXIT
  if [[ -d "$stage" && ! -L "$stage" && "$stage" == /opt/.drvo-connect-live-stage.* ]]; then
    rm -rf -- "$stage"
  fi
  exit "$rc"
}
trap cleanup EXIT

chown "$user:$user" "$stage"
runuser -u "$user" -- env HOME="$stage" GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 git -C "$stage" init -q src
timeout 90s runuser -u "$user" -- env HOME="$stage" GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 git -C "$stage/src" fetch -q --depth=1 --no-tags https://github.com/tarek-saad-dev/drvo-infrastructure.git "$sha"
[[ "$(runuser -u "$user" -- git -C "$stage/src" rev-parse FETCH_HEAD)" == "$sha" ]]

install -d -m 0755 "$stage/release" "$stage/release/connect-saas" "$stage/release/instinct-bridge" "$stage/release/instinct-bridge/setup"

for file in app.cjs authorized-bridge.cjs isolated-worker.cjs live-server.cjs paired-workspace.cjs pairing.cjs pilot-runtime.cjs preview-test.cjs provider-authorization.cjs relay.cjs sdk-vault-check.cjs session-vault.cjs worker-boundary.cjs worker-service.cjs workspace-lifecycle.cjs; do
  runuser -u "$user" -- git -C "$stage/src" show "$sha:projects/connect-saas/$file" > "$stage/release/connect-saas/$file"
done

for file in relay.cjs number-routing.cjs media.cjs messenger.cjs messenger-intake.cjs voice.cjs package.json package-lock.json; do
  runuser -u "$user" -- git -C "$stage/src" show "$sha:projects/instinct-bridge/$file" > "$stage/release/instinct-bridge/$file"
done
runuser -u "$user" -- git -C "$stage/src" show "$sha:projects/instinct-bridge/setup/portal.cjs" > "$stage/release/instinct-bridge/setup/portal.cjs"
runuser -u "$user" -- git -C "$stage/src" show "$sha:ops/connect-live-route.py" > "$stage/release/route.py"

chmod 0644 "$stage"/release/connect-saas/*.cjs "$stage"/release/instinct-bridge/*.cjs "$stage"/release/instinct-bridge/setup/*.cjs "$stage/release/instinct-bridge/package.json" "$stage/release/instinct-bridge/package-lock.json"
chmod 0600 "$stage/release/route.py"

chown -R "$user:$user" "$stage/release/instinct-bridge"
timeout 180s runuser -u "$user" -- env HOME="$stage" npm --prefix "$stage/release/instinct-bridge" ci --omit=dev --ignore-scripts --no-audit --no-fund >/dev/null
chown -R root:root "$stage/release"
chmod -R a+rX "$stage/release/instinct-bridge/node_modules"
chmod 0600 "$stage/release/route.py"

runuser -u "$user" -- "$nodebin" --check "$stage/release/connect-saas/live-server.cjs"
runuser -u "$user" -- "$nodebin" "$stage/release/connect-saas/sdk-vault-check.cjs"

install -d -m 0755 "$root"
install -d -m 0700 -o root -g root "$root/.route"
if systemctl is-active --quiet "$service"; then
  systemctl stop "$service"
fi

rm -rf -- "$root/connect-saas" "$root/instinct-bridge" "$root/route.py"
mv "$stage/release/connect-saas" "$root/connect-saas"
mv "$stage/release/instinct-bridge" "$root/instinct-bridge"
mv "$stage/release/route.py" "$root/route.py"
printf '%s\n' "$sha" > "$root/.release-sha"

cat > "$unit" <<UNIT
[Unit]
Description=DRVO Connect live multi-tenant bridge service
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$user
Group=$user
WorkingDirectory=$root
Environment=CONNECT_CONTROL_DIR=$state_base/control
Environment=CONNECT_STATE_ROOT=$state_base/state
Environment=CONNECT_ROUTING_DIR=$state_base/routing
Environment=CONNECT_ORIGIN=https://agents.drvotech.com
Environment=CONNECT_BASE_PATH=/connect
Environment=CONNECT_APPROVAL_FILE=$cfg_dir/approvals.json
Environment=CONNECT_APPROVAL_UID=0
Environment=CONNECT_MASTER_KEY_FILE=$cfg_dir/master-key
Environment=CONNECT_HOST=127.0.0.1
Environment=CONNECT_PORT=$port
ExecStart=$nodebin $root/connect-saas/live-server.cjs
UMask=0077
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ProtectHome=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
ReadWritePaths=$state_base
ReadOnlyPaths=$cfg_dir $root
InaccessiblePaths=-/var/lib/drvo-instinct-bridge -/var/lib/drvo-connect-preview
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX
MemoryMax=768M
TasksMax=128
CPUQuota=80%
LimitCORE=0
TimeoutStopSec=25s
Restart=on-failure
RestartSec=5s

[Install]
WantedBy=multi-user.target
UNIT

chmod 0644 "$unit"
systemd-analyze verify "$unit"
systemctl daemon-reload
systemctl enable "$service" >/dev/null 2>&1
systemctl start "$service"

for _ in $(seq 1 15); do
  if curl -fsS --max-time 3 "http://127.0.0.1:$port/connect/" | grep -q 'DRVO Connect'; then break; fi
  sleep 1
done
systemctl is-active --quiet "$service"
curl -fsS --max-time 5 "http://127.0.0.1:$port/connect/" | grep -q 'DRVO Connect'

python3 "$root/route.py" add

verified=false
for _ in $(seq 1 10); do
  if curl -fsS --max-time 5 https://agents.drvotech.com/connect/ 2>/dev/null | grep -q 'DRVO Connect'; then
    verified=true
    break
  fi
  sleep 2
done
[[ "$verified" == true ]] || { echo CONNECT_LIVE_EXTERNAL_TLS_NOT_READY; exit 1; }

systemctl is-active --quiet drvo-instinct-bridge.service
df -Pk /opt | awk 'NR==2 {print "DISK_AVAILABLE_KIB_AFTER="$4}'
echo "CONNECT_LIVE_READY_SHA=$sha"
