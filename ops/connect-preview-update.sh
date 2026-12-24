#!/usr/bin/env bash
# Update only the verified preview app source, never the account state or existing personal bridge.
set -Eeuo pipefail
set +x
umask 077
export PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin
(( EUID==0 && $#==1 ))
sha=$1
[[ "$sha" =~ ^[a-f0-9]{40}$ ]]
root=/opt/drvo-connect-preview
app=$root/connect-saas/app.cjs
service=drvo-connect-preview.service
user=drvo-connect-preview
old=3193f0c0f9676e4527ee51d57a7ab27ade6e41fa
exec 9>/run/lock/drvo-connect-preview.lock
flock -n 9
[[ "$(cat "$root/.release-sha")" == "$old" && -f "$app" && ! -L "$app" && "$(stat -c %U "$app")" == root ]]
systemctl is-active --quiet "$service"
systemctl is-active --quiet drvo-instinct-bridge.service
[[ "$(systemctl show "$service" -p User --value)" == "$user" ]]
df -Pk /opt | awk 'NR==2 {print "DISK_AVAILABLE_KIB_BEFORE="$4;if($4<524288)exit 1}'
stage=$(mktemp -d "$root/.candidate.XXXXXXXX")
fetch=$(mktemp -d /opt/.drvo-connect-fetch.XXXXXXXX)
chown "$user:$user" "$fetch"
stopped=false
switched=false
success=false
healthy(){
 local query=${1:-}
 for _ in $(seq 1 15);do
  if systemctl is-active --quiet "$service" && curl -fsS --max-time 3 "http://127.0.0.1:18442/_drvo-connect-preview/$query" 2>/dev/null | grep -q 'DRVO Connect';then return 0;fi
  sleep 1
 done
 return 1
}
cleanup(){
 local rc=$?
 trap - EXIT
 if [[ "$success" != true && "$stopped" == true ]];then
  systemctl stop "$service" || true
  if [[ "$switched" == true ]];then mv -f -- "$stage/old.cjs" "$app";printf '%s\n' "$old" > "$root/.release-sha";fi
  systemctl start "$service"
  healthy || { echo CONNECT_UPDATE_ROLLBACK_FAILED;exit 1; }
  echo CONNECT_UPDATE_ROLLBACK_VERIFIED
 fi
 [[ "$fetch" == /opt/.drvo-connect-fetch.* && -d "$fetch" && ! -L "$fetch" ]] && rm -rf -- "$fetch"
 [[ "$stage" == "$root"/.candidate.* && -d "$stage" && ! -L "$stage" ]] && rm -rf -- "$stage"
 exit "$rc"
}
trap cleanup EXIT
runuser -u "$user" -- env HOME="$fetch" GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 git -C "$fetch" init -q src
timeout 60s runuser -u "$user" -- env HOME="$fetch" GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 git -C "$fetch/src" fetch -q --depth=1 --no-tags https://github.com/tarek-saad-dev/drvo-infrastructure.git "$sha"
[[ "$(runuser -u "$user" -- git -C "$fetch/src" rev-parse FETCH_HEAD)" == "$sha" ]]
# Verify unchanged dependency closure before applying only app.cjs.
for f in connect-saas/preview-test.cjs connect-saas/relay.cjs instinct-bridge/relay.cjs instinct-bridge/number-routing.cjs instinct-bridge/media.cjs instinct-bridge/messenger.cjs instinct-bridge/messenger-intake.cjs instinct-bridge/voice.cjs;do
 runuser -u "$user" -- git -C "$fetch/src" show "$sha:projects/$f" | cmp -s - "$root/$f"
done
runuser -u "$user" -- git -C "$fetch/src" show "$sha:projects/connect-saas/app.cjs" > "$stage/app.cjs"
node --check "$stage/app.cjs"
chmod 0644 "$stage/app.cjs"
cp -p "$app" "$stage/old.cjs"
systemctl stop "$service"
stopped=true
mv -f "$stage/app.cjs" "$app"
switched=true
systemctl start "$service"
healthy '?utm_source=chatgpt.com'
curl -fsS --max-time 10 'https://agents.drvotech.com/_drvo-connect-preview/?utm_source=chatgpt.com' | grep -q 'ربط حساباتك في مكان واحد'
curl -fsS --max-time 10 'https://agents.drvotech.com/_drvo-connect-preview/register?utm_source=chatgpt.com' | grep -q 'كود الدعوة'
# Verify the public form POST reaches validation under a mobile opaque Origin.
# Use an invalid synthetic invite; never create or consume a real account.
curl -fsS --max-time 10 -c "$stage/probe.cookies" 'https://agents.drvotech.com/_drvo-connect-preview/register' > "$stage/probe.html"
form_csrf=$(python3 - "$stage/probe.html" <<'PYCODE'
import pathlib,re,sys
s=pathlib.Path(sys.argv[1]).read_text()
m=re.search(r'name="form_csrf" value="([a-f0-9]{64})"',s)
assert m
print(m.group(1))
PYCODE
)
status=$(curl -sS --max-time 10 -b "$stage/probe.cookies" -H 'Origin: null' -H 'Sec-Fetch-Site: same-origin' --data-urlencode "form_csrf=$form_csrf" --data-urlencode 'invite=0000000000000000000000000000000000000000000000000000000000000000' --data-urlencode 'login=preview-smoke-probe' --data-urlencode 'label=Probe' --data-urlencode 'password=synthetic-test-password-only' -o "$stage/probe-result.html" -w '%{http_code}' 'https://agents.drvotech.com/_drvo-connect-preview/register')
[[ "$status" == 403 ]]
grep -q 'تعذر تسجيل الدخول أو إنشاء الحساب' "$stage/probe-result.html"
echo CONNECT_PREVIEW_MOBILE_POST_VERIFIED
systemctl is-active --quiet drvo-instinct-bridge.service
printf '%s\n' "$sha" > "$root/.release-sha"
df -Pk /opt | awk 'NR==2 {print "DISK_AVAILABLE_KIB_AFTER="$4}'
echo "CONNECT_PREVIEW_MOBILE_FIX_VERIFIED_SHA=$sha"
success=true
