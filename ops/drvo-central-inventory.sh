#!/usr/bin/env bash
# Read-only inventory of the DRVO central checkout (agents.drvotech.com).
# Runs as root through the existing drvo-automation admin gateway with no arguments and no stdin.
# It reads and reports. It never checks out, never restarts, never writes anything: its only
# purpose is to say which commit the server is actually running, so the next release can pin it.
set -Eeuo pipefail
set +x
cd /
(( EUID == 0 && $# == 0 ))
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

root=/opt/drvo
service=drvo-central.service

if [[ -d "$root/.git" ]]; then
  echo "CENTRAL_CHECKOUT_HEAD=$(git -C "$root" rev-parse HEAD)"
  echo "CENTRAL_CHECKOUT_REF=$(git -C "$root" rev-parse --abbrev-ref HEAD)"
  echo "CENTRAL_CHECKOUT_DIRTY_FILES=$(git -C "$root" status --porcelain | wc -l)"
  echo "CENTRAL_CHECKOUT_SUBJECT=$(git -C "$root" log -1 --format=%s)"
else
  echo CENTRAL_CHECKOUT_MISSING
fi
echo "CENTRAL_SERVICE_STATE=$(systemctl is-active "$service" 2>/dev/null || true)"
systemctl show "$service" -p ActiveEnterTimestamp -p ExecMainStartTimestamp 2>/dev/null || true
echo CENTRAL_INVENTORY_COMPLETE
