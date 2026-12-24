#!/usr/bin/env bash
# Ephemeral OS isolation acceptance: two synthetic accounts, no provider network or credentials.
set -Eeuo pipefail
set +x
umask 077
export PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin
((EUID==0 && $#==1))
[[ "$1" =~ ^[a-f0-9]{40}$ ]]
systemctl is-active --quiet drvo-connect-preview.service
systemctl is-active --quiet drvo-instinct-bridge.service
exec 9>/run/lock/drvo-connect-preview.lock
flock -n 9
awk '/^MemAvailable:/ {print "MEM_AVAILABLE_KIB="$2;if($2<524288)exit 1}' /proc/meminfo
nonce=$(od -An -N6 -tx1 /dev/urandom | tr -d ' \n')
[[ "$nonce" =~ ^[a-f0-9]{12}$ ]]
a=drvo-connect-iso-a-$nonce
b=drvo-connect-iso-b-$nonce
[[ ! -e /run/$a && ! -e /run/$b ]]
cleanup(){
 local rc=$?
 trap - EXIT
 systemctl stop "$a.service" "$b.service" >/dev/null 2>&1 || true
 for _ in $(seq 1 10);do
  if [[ ! -e /run/$a && ! -e /run/$b ]] && ! systemctl is-active --quiet "$a.service" && ! systemctl is-active --quiet "$b.service";then
   echo CONNECT_ISOLATION_TEMP_UNITS_CLEANED;exit "$rc"
  fi
  sleep 1
 done
 echo CONNECT_ISOLATION_CLEANUP_FAILED;exit 1
}
trap cleanup EXIT
start(){
 local me=$1 peer=$2
 systemd-run --quiet --collect --unit="$me" \
  --property=DynamicUser=yes --property="RuntimeDirectory=$me" --property=RuntimeDirectoryMode=0700 \
  --property=NoNewPrivileges=yes --property=PrivateTmp=yes --property=PrivateNetwork=yes \
  --property=ProtectSystem=strict --property=ProtectHome=yes --property=UMask=0077 \
  --property=MemoryMax=64M --property=TasksMax=12 --property=CPUQuota=10% --property=RuntimeMaxSec=45s \
  --property="InaccessiblePaths=-/var/lib/drvo-connect-preview -/var/lib/drvo-instinct-bridge" \
  /bin/bash -euc '
   own=$RUNTIME_DIRECTORY; peer=$1
   printf "synthetic-session" > "$own/marker"
   [[ "$(stat -c %a "$own")" == 700 && "$(stat -c %a "$own/marker")" == 600 ]]
   for _ in $(seq 1 20);do [[ -e "$own/go" ]] && break;sleep 1;done
   [[ -e "$own/go" ]]
   [[ ! -r "$peer/marker" && ! -w "$peer" && ! -r /var/lib/drvo-connect-preview/control.sqlite && ! -r /var/lib/drvo-instinct-bridge/telegram.session ]]
   # The peer marker exists according to the trusted root coordinator, but cannot be read here.
   printf "passed" > "$own/result"
   sleep 10
  ' _ "/run/$peer"
}
start "$a" "$b"
start "$b" "$a"
for _ in $(seq 1 15);do
 [[ -f /run/$a/marker && -f /run/$b/marker ]] && break
 sleep 1
done
[[ -f /run/$a/marker && -f /run/$b/marker ]]
ua=$(stat -c %u "/run/$a"); ub=$(stat -c %u "/run/$b")
[[ "$ua" != "$ub" && "$ua" != 0 && "$ub" != 0 ]]
[[ "$(stat -c %u "/run/$a/marker")" == "$ua" && "$(stat -c %u "/run/$b/marker")" == "$ub" ]]
# Root only signals after both markers and identities are independently verified.
touch "/run/$a/go" "/run/$b/go"
for _ in $(seq 1 15);do
 [[ -f /run/$a/result && -f /run/$b/result ]] && break
 sleep 1
done
[[ "$(cat "/run/$a/result")" == passed && "$(cat "/run/$b/result")" == passed ]]
systemctl is-active --quiet drvo-connect-preview.service
systemctl is-active --quiet drvo-instinct-bridge.service
echo CONNECT_ISOLATION_DISTINCT_OS_IDENTITIES_VERIFIED
echo CONNECT_ISOLATION_CROSS_TENANT_AND_CONTROL_STATE_DENIED
