#!/usr/bin/env bash
# Fixed production activation; no account contents or message payloads in CI.
set -Eeuo pipefail
set +x
umask 077
cd /
(( EUID == 0 && $# == 0 ))
export PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin
root=/opt/drvo-instinct-bridge
release="$root/release"
state=/var/lib/drvo-instinct-bridge
user=drvo-instinct
service=drvo-instinct-bridge.service
unit="/etc/systemd/system/$service"
sha=5a33d8aa5f851aa8bc8dbad644e029960f0de93b
exec 9>/run/lock/drvo-instinct-stage.lock
flock -n 9
[[ "$(cat "$release/.release-sha")" == "$sha" && "$(stat -c %U "$release")" == root ]]
getent passwd "$user" >/dev/null
df -Pk /opt | awk 'NR==2 {print "DISK_AVAILABLE_KIB_BEFORE="$4; if($4<524288)exit 1}'
awk '/^MemAvailable:/ {print "MEM_AVAILABLE_KIB="$2; if($2<524288)exit 1}' /proc/meminfo
[[ -d "$state" && ! -L "$state" && "$(stat -c %U "$state")" == "$user" && "$(stat -c %a "$state")" == 700 ]] || { echo BRIDGE_SETUP_STATE_MISSING;exit 1; }
# Parse only expected fields. Never source the user-owned env or print its contents.
runuser -u "$user" -- python3 - "$state" <<'PY'
import pathlib,sys,os,re,json,stat
p=pathlib.Path(sys.argv[1])
try:
 for name in ('setup-complete','telegram.session','bridge.env','whatsapp/creds.json'):
  q=p/name
  assert q.is_file() and not q.is_symlink() and q.stat().st_uid==os.getuid()
  assert stat.S_IMODE(q.stat().st_mode)&0o077==0 and q.stat().st_size>0
 assert (p/'setup-complete').read_text()=='ready\n'
 assert (p/'whatsapp').is_dir() and not (p/'whatsapp').is_symlink()
 assert json.loads((p/'whatsapp/creds.json').read_text()).get('registered') is True
 lines=(p/'bridge.env').read_text().splitlines()
 assert len(lines)==5
 e=dict(x.split('=',1) for x in lines)
 assert set(e)=={'WA_OWNER_NUMBER','WA_BOT_NUMBER','TG_API_ID','TG_API_HASH','STATE_DIR'}
 assert e['WA_OWNER_NUMBER']!=e['WA_BOT_NUMBER']
 assert all(re.fullmatch(r'[1-9][0-9]{7,14}',e[k]) for k in ('WA_OWNER_NUMBER','WA_BOT_NUMBER'))
 assert re.fullmatch(r'[1-9][0-9]{0,9}',e['TG_API_ID']) and int(e['TG_API_ID'])<=2147483647
 assert re.fullmatch(r'[a-fA-F0-9]{32}',e['TG_API_HASH'])
 assert e['STATE_DIR']==str(p)
except Exception:
 print('BRIDGE_SETUP_STATE_INCOMPLETE');sys.exit(1)
print('BRIDGE_BOTH_ACCOUNT_SESSIONS_VERIFIED')
PY
# Stop only our prior temporary setup unit; preserve auth state.
setup=drvo-instinct-setup.service
if systemctl is-active --quiet "$setup";then
 [[ "$(systemctl show "$setup" -p Transient --value)" == yes ]]
 [[ "$(systemctl show "$setup" -p User --value)" == "$user" ]]
 systemctl stop "$setup"
fi
# Close the one-task HTTPS route immediately, using its exact verified helper.
https_run=/run/drvo-instinct-https
if [[ -d "$https_run" && ! -L "$https_run" && "$(stat -c %U "$https_run")" == root ]];then
 [[ -f "$https_run/route.py" && ! -L "$https_run/route.py" && "$(stat -c %U "$https_run/route.py")" == root ]]
 printf '%s  %s\n' '2d89dc2129dd149ad23acb58b3fea56fc74736e4b93896eae5239cbf61211b10' "$https_run/route.py" | sha256sum -c --status
 systemctl stop drvo-instinct-https-cleanup.timer >/dev/null 2>&1 || true
 python3 "$https_run/route.py" remove
 rm -f -- "$https_run/route.py" "$https_run/target" "$https_run/cleanup.sh"
 rmdir "$https_run"
fi
# No replacement or modification of a pre-existing persistent service.
[[ ! -e "$unit" && ! -L "$unit" && "$(systemctl show "$service" -p LoadState --value)" == not-found ]] || { echo BRIDGE_EXISTING_UNIT_REVIEW_REQUIRED;exit 1; }
if pgrep -u "$user" >/dev/null;then echo BRIDGE_UNEXPECTED_USER_PROCESS;exit 1;fi
node_bin=$(command -v node)
[[ "$node_bin" =~ ^/usr/(local/)?bin/node$ ]]
runuser -u "$user" -- node --check "$release/bridge.cjs"
runuser -u "$user" -- node --test "$release/relay.test.cjs"
# Runtime secrets stay in the private state directory; service has no inbound ports.
cat > "$unit" <<UNIT
[Unit]
Description=DRVO private Instinct message bridge
Wants=network-online.target
After=network-online.target
StartLimitIntervalSec=300
StartLimitBurst=3
[Service]
Type=simple
User=$user
Group=$user
WorkingDirectory=$release
EnvironmentFile=$state/bridge.env
Environment=HOME=$state
ExecStart=$node_bin $release/bridge.cjs
Restart=on-failure
RestartSec=10
TimeoutStopSec=20
UMask=0077
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ProtectHome=yes
ReadWritePaths=$state
[Install]
WantedBy=multi-user.target
UNIT
chmod 0644 "$unit"
cleanup(){
 systemctl stop "$service" >/dev/null 2>&1 || true
 systemctl disable "$service" >/dev/null 2>&1 || true
 rm -f -- "$unit"
 systemctl daemon-reload
 echo 'BRIDGE_ACTIVATION_ROLLED_BACK_SESSIONS_PRESERVED'
}
trap cleanup EXIT
systemd-analyze verify "$unit" >/dev/null 2>&1 || { echo BRIDGE_UNIT_VERIFY_FAILED;exit 1; }
systemctl daemon-reload
systemctl start "$service"
ready=false
for i in $(seq 1 25);do
 if systemctl is-active --quiet "$service";then
  inv=$(systemctl show "$service" -p InvocationID --value)
  if [[ "$inv" =~ ^[0-9a-f]{32}$ ]] && journalctl "_SYSTEMD_INVOCATION_ID=$inv" --no-pager -o cat | grep -Fx '[bridge] ready' >/dev/null;then ready=true;break;fi
 fi
 sleep 2
done
if [[ "$ready" != true ]];then
 journalctl -u "$service" -n 30 --no-pager -o cat | grep -Ex '\[bridge\] (startup-failed; check private settings and setup|wrong-whatsapp-account|whatsapp-connection-failed|whatsapp-disconnected|session-save-failed|ready)' || true
 echo BRIDGE_RUNTIME_NOT_READY
 exit 1
fi
sleep 3
systemctl is-active --quiet "$service"
systemctl enable "$service" >/dev/null 2>&1
systemctl is-enabled --quiet "$service"
trap - EXIT
printf 'BRIDGE_ACTIVE_SHA=%s\n' "$sha"
echo BRIDGE_TELEGRAM_AND_WHATSAPP_CONNECTED
echo BRIDGE_ACTIVE_AND_ENABLED
df -Pk /opt | awk 'NR==2 {print "DISK_AVAILABLE_KIB_AFTER="$4}'
