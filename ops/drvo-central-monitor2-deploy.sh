#!/usr/bin/env bash
# Fixed, reviewed release switch for the DRVO central control plane (agents.drvotech.com).
# Runs as root through the existing drvo-automation admin gateway with no arguments and no stdin.
# Scope: /opt/drvo and drvo-central.service only. No web-server configuration, no firewall,
# no SSH policy, no database, no secret rotation and no other project. Rolls back automatically
# and reports every gate it checked.
#
# Counts-only public page: the report keeps its numbers, the page stops rendering task titles,
# details, names and ids. This script is the corrected gate set for that page; it is NOT run
# against the commit already live tonight (76d26b1) - the next release re-pins `sha`. The close
# form and the queue live on / with their own query value, because the public proxy only forwards
# / and the /v1 paths it knows.
set -Eeuo pipefail
set +x
umask 022
cd /
(( EUID == 0 && $# == 0 ))
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

root=/opt/drvo
service=drvo-central.service
env_file=/etc/drvo/central.env
old=fd0ab5bc1fb56c35ac6776175cc1a709faef6cc9
sha=b43f2a4a7029f0133b2974576569e063500647f1

exec 9>/run/lock/drvo-central-release.lock
flock -n 9 || { echo CENTRAL_RELEASE_LOCK_BUSY; exit 1; }

df -Pk /opt | awk 'NR==2 {print "DISK_AVAILABLE_KIB_BEFORE="$4; if($4<524288) exit 1}'
awk '/^MemAvailable:/ {print "MEM_AVAILABLE_KIB="$2; if($2<524288) exit 1}' /proc/meminfo
command -v node >/dev/null
command -v git >/dev/null
node -e 'if(Number(process.versions.node.split(".")[0])<20)process.exit(1)'

# Preconditions: exactly the reviewed starting release is running, clean, healthy.
[[ -d "$root/.git" ]] || { echo CENTRAL_CHECKOUT_MISSING; exit 1; }
[[ "$(git -C "$root" rev-parse HEAD)" == "$old" ]] || { echo CENTRAL_UNEXPECTED_CURRENT_SHA; exit 1; }
[[ -z "$(git -C "$root" status --porcelain)" ]] || { echo CENTRAL_CHECKOUT_DIRTY; exit 1; }
systemctl is-active --quiet "$service" || { echo CENTRAL_SERVICE_NOT_ACTIVE; exit 1; }
[[ -f "$env_file" && "$(stat -c %a "$env_file")" == 600 ]] || { echo CENTRAL_ENV_PERMISSIONS_UNEXPECTED; exit 1; }
echo CENTRAL_PRECONDITIONS=PASS

# His closed cards live in a small state file the service writes. Create it with the service
# user as owner and prove that user can write there; if it cannot, the release stops rather than
# shipping a close button whose record dies with the next restart.
svc_user=$(systemctl show -p User --value "$service" 2>/dev/null || true)
if [[ -z "$svc_user" ]]; then svc_user=root; fi
echo "CENTRAL_SERVICE_USER=$svc_user"
install -d -m 0700 -o "$svc_user" -g "$svc_user" /var/lib/drvo-central || { echo CENTRAL_STATE_DIR_CREATE_FAILED; exit 1; }
if runuser -u "$svc_user" -- test -w /var/lib/drvo-central; then
  echo "CENTRAL_STATE_DIR_WRITABLE=PASS user=$svc_user"
else
  echo CENTRAL_STATE_DIR_NOT_WRITABLE
  exit 1
fi

# The unit runs under a systemd sandbox that leaves /var read-only, so the page's own state file
# (closed cards, his questions, the answers) failed with EROFS even though the service user could
# write the directory. One drop-in opens exactly that directory and nothing else.
dropin_dir=/etc/systemd/system/drvo-central.service.d
dropin=$dropin_dir/10-instinct-state.conf
install -d -m 0755 "$dropin_dir" || { echo CENTRAL_STATE_DROPIN_DIR_FAILED; exit 1; }
printf '%s\n' '[Service]' 'ReadWritePaths=/var/lib/drvo-central' > "$dropin" || { echo CENTRAL_STATE_DROPIN_WRITE_FAILED; exit 1; }
chmod 0644 "$dropin"
systemctl daemon-reload || { echo CENTRAL_STATE_DROPIN_RELOAD_FAILED; exit 1; }
echo CENTRAL_STATE_DROPIN=PASS

# Fetch exactly the reviewed commit and stage a private copy of it before anything is switched.
timeout 180s git -C "$root" fetch --quiet --no-tags origin "$sha" || { echo CENTRAL_FETCH_FAILED; exit 1; }
[[ "$(git -C "$root" rev-parse FETCH_HEAD)" == "$sha" ]] || { echo CENTRAL_SHA_MISMATCH; exit 1; }
stage=$(mktemp -d /tmp/drvo-central-release.XXXXXXXX)
trap '[[ -n "${stage:-}" ]] && rm -rf -- "$stage"' EXIT
git -C "$root" archive "$sha" | tar -x -C "$stage"
node --check "$stage/central/server.mjs"
node --check "$stage/central/instinct.mjs"
node --check "$stage/central/ideas.mjs"
( cd "$stage" && node --test tests/central/heartbeat.test.mjs tests/central/landing.test.mjs tests/central/task-actions.test.mjs tests/central/instinct.test.mjs tests/central/ideas.test.mjs )
echo CENTRAL_CANDIDATE_TESTS=PASS

token() { ( set +u; . "$env_file" >/dev/null 2>&1; printf '%s' "${DRVO_VIEW_TOKEN:-}" ); }
status() { curl -4sS -o /dev/null -w '%{http_code}' --max-time 10 "http://127.0.0.1:47421$1" || true; }
health() {
  local value code
  value=$(token)
  [[ ${#value} -ge 48 ]] || return 1
  code=$(printf 'header = "Authorization: Bearer %s"\n' "$value" | curl -4fsS --config - --max-time 10 \
    -o /dev/null -w '%{http_code}' http://127.0.0.1:47421/v1/device || true)
  [[ "$code" == 200 ]]
}
ready() {
  local attempt
  for attempt in $(seq 1 20); do
    if systemctl is-active --quiet "$service" && health; then return 0; fi
    sleep 1
  done
  return 1
}
switch_to() {
  git -C "$root" -c advice.detachedHead=false checkout --quiet --detach "$1" || return 1
  [[ "$(git -C "$root" rev-parse HEAD)" == "$1" ]] || return 1
  systemctl restart "$service" || return 1
  ready
}

if ! switch_to "$sha"; then
  echo CENTRAL_SWITCH_OR_HEALTH=FAIL
  if switch_to "$old"; then echo CENTRAL_ROLLBACK_VERIFIED; else echo CENTRAL_ROLLBACK_UNHEALTHY; fi
  exit 1
fi
echo "CENTRAL_RUNNING_SHA=$sha"

# Acceptance from the server itself: the public page, the private boundary, the signed-in pages.
body=$(curl -4fsS --max-time 10 http://127.0.0.1:47421/ || true)
if grep -q 'كل شغل DRVO في شاشة واحدة' <<< "$body"; then echo CENTRAL_PUBLIC_FRONT_DOOR=PASS; else echo CENTRAL_PUBLIC_FRONT_DOOR=FAIL; exit 1; fi
if grep -q 'ops\.cutsaloon\.com' <<< "$body"; then echo CENTRAL_PUBLIC_PRIVATE_DATA=FAIL; exit 1; else echo CENTRAL_PUBLIC_NO_PRIVATE_DATA=PASS; fi
# The front door links to the section by name; that label is intended and public. What must
# never appear there is the section's own markup: the tally line or the task rows.
if grep -qE 'class="tally"|class="row ' <<< "$body"; then echo CENTRAL_PUBLIC_LEAK=FAIL; exit 1; else echo CENTRAL_PUBLIC_NO_INSTINCT=PASS; fi
code=$(curl -4sS -o /dev/null -w '%{http_code}' --max-time 10 http://127.0.0.1:47421/v1/device || true)
if [[ "$code" == 401 ]]; then echo CENTRAL_UNAUTHENTICATED_READ_DENIED=PASS; else echo CENTRAL_UNAUTHENTICATED_READ_DENIED=FAIL; exit 1; fi
# The browser password was removed on 24 Dec 2026: the pages answer without any credential.
code=$(status '/?section=overview')
if [[ "$code" == 200 ]]; then echo CENTRAL_OPEN_PAGE=PASS; else echo CENTRAL_OPEN_PAGE=FAIL; exit 1; fi
code=$(status '/?view=projects')
if [[ "$code" == 200 ]]; then echo CENTRAL_OPEN_LIST=PASS; else echo CENTRAL_OPEN_LIST=FAIL; exit 1; fi
instinct=$(curl -4fsS --max-time 10 'http://127.0.0.1:47421/?section=instinct' || true)
if grep -q 'شغل انستكنت' <<< "$instinct"; then echo CENTRAL_INSTINCT_PAGE=PASS; else echo CENTRAL_INSTINCT_PAGE=FAIL; exit 1; fi
if grep -q "$(printf 'bcd17967')" <<< "$instinct"; then echo CENTRAL_INSTINCT_TOKEN_LEAK=FAIL; exit 1; else echo CENTRAL_INSTINCT_NO_TOKEN=PASS; fi
# The owner's three faults, as gates: one tally line that adds up, a page that asks again
# every 60 seconds, and no loader ring.
if grep -q 'http-equiv="refresh" content="60"' <<< "$instinct"; then echo CENTRAL_INSTINCT_REFRESH=PASS; else echo CENTRAL_INSTINCT_REFRESH=FAIL; exit 1; fi
# A restart empties the in-memory report, so right after the switch the page legitimately says
# no report has arrived. Either state is the new build; what must never appear is neither.
if grep -qE 'class="tally"|لسه مافيش تقرير وصل' <<< "$instinct"; then echo CENTRAL_INSTINCT_TALLY=PASS; else echo CENTRAL_INSTINCT_TALLY=FAIL; exit 1; fi
if grep -q 'class="ring"' <<< "$instinct"; then echo CENTRAL_INSTINCT_RING=FAIL; exit 1; else echo CENTRAL_INSTINCT_NO_RING=PASS; fi
code=$(printf 'header = "content-type: application/json"\ndata = "{\\"generated_at\\":\\"2026-01-01T00:00:00Z\\"}"\n' | curl -4sS --config - \
  -o /dev/null -w '%{http_code}' --max-time 10 -X POST http://127.0.0.1:47421/ || true)
if [[ "$code" == 401 ]]; then echo CENTRAL_INSTINCT_PUSH_DENIED=PASS; else echo CENTRAL_INSTINCT_PUSH_DENIED=FAIL; exit 1; fi
code=$(printf 'user = "workspace:%s"\n' "$(token)" | curl -4sS --config - -o /dev/null -w '%{http_code}' --max-time 10 \
  -X POST -H 'content-type: application/json' --data '{"generated_at":"2026-01-01T00:00:00Z"}' http://127.0.0.1:47421/ || true)
if [[ "$code" == 401 ]]; then echo CENTRAL_INSTINCT_WORKSPACE_KEY_REFUSED=PASS; else echo CENTRAL_INSTINCT_WORKSPACE_KEY_REFUSED=FAIL; exit 1; fi
# Monitor v3: each card carries a close form, and each card says when its own state changed.
# The page is public: it must carry the numbers and never a task row. The close form and the
# per-card ages are gone with the titles, on purpose.
if grep -q '<article class="row' <<< "$instinct"; then echo CENTRAL_INSTINCT_TASK_ROWS=FAIL; exit 1; else echo CENTRAL_INSTINCT_NO_TASK_ROWS=PASS; fi
if grep -q 'instinct=closed' <<< "$instinct"; then echo CENTRAL_INSTINCT_CLOSE_FORM_PRESENT=FAIL; exit 1; else echo CENTRAL_INSTINCT_NO_CLOSE_FORM=PASS; fi
# The private detail view: the same page renders task titles and the two copy sentences only for
# a request that carries the private view key. The open page must not carry either, and the
# header it is served with must not even allow the script that view uses.
if grep -q 'data-copy=' <<< "$instinct"; then echo CENTRAL_INSTINCT_COPY_SENTENCES=FAIL; exit 1; else echo CENTRAL_INSTINCT_NO_COPY_SENTENCES=PASS; fi
if curl -4sS -D - -o /dev/null --max-time 10 'http://127.0.0.1:47421/?section=instinct' | grep -qi 'set-cookie:.*instinct_view'; then echo CENTRAL_INSTINCT_COOKIE_ON_PUBLIC=FAIL; exit 1; else echo CENTRAL_INSTINCT_NO_COOKIE_ON_PUBLIC=PASS; fi
if curl -4fsS --max-time 10 -H 'Cookie: instinct_view=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa' 'http://127.0.0.1:47421/?section=instinct' | grep -q 'data-copy='; then echo CENTRAL_INSTINCT_FORGED_COOKIE=FAIL; exit 1; else echo CENTRAL_INSTINCT_FORGED_COOKIE_REFUSED=PASS; fi
if curl -4sS -D - -o /dev/null --max-time 10 'http://127.0.0.1:47421/?section=instinct' | grep -qi 'script-src'; then echo CENTRAL_INSTINCT_PUBLIC_SCRIPT_POLICY=FAIL; exit 1; else echo CENTRAL_INSTINCT_PUBLIC_NO_SCRIPT=PASS; fi
if curl -4fsS --max-time 10 'http://127.0.0.1:47421/?section=instinct&k=wrong-key-wrong-key-wrong-key-wrong-key' | grep -q 'data-copy='; then echo CENTRAL_INSTINCT_WRONG_KEY_LEAK=FAIL; exit 1; else echo CENTRAL_INSTINCT_WRONG_KEY_REFUSED=PASS; fi
code=$(status '/?instinct=actions')
if [[ "$code" == 401 ]]; then echo CENTRAL_INSTINCT_ACTIONS_DENIED=PASS; else echo CENTRAL_INSTINCT_ACTIONS_DENIED=FAIL; exit 1; fi
# Everything that writes from the page needs the view key or the view cookie, and the questions
# queue is for the Instinct credential only. Without them each one is a 401, never a write.
code=$(curl -4sS -o /dev/null -w '%{http_code}' --max-time 10 -X POST \
  -H 'content-type: application/x-www-form-urlencoded' --data 'id=k0000000000000000' \
  'http://127.0.0.1:47421/?instinct=closed' || true)
if [[ "$code" == 401 ]]; then echo CENTRAL_INSTINCT_CLOSE_REFUSED=PASS; else echo CENTRAL_INSTINCT_CLOSE_REFUSED=FAIL; exit 1; fi
code=$(curl -4sS -o /dev/null -w '%{http_code}' --max-time 10 -X POST \
  -H 'content-type: application/x-www-form-urlencoded' --data 'q=test' \
  'http://127.0.0.1:47421/?instinct=ask' || true)
if [[ "$code" == 401 ]]; then echo CENTRAL_INSTINCT_ASK_REFUSED=PASS; else echo CENTRAL_INSTINCT_ASK_REFUSED=FAIL; exit 1; fi
code=$(status '/?instinct=questions')
if [[ "$code" == 401 ]]; then echo CENTRAL_INSTINCT_QUESTIONS_REFUSED=PASS; else echo CENTRAL_INSTINCT_QUESTIONS_REFUSED=FAIL; exit 1; fi

# The ideas page. Same private boundary as the monitor page: without the key it is a locked page
# that carries no rows at all, the push takes the Instinct credential and nothing else, and the
# search renders on the server, so one request proves it.
ideas=$(curl -4fsS --max-time 10 'http://127.0.0.1:47421/?section=ideas' || true)
if grep -q 'أفكار DRVO' <<< "$ideas"; then echo CENTRAL_IDEAS_PAGE=PASS; else echo CENTRAL_IDEAS_PAGE=FAIL; exit 1; fi
if grep -q 'class="idea"' <<< "$ideas"; then echo CENTRAL_IDEAS_PUBLIC_ROWS=FAIL; exit 1; else echo CENTRAL_IDEAS_NO_PUBLIC_ROWS=PASS; fi
code=$(printf 'header = "content-type: application/json"\ndata = "{\"generated_at\":\"2026-01-01T00:00:00Z\",\"rows\":[]}"\n' | curl -4sS --config - \
  -o /dev/null -w '%{http_code}' --max-time 10 -X POST 'http://127.0.0.1:47421/?ideas=push' || true)
if [[ "$code" == 401 ]]; then echo CENTRAL_IDEAS_PUSH_DENIED=PASS; else echo CENTRAL_IDEAS_PUSH_DENIED=FAIL; exit 1; fi
code=$(printf 'user = "workspace:%s"\n' "$(token)" | curl -4sS --config - -o /dev/null -w '%{http_code}' --max-time 10 \
  -X POST -H 'content-type: application/json' --data '{"generated_at":"2026-01-01T00:00:00Z","rows":[]}' 'http://127.0.0.1:47421/?ideas=push' || true)
if [[ "$code" == 401 ]]; then echo CENTRAL_IDEAS_WORKSPACE_KEY_REFUSED=PASS; else echo CENTRAL_IDEAS_WORKSPACE_KEY_REFUSED=FAIL; exit 1; fi
code=$(status '/?ideas=state')
if [[ "$code" == 401 ]]; then echo CENTRAL_IDEAS_STATE_DENIED=PASS; else echo CENTRAL_IDEAS_STATE_DENIED=FAIL; exit 1; fi

systemctl show "$service" -p MemoryCurrent -p TasksCurrent -p NRestarts
df -Pk /opt | awk 'NR==2 {print "DISK_AVAILABLE_KIB_AFTER="$4}'
echo "CENTRAL_RELEASE_COMPLETE=$sha"
