#!/usr/bin/env bash
set -Eeuo pipefail
set +x
umask 077
cd /
((EUID==0 && $#==0))
export PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin
root=/opt/drvo-instinct-bridge
release="$root/release"
rollback="$root/.rollback-turn-api"
route="$root/.admin-route"
state=/var/lib/drvo-instinct-bridge
bridge_env="$state/bridge.env"
drvowa_env=/home/drvowa/app/.env.production.local
user=drvo-instinct
service=drvo-instinct-bridge.service
old=bffcb9e20905d10af4c86214e65034023678c622
sha=63f4a192e3f6c45501bb0af1eca4aa0eba810a46
exec 9>/run/lock/drvo-instinct-stage.lock
flock -n 9
[[ "$(cat "$release/.release-sha")" == "$old" && "$(stat -c %U "$release")" == root ]]
systemctl is-active --quiet "$service"
systemctl is-enabled --quiet "$service"
[[ "$(systemctl show "$service" -p User --value)" == "$user" ]]
[[ -f "$state/setup-complete" && -s "$state/telegram.session" && -s "$state/whatsapp/creds.json" && -f "$bridge_env" ]]
[[ ! -e "$rollback" && ! -L "$rollback" && -d "$route" && ! -L "$route" ]]
[[ -f "$release/admin-key.sha256" && ! -L "$release/admin-key.sha256" && "$(stat -c %U "$release/admin-key.sha256")" == root ]]
grep -Eq '^[a-f0-9]{64}$' "$release/admin-key.sha256"

df -Pk /opt | awk 'NR==2 {print "DISK_AVAILABLE_KIB_BEFORE="$4;if($4<524288)exit 1}'
awk '/^MemAvailable:/ {print "MEM_AVAILABLE_KIB="$2;if($2<524288)exit 1}' /proc/meminfo
stage=$(mktemp -d "$root/.candidate-turn-api.XXXXXXXX")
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
   ready || { echo TURN_API_RUNTIME_ROLLBACK_FAILED;exit 1; }
   echo TURN_API_RUNTIME_ROLLBACK_VERIFIED
  elif [[ "$stopped" == true ]];then
   systemctl start "$service";ready || { echo TURN_API_RUNTIME_ROLLBACK_FAILED;exit 1; }
  fi
 fi
 if [[ -d "$stage" && ! -L "$stage" && "$stage" == "$root"/.candidate-turn-api.* ]];then rm -rf -- "$stage";fi
 exit "$rc"
}
trap cleanup EXIT
runuser -u "$user" -- env HOME="$stage" GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 git -C "$stage" init -q src
timeout 90s runuser -u "$user" -- env HOME="$stage" GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 git -C "$stage/src" fetch -q --depth=1 --no-tags https://github.com/tarek-saad-dev/drvo-infrastructure.git "$sha"
[[ "$(runuser -u "$user" -- git -C "$stage/src" rev-parse FETCH_HEAD)" == "$sha" ]]
runuser -u "$user" -- mkdir "$stage/app"
runuser -u "$user" -- bash -c 'set -euo pipefail;git -C "$1/src" archive "$2:projects/instinct-bridge" | tar -xf - -C "$1/app"' _ "$stage" "$sha"
cmp -s "$release/package-lock.json" "$stage/app/package-lock.json"
cp -al "$release/node_modules" "$stage/app/node_modules"
runuser -u "$user" -- node --check "$stage/app/bridge.cjs"
runuser -u "$user" -- node --check "$stage/app/turn-api.cjs"
runuser -u "$user" -- node --test "$stage/app/relay.test.cjs" "$stage/app/admin.test.cjs" "$stage/app/voice.test.cjs" "$stage/app/media.test.cjs" "$stage/app/messenger.test.cjs" "$stage/app/messenger-intake.test.cjs" "$stage/app/turn-api.test.cjs"
echo TURN_API_TESTS_PASS

find "$stage/app" -path "$stage/app/node_modules" -prune -o -exec chown root:"$user" {} +
find "$stage/app" -path "$stage/app/node_modules" -prune -o -type d -exec chmod 0750 {} +
find "$stage/app" -path "$stage/app/node_modules" -prune -o -type f -exec chmod 0640 {} +
printf '%s\n' "$sha" > "$stage/app/.release-sha"
cp -- "$release/admin-key.sha256" "$stage/app/admin-key.sha256"
chown root:"$user" "$stage/app/.release-sha" "$stage/app/admin-key.sha256"
chmod 0640 "$stage/app/.release-sha" "$stage/app/admin-key.sha256"

# Auto-generate local-only bearer token & wire bridge.env + drvowa shadow env without printing secrets.
python3 - "$bridge_env" "$drvowa_env" <<'PYWIRE'
import os, pathlib, re, secrets, sys

bridge_path = pathlib.Path(sys.argv[1])
drvowa_path = pathlib.Path(sys.argv[2])

def parse_env(path):
    lines = path.read_text(encoding='utf-8').splitlines() if path.exists() else []
    values = {}
    for line in lines:
        m = re.match(r'^([A-Za-z_][A-Za-z0-9_]*)=(.*)$', line)
        if m:
            values[m.group(1)] = m.group(2).strip()
    return lines, values

def upsert_env(path, updates, uid, gid):
    lines, _ = parse_env(path)
    remaining = dict(updates)
    out = []
    for line in lines:
        m = re.match(r'^([A-Za-z_][A-Za-z0-9_]*)=', line)
        if m and m.group(1) in remaining:
            key = m.group(1)
            out.append(f"{key}={remaining.pop(key)}")
        else:
            out.append(line)
    for key, val in remaining.items():
        out.append(f"{key}={val}")
    tmp = path.with_suffix(path.suffix + '.tmp')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write('\n'.join(out) + '\n')
    os.chown(tmp, uid, gid)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)

_, bvals = parse_env(bridge_path)
owner_num = re.sub(r'\D+', '', bvals.get('WA_OWNER_NUMBER', ''))
if not (10 <= len(owner_num) <= 15):
    raise SystemExit('WA_OWNER_NUMBER_INVALID')

token = bvals.get('INSTINCT_TURN_API_TOKEN', '').strip()
if len(token) < 32:
    token = secrets.token_hex(32)

bstat = os.stat(bridge_path)
upsert_env(bridge_path, {
    'INSTINCT_TURN_API_TOKEN': token,
    'INSTINCT_TURN_API_PORT': '18441',
}, bstat.st_uid, bstat.st_gid)
print('BRIDGE_ENV_WIRED')

if drvowa_path.exists() and not drvowa_path.is_symlink():
    dstat = os.stat(drvowa_path)
    _, dvals = parse_env(drvowa_path)
    # Only set INSTINCT_BRAIN_MODE=shadow if not already live.
    mode = dvals.get('INSTINCT_BRAIN_MODE', '').strip().lower()
    next_mode = mode if mode in ('shadow', 'live') else 'shadow'
    upsert_env(drvowa_path, {
        'INSTINCT_BRAIN_MODE': next_mode,
        'INSTINCT_BRIDGE_URL': 'http://127.0.0.1:18441',
        'INSTINCT_BRIDGE_TOKEN': token,
        'INSTINCT_SHADOW_PHONES': owner_num,
    }, dstat.st_uid, dstat.st_gid)
    print('DRVOWA_SHADOW_ENV_WIRED')
PYWIRE

systemctl stop "$service"
stopped=true
mv "$release" "$rollback"
if ! mv "$stage/app" "$release";then mv "$rollback" "$release";exit 1;fi
switched=true
systemctl start "$service"
ready || { echo TURN_API_BRIDGE_NOT_READY;exit 1; }

# Verify admin listener and authenticated localhost turn-api health without printing token.
curl -fsS --max-time 5 http://127.0.0.1:18440/ | grep -q 'DRVO Connect'
token_check=$(grep -E '^INSTINCT_TURN_API_TOKEN=' "$bridge_env" | head -n1 | cut -d= -f2-)
curl -fsS --max-time 5 -H "Authorization: Bearer $token_check" http://127.0.0.1:18441/health | grep -q '"ready":true'
unset token_check
echo TURN_API_HEALTH_VERIFIED

if systemctl is-active --quiet drvowa-ai-worker.service; then
 systemctl restart drvowa-ai-worker.service
 systemctl is-active --quiet drvowa-ai-worker.service
 echo DRVOWA_AI_WORKER_RESTARTED
fi

systemctl is-active --quiet "$service"
systemctl is-enabled --quiet "$service"
echo TURN_API_BRIDGE_READY
printf 'TURN_API_ACTIVE_SHA=%s\n' "$sha"
