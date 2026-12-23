#!/usr/bin/env bash
set -Eeuo pipefail
set +x
umask 077
cd /
((EUID == 0 && $# == 0))
[[ "${new_hash:-}" =~ ^[a-f0-9]{64}$ ]]
root=/opt/drvo-instinct-bridge
release="$root/release"
key="$release/admin-key.sha256"
service=drvo-instinct-bridge.service
state=/var/lib/drvo-instinct-bridge
exec 9>/run/lock/drvo-instinct-stage.lock
flock -n 9
[[ -d "$release" && ! -L "$release" && -f "$key" && ! -L "$key" ]]
[[ "$(stat -c %U "$key")" == root && "$(stat -c %G "$key")" == drvo-instinct ]]
grep -Eq '^[a-f0-9]{64}$' "$key"
[[ -f "$state/setup-complete" && -s "$state/telegram.session" && -s "$state/whatsapp/creds.json" ]]
systemctl is-active --quiet "$service"
systemctl is-enabled --quiet "$service"
[[ "$(systemctl show "$service" -p User --value)" == drvo-instinct ]]
old_hash=$(<"$key")
write_key(){
 local hash="$1" tmp
 tmp=$(mktemp "$release/.admin-key.XXXXXXXX")
 printf '%s\n' "$hash" > "$tmp"
 chown root:drvo-instinct "$tmp"
 chmod 0640 "$tmp"
 mv -T -- "$tmp" "$key"
}
ready(){
 local inv
 for _ in $(seq 1 30); do
  if systemctl is-active --quiet "$service"; then
   inv=$(systemctl show "$service" -p InvocationID --value)
   if [[ "$inv" =~ ^[a-f0-9]{32}$ ]] && journalctl "_SYSTEMD_INVOCATION_ID=$inv" --no-pager -o cat | grep -Fx '[bridge] ready' >/dev/null && curl -fsS --max-time 5 http://127.0.0.1:18440/ | grep -q 'DRVO Connect'; then return 0; fi
  fi
  sleep 2
 done
 return 1
}
changed=false
rollback(){
 local rc=$?
 trap - EXIT
 if ((rc != 0)) && [[ "$changed" == true ]]; then
  write_key "$old_hash"
  systemctl restart "$service"
  ready || { echo ADMIN_ROTATION_ROLLBACK_FAILED; exit 1; }
  echo ADMIN_ROTATION_ROLLBACK_VERIFIED
 fi
 exit "$rc"
}
trap rollback EXIT
if [[ "$old_hash" != "$new_hash" ]]; then
 changed=true
 write_key "$new_hash"
 systemctl restart "$service"
fi
ready
[[ "$(cat "$key")" == "$new_hash" ]]
echo ADMIN_ROTATION_RUNTIME_VERIFIED
