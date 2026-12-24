#!/usr/bin/env bash
# First install only. This is a simulation-only deployment. No provider credentials.
set -Eeuo pipefail
set +x
umask 077
export PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin
(( EUID == 0 && $# == 1 ))
sha=$1
[[ "$sha" =~ ^[a-f0-9]{40}$ ]]
root=/opt/drvo-connect-preview
state=/var/lib/drvo-connect-preview
unit=/etc/systemd/system/drvo-connect-preview.service
service=drvo-connect-preview.service
user=drvo-connect-preview
port=18442
exec 9>/run/lock/drvo-connect-preview.lock
flock -n 9
# No overwrite of an active install. Resume only a rolled-back empty preview.
[[ ! -e "$root" && ! -L "$root" && ! -L "$state" && ! -e "$unit" && ! -L "$unit" ]]
resume=false
if getent passwd "$user" >/dev/null;then
 [[ -d "$state" && "$(stat -c %U:%G:%a "$state")" == "$user:$user:700" ]]
 [[ "$(getent passwd "$user" | cut -d: -f6-7)" == "$state:/usr/sbin/nologin" ]]
 [[ "$(id -gn "$user")" == "$user" && "$(id -nG "$user")" == "$user" ]]
 [[ -f "$state/control.sqlite" && ! -L "$state/control.sqlite" && "$(stat -c %U:%G:%a "$state/control.sqlite")" == "$user:$user:600" ]]
 [[ "$(find "$state" -mindepth 1 -maxdepth 1 -printf '%f\n')" == control.sqlite ]]
 resume=true
else
 [[ ! -e "$state" ]]
 ! getent group "$user" >/dev/null
fi
! ss -H -ltn "sport = :$port" | grep -q .
! systemctl cat "$service" >/dev/null 2>&1
systemctl is-active --quiet nginx
systemctl is-active --quiet drvo-instinct-bridge.service
nodebin=$(command -v node)
nodebin=$(readlink -f "$nodebin")
[[ "$nodebin" == /usr/bin/node || "$nodebin" == /usr/local/bin/node ]]
"$nodebin" -e "require('node:sqlite');if(Number(process.versions.node.split('.')[0])<22)process.exit(1)"
if [[ "$resume" == true ]];then
 runuser -u "$user" -- "$nodebin" -e 'const {DatabaseSync}=require("node:sqlite");const d=new DatabaseSync("/var/lib/drvo-connect-preview/control.sqlite",{readOnly:true});try{for(const table of ["tenant","session","sender","pilot_consent","verified_binding"]){if(d.prepare("SELECT count(*) AS n FROM "+table).get().n!==0)process.exit(1)}if(d.prepare("SELECT count(*) AS n FROM invite").get().n>1)process.exit(1)}finally{d.close()}'
 echo CONNECT_EMPTY_PREVIEW_STATE_RESUME_VERIFIED
fi
df -Pk /opt | awk 'NR==2 {print "DISK_AVAILABLE_KIB_BEFORE="$4;if($4<524288)exit 1}'
awk '/^MemAvailable:/ {print "MEM_AVAILABLE_KIB="$2;if($2<524288)exit 1}' /proc/meminfo
stage=$(mktemp -d /opt/.drvo-connect-stage.XXXXXXXX)
created_user=false
created_root=false
created_unit=false
route_added=false
success=false
cleanup(){
 local rc=$?
 trap - EXIT
 if [[ "$success" != true ]];then
  if [[ "$route_added" == true ]];then python3 "$root/route.py" remove || { echo CONNECT_ROUTE_ROLLBACK_FAILED;exit 1; };fi
  if [[ "$created_unit" == true ]];then systemctl stop "$service" || true;systemctl disable "$service" >/dev/null 2>&1 || true;rm -f -- "$unit";systemctl daemon-reload;fi
  if [[ "$created_root" == true ]];then rm -rf -- "$root";fi
  # Preserve any state created before failure; never delete account data.
  if [[ "$created_user" == true && ! -e "$state" ]];then userdel "$user";fi
  echo CONNECT_PREVIEW_INSTALL_ROLLED_BACK
 fi
 if [[ -d "$stage" && ! -L "$stage" && "$stage" == /opt/.drvo-connect-stage.* ]];then rm -rf -- "$stage";fi
 exit "$rc"
}
trap cleanup EXIT
if [[ "$resume" == false ]];then
 useradd --system --user-group --home-dir "$state" --shell /usr/sbin/nologin "$user"
 created_user=true
fi
chown "$user:$user" "$stage"
runuser -u "$user" -- env HOME="$stage" GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 git -C "$stage" init -q src
timeout 90s runuser -u "$user" -- env HOME="$stage" GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 git -C "$stage/src" fetch -q --depth=1 --no-tags https://github.com/tarek-saad-dev/drvo-infrastructure.git "$sha"
[[ "$(runuser -u "$user" -- git -C "$stage/src" rev-parse FETCH_HEAD)" == "$sha" ]]
# Only named files, no legacy sessions, no package installs or provider worker code.
install -d -m 0755 "$root" "$root/connect-saas" "$root/instinct-bridge"
created_root=true
for file in app.cjs preview-test.cjs relay.cjs;do
 runuser -u "$user" -- git -C "$stage/src" show "$sha:projects/connect-saas/$file" > "$root/connect-saas/$file"
done
for file in relay.cjs number-routing.cjs media.cjs messenger.cjs messenger-intake.cjs voice.cjs;do
 runuser -u "$user" -- git -C "$stage/src" show "$sha:projects/instinct-bridge/$file" > "$root/instinct-bridge/$file"
done
runuser -u "$user" -- git -C "$stage/src" show "$sha:ops/connect-preview-route.py" > "$root/route.py"
chmod 0644 "$root"/connect-saas/*.cjs "$root"/instinct-bridge/*.cjs
chmod 0600 "$root/route.py"
printf '%s\n' "$sha" > "$root/.release-sha"
install -d -m 0700 -o root -g root "$root/.route"
# Test runtime as restricted identity using throwaway state.
runuser -u "$user" -- "$nodebin" --check "$root/connect-saas/app.cjs"
runuser -u "$user" -- env TEST_STATE="$stage/test-state" "$nodebin" -e '
 const {store}=require("/opt/drvo-connect-preview/connect-saas/app.cjs"); const {testRoute}=require("/opt/drvo-connect-preview/connect-saas/preview-test.cjs");
 (async()=>{const db=store(process.env.TEST_STATE);try{const id=await db.register({invite:db.invite(),login:"smoke",label:"Smoke",password:"synthetic-password"});db.numbers(id,"201000000001","201000000002");db.add(id,"201000000003");if((await testRoute({db,tenantId:id})).count!==2)throw Error("routing");}finally{db.close()}})().catch(()=>process.exit(1))
'
install -d -m 0700 -o "$user" -g "$user" "$state"
expiry=$(( $(date +%s)*1000+86400000-5000 ))
runuser -u "$user" -- env CONNECT_STATE_DIR="$state" "$nodebin" "$root/connect-saas/app.cjs" import-preview-invite 'cc242de2f13af45669e6eae3bc2346d6b588a82fe5af704e7c3000c71dd30e20' "$expiry"
cat > "$unit" <<UNIT
[Unit]
Description=DRVO Connect simulation preview (no provider connections)
After=network.target
[Service]
Type=simple
User=$user
Group=$user
WorkingDirectory=$root
Environment=CONNECT_STATE_DIR=$state
ExecStart=$nodebin $root/connect-saas/app.cjs preview-https
StateDirectory=drvo-connect-preview
StateDirectoryMode=0700
UMask=0077
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ProtectHome=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictAddressFamilies=AF_INET AF_UNIX
IPAddressDeny=any
IPAddressAllow=localhost
MemoryMax=256M
TasksMax=32
CPUQuota=25%
RuntimeMaxSec=604800
Restart=no
[Install]
WantedBy=multi-user.target
UNIT
created_unit=true
chmod 0644 "$unit"
systemd-analyze verify "$unit"
systemctl daemon-reload
systemctl start "$service"
for _ in $(seq 1 15);do
 if curl -fsS --max-time 3 "http://127.0.0.1:$port/_drvo-connect-preview/" | grep -q 'DRVO Connect';then break;fi
 sleep 1
done
systemctl is-active --quiet "$service"
curl -fsS --max-time 5 "http://127.0.0.1:$port/_drvo-connect-preview/" | grep -q 'DRVO Connect'
python3 "$root/route.py" add
route_added=true
verified=false
for _ in $(seq 1 12);do
 if curl -fsS --max-time 5 --resolve agents.drvotech.com:443:127.0.0.1 https://agents.drvotech.com/_drvo-connect-preview/ 2>/dev/null | grep -q 'DRVO Connect';then verified=true;break;fi
 sleep 2
done
[[ "$verified" == true ]] || { echo CONNECT_PREVIEW_LOCAL_TLS_NOT_READY;exit 1; }
verified=false
for _ in $(seq 1 6);do
 if curl -fsS --max-time 5 https://agents.drvotech.com/_drvo-connect-preview/ 2>/dev/null | grep -q 'DRVO Connect';then verified=true;break;fi
 sleep 2
done
[[ "$verified" == true ]] || { echo CONNECT_PREVIEW_EXTERNAL_TLS_NOT_READY;exit 1; }
systemctl is-active --quiet drvo-instinct-bridge.service
df -Pk /opt | awk 'NR==2 {print "DISK_AVAILABLE_KIB_AFTER="$4}'
echo "CONNECT_PREVIEW_READY_SHA=$sha"
success=true
