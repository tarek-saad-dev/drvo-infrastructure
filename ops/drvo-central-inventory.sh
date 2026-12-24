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
# The monitor's closed-card state, read only: does the file exist, who owns it, how big,
# and how many entries it holds.
state=/var/lib/drvo-central/instinct-closed.json
if [[ -f "$state" ]]; then
  echo "CENTRAL_STATE_FILE=$(stat -c '%s bytes owner=%U mode=%a' "$state")"
  echo "CENTRAL_STATE_ENTRIES=$(grep -o '"title"' "$state" | wc -l)"
  echo "CENTRAL_STATE_TITLES=$(grep -o '"title":"[^"]*"' "$state" | head -5 | tr '\n' ';')"
else
  echo CENTRAL_STATE_FILE_MISSING
fi
echo CENTRAL_INVENTORY_COMPLETE
