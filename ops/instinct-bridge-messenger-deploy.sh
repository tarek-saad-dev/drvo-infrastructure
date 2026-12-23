#!/usr/bin/env bash
set -Eeuo pipefail
set +x
umask 077
cd /
((EUID==0 && $#==0))
export PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin
root=/opt/drvo-instinct-bridge
release="$root/release"
rollback="$root/.rollback-messenger"
older="$root/.rollback-routing"
route="$root/.admin-route"
state=/var/lib/drvo-instinct-bridge
user=drvo-instinct
service=drvo-instinct-bridge.service
old=533a70205c544ec53ad5b86ec4af129e4632e866
sha=38a404dcc6020b22e1abfbb4c92d9d9d52acc98d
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
[[ -d "$older" && ! -L "$older" && "$(stat -c %U "$older")" == root && "$(cat "$older/.release-sha")" == eb775c9d062b6a97084368d0db36dbf2238bf10a ]]
cmp -s "$older/package-lock.json" "$release/package-lock.json"

df -Pk /opt | awk 'NR==2 {print "DISK_AVAILABLE_KIB_BEFORE="$4;if($4<524288)exit 1}'
awk '/^MemAvailable:/ {print "MEM_AVAILABLE_KIB="$2;if($2<524288)exit 1}' /proc/meminfo
stage=$(mktemp -d "$root/.candidate-messenger.XXXXXXXX")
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
   ready || { echo MESSENGER_RUNTIME_ROLLBACK_FAILED;exit 1; }
   echo MESSENGER_RUNTIME_ROLLBACK_VERIFIED
  elif [[ "$stopped" == true ]];then
   systemctl start "$service";ready || { echo MESSENGER_RUNTIME_ROLLBACK_FAILED;exit 1; }
  fi
 fi
 if [[ -d "$stage" && ! -L "$stage" && "$stage" == "$root"/.candidate-messenger.* ]];then rm -rf -- "$stage";fi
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
runuser -u "$user" -- node --test "$stage/app/relay.test.cjs" "$stage/app/admin.test.cjs" "$stage/app/voice.test.cjs" "$stage/app/media.test.cjs" "$stage/app/messenger.test.cjs"
# Verify actual installed SDK exports before touching the live process.
runuser -u "$user" -- bash -c 'cd "$1";node -e "const {Api,TelegramClient}=require(\"teleproto\");if(typeof Api.DocumentAttributeAudio!==\"function\")process.exit(1);new Api.DocumentAttributeAudio({duration:1,voice:true});if(typeof TelegramClient.prototype.downloadMedia!==\"function\"||typeof TelegramClient.prototype.sendFile!==\"function\")process.exit(1);import(\"@whiskeysockets/baileys\").then(m=>{if(typeof m.downloadMediaMessage!==\"function\")process.exit(1)})"' _ "$stage/app"
echo MESSENGER_SDK_PREFLIGHT_PASS
# Root-own only new source and directories; do not change hardlinked dependency inode metadata.
find "$stage/app" -path "$stage/app/node_modules" -prune -o -exec chown root:"$user" {} +
find "$stage/app" -path "$stage/app/node_modules" -prune -o -type d -exec chmod 0750 {} +
find "$stage/app" -path "$stage/app/node_modules" -prune -o -type f -exec chmod 0640 {} +
printf '%s\n' "$sha" > "$stage/app/.release-sha"
cp -- "$release/admin-key.sha256" "$stage/app/admin-key.sha256"
chown root:"$user" "$stage/app/.release-sha" "$stage/app/admin-key.sha256"
chmod 0640 "$stage/app/.release-sha" "$stage/app/admin-key.sha256"
# Switch only the existing service, preserving private state and retaining one temporary rollback.
systemctl stop "$service"
stopped=true
mv "$release" "$rollback"
if ! mv "$stage/app" "$release";then mv "$rollback" "$release";exit 1;fi
switched=true
systemctl start "$service"
ready || { echo ADMIN_BRIDGE_NOT_READY;exit 1; }
curl -fsS --max-time 5 http://127.0.0.1:18440/ | grep -q 'DRVO Connect'
verified=false
for _ in $(seq 1 12);do
 if curl -fsS --max-time 5 --resolve agents.drvotech.com:443:127.0.0.1 https://agents.drvotech.com/_drvo-instinct-admin/ 2>/dev/null | grep -q 'DRVO Connect';then verified=true;break;fi
 sleep 2
done
[[ "$verified" == true ]]
systemctl is-active --quiet "$service"
systemctl is-enabled --quiet "$service"
echo MESSENGER_ADMIN_HTTPS_VERIFIED
echo MESSENGER_BRIDGE_READY
printf 'MESSENGER_ACTIVE_SHA=%s\n' "$sha"
# Temporary rollback retained only until functional owner acceptance; shared package inodes.
# Immediate prior release is the new rollback. Retire only the identified older
# release if no process, mount or active release symlink references it.
[[ "$(cat "$rollback/.release-sha")" == "$old" && "$(stat -c %U "$rollback")" == root ]]
if python3 - "$older" "$release" "$rollback" <<'PYVERIFY'
import pathlib,os,sys
old,active,rollback=map(pathlib.Path,sys.argv[1:])
try:
 assert not old.is_symlink() and old.is_dir()
 for base in (active,rollback):
  for p in base.rglob('*'):
   if p.is_symlink():
    assert not p.resolve().is_relative_to(old)
 for p in pathlib.Path('/proc').iterdir():
  if not p.name.isdigit():continue
  for n in ('cwd','exe','root'):
   try: assert not pathlib.Path(os.readlink(p/n)).is_relative_to(old)
   except (FileNotFoundError,PermissionError,ProcessLookupError): pass
  try:
   assert str(old) not in (p/'maps').read_text(errors='ignore')
  except (FileNotFoundError,PermissionError,ProcessLookupError): pass
 assert not any(str(old) in line.split()[4] for line in pathlib.Path('/proc/self/mountinfo').read_text().splitlines())
except Exception:sys.exit(1)
PYVERIFY
then
 rm -rf -- "$older"
 echo MESSENGER_OBSOLETE_ROLLBACK_REMOVED
else
 echo MESSENGER_OLD_ROLLBACK_RETAINED_REVIEW_REQUIRED
fi
echo MESSENGER_ROLLBACK_RETAINED_UNTIL_FUNCTIONAL_ACCEPTANCE_REVIEW_WITHIN_7_DAYS
df -Pk /opt | awk 'NR==2 {print "DISK_AVAILABLE_KIB_AFTER="$4}'
