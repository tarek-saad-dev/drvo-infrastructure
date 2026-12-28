#!/usr/bin/env bash
# Deploy Messenger credential rotation and the credential heartbeat. Fixed release, no payloads in CI.
set -Eeuo pipefail
set +x
umask 077
cd /
((EUID==0 && $#==0))
export PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin
root=/opt/drvo-instinct-bridge
release="$root/release"
rollback="$root/.rollback-mscred"
route="$root/.admin-route"
state=/var/lib/drvo-instinct-bridge
user=drvo-instinct
service=drvo-instinct-bridge.service
old=65afa32b115754c6de4c66da80f1c5cab264dcfb
sha=80c0235a9376269874e4f2013f38c89099418edd
exec 9>/run/lock/drvo-instinct-stage.lock
flock -n 9
[[ "$(cat "$release/.release-sha")" == "$old" && "$(stat -c %U "$release")" == root ]]
systemctl is-active --quiet "$service"
systemctl is-enabled --quiet "$service"
[[ "$(systemctl show "$service" -p User --value)" == "$user" ]]
[[ -f "$state/setup-complete" && -s "$state/telegram.session" && -s "$state/whatsapp/creds.json" ]]
[[ ! -e "$rollback" && ! -L "$rollback" && -d "$route" && ! -L "$route" ]]
[[ -f "$release/admin-key.sha256" && ! -L "$release/admin-key.sha256" && "$(stat -c %U "$release/admin-key.sha256")" == root ]]
grep -Eq '^[a-f0-9]{64}$' "$release/admin-key.sha256"

df -Pk /opt | awk 'NR==2 {print "DISK_AVAILABLE_KIB_BEFORE="$4;if($4<524288)exit 1}'
awk '/^MemAvailable:/ {print "MEM_AVAILABLE_KIB="$2;if($2<524288)exit 1}' /proc/meminfo
stage=$(mktemp -d "$root/.candidate-mscred.XXXXXXXX")
chown "$user:$user" "$stage"
switched=false
stopped=false
ready(){
 local inv
 for _ in $(seq 1 25);do
  if systemctl is-active --quiet "$service";then
   inv=$(systemctl show "$service" -p InvocationID --value)
   if [[ "$inv" =~ ^[0-9a-f]{32}$ ]] && journalctl "_SYSTEMD_INVOCATION_ID=$inv" --no-pager -o cat | grep -Fx '[bridge] ready' >/dev/null;then return 0;fi
  fi
  sleep 2
 done
 return 1
}
cleanup(){
 local rc=$?
 trap - EXIT
 if [[ "$rc" != 0 ]];then
  if [[ "$switched" == true ]];then
   systemctl stop "$service" || true
   mv "$release" "$stage/failed-app"
   mv "$rollback" "$release"
   systemctl reset-failed "$service" || true
   systemctl start "$service"
   ready || { echo MSCRED_RUNTIME_ROLLBACK_FAILED;exit 1; }
   echo MSCRED_RUNTIME_ROLLBACK_VERIFIED
  elif [[ "$stopped" == true ]];then
   systemctl start "$service";ready || { echo MSCRED_RUNTIME_ROLLBACK_FAILED;exit 1; }
  fi
 fi
 if [[ -d "$stage" && ! -L "$stage" && "$stage" == "$root"/.candidate-mscred.* ]];then rm -rf -- "$stage";fi
 exit "$rc"
}
trap cleanup EXIT
runuser -u "$user" -- env HOME="$stage" GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 git -C "$stage" init -q src
timeout 90s runuser -u "$user" -- env HOME="$stage" GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 git -C "$stage/src" fetch -q --depth=1 --no-tags https://github.com/tarek-saad-dev/drvo-infrastructure.git "$sha"
[[ "$(runuser -u "$user" -- git -C "$stage/src" rev-parse FETCH_HEAD)" == "$sha" ]]
runuser -u "$user" -- mkdir "$stage/app"
runuser -u "$user" -- bash -c 'set -euo pipefail;git -C "$1/src" archive "$2:projects/instinct-bridge" | tar -xf - -C "$1/app"' _ "$stage" "$sha"
# Unchanged lockfile, immutable root-owned dependency tree; hardlinks avoid duplicating packages.
cmp -s "$release/package-lock.json" "$stage/app/package-lock.json"
cp -al "$release/node_modules" "$stage/app/node_modules"
runuser -u "$user" -- node --check "$stage/app/bridge.cjs"
runuser -u "$user" -- node --test "$stage/app/relay.test.cjs" "$stage/app/admin.test.cjs" "$stage/app/voice.test.cjs" "$stage/app/media.test.cjs" "$stage/app/number-routing.test.cjs" "$stage/app/messenger.test.cjs" "$stage/app/messenger-intake.test.cjs"
# Verify actual installed SDK exports before touching the live process.
runuser -u "$user" -- bash -c 'cd "$1";node -e "const {Api,TelegramClient}=require(\"teleproto\");if(typeof Api.DocumentAttributeAudio!==\"function\")process.exit(1);new Api.DocumentAttributeAudio({duration:1,voice:true});if(typeof TelegramClient.prototype.downloadMedia!==\"function\"||typeof TelegramClient.prototype.sendFile!==\"function\")process.exit(1);import(\"@whiskeysockets/baileys\").then(m=>{if(typeof m.downloadMediaMessage!==\"function\")process.exit(1)})"' _ "$stage/app"
echo MSCRED_SDK_PREFLIGHT_PASS
# Root-own only new source and directories; do not change hardlinked dependency inode metadata.
find "$stage/app" -path "$stage/app/node_modules" -prune -o -exec chown root:"$user" {} +
find "$stage/app" -path "$stage/app/node_modules" -prune -o -type d -exec chmod 0750 {} +
find "$stage/app" -path "$stage/app/node_modules" -prune -o -type f -exec chmod 0640 {} +
printf '%s\n' "$sha" > "$stage/app/.release-sha"
cp -- "$release/admin-key.sha256" "$stage/app/admin-key.sha256"
chown root:"$user" "$stage/app/.release-sha" "$stage/app/admin-key.sha256"
chmod 0640 "$stage/app/.release-sha" "$stage/app/admin-key.sha256"
# Switch only the existing service, preserving private state and one temporary rollback.
systemctl stop "$service"
stopped=true
mv "$release" "$rollback"
if ! mv "$stage/app" "$release";then mv "$rollback" "$release";exit 1;fi
switched=true
systemctl start "$service"
ready || { echo MSCRED_BRIDGE_NOT_READY;exit 1; }
curl -fsS --max-time 5 http://127.0.0.1:18440/ | grep -q 'DRVO Connect'
verified=false
for _ in $(seq 1 12);do
 if curl -fsS --max-time 5 --resolve agents.drvotech.com:443:127.0.0.1 https://agents.drvotech.com/_drvo-instinct-admin/ 2>/dev/null | grep -q 'DRVO Connect';then verified=true;break;fi
 sleep 2
done
[[ "$verified" == true ]]
systemctl is-active --quiet "$service"
systemctl is-enabled --quiet "$service"
echo MSCRED_ADMIN_HTTPS_VERIFIED
echo MSCRED_BRIDGE_READY
sleep 3
echo '--- credential heartbeat after restart ---'
journalctl -u "$service" --since '-3 min' --no-pager -o cat | grep -E '^\[bridge\] messenger-credential' | tail -5 || echo 'MSCRED_NO_HEARTBEAT_LINE_YET'
echo '--- end of heartbeat ---'
printf 'MSCRED_ACTIVE_SHA=%s\n' "$sha"
[[ "$(cat "$rollback/.release-sha")" == "$old" && "$(stat -c %U "$rollback")" == root ]]
echo MSCRED_ROLLBACK_RETAINED_UNTIL_FUNCTIONAL_ACCEPTANCE_REVIEW_WITHIN_7_DAYS
df -Pk /opt | awk 'NR==2 {print "DISK_AVAILABLE_KIB_AFTER="$4}'
