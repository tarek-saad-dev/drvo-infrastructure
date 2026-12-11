#!/usr/bin/env bash
# Fixed, reviewed operation: isolated boot of one existing non-active Opal release.
# No service switch, release deletion, payment, CMS or database mutation.
set -Eeuo pipefail
umask 077
cd /
(( EUID == 0 )) || { echo 'OPAL_PROBE_REQUIRES_EXISTING_OPERATOR'; exit 1; }
(( $# == 0 )) || exit 1
repo=/var/www/opal-hotel
reviewed=73a9750d298768d20b86bfe045d2cf48a426dfaf
blob=8afe284a86fd1012826544c82ce505a9148fb2c6
target=31ff7c2884b7877aca8f8d5ccc793cef7a661f5c
path=ops/test-poolside-candidate-runtime.sh
[[ -d "$repo" && ! -L "$repo" && "$(realpath -e "$repo")" == "$repo" ]]
# Refuse changed production topology; no fetching or booting other projects.
[[ "$(systemctl show opal-hotel.service -p WorkingDirectory --value)" == /var/www/opal-releases/10a008a4a08f3b131786a694a35f24a171afef90 ]]
systemctl is-active --quiet opal-hotel.service
[[ -d "/var/www/opal-releases/$target" && ! -L "/var/www/opal-releases/$target" ]]
# Fetch source objects only if necessary, as the existing project user.
if ! runuser -u opalhotel -- git -C "$repo" cat-file -e "$reviewed^{commit}" 2>/dev/null; then
  timeout 60s runuser -u opalhotel -- git -C "$repo" fetch --no-tags origin main >/dev/null 2>&1 || { echo 'OPAL_PROBE_SOURCE_FETCH_FAILED'; exit 1; }
fi
runuser -u opalhotel -- git -C "$repo" cat-file -e "$reviewed^{commit}"
[[ "$(runuser -u opalhotel -- git -C "$repo" rev-parse "$reviewed:$path")" == "$blob" ]]
tmp=$(mktemp /run/opal-reviewed-probe.XXXXXXXX)
trap 'rm -f -- "$tmp"' EXIT
runuser -u opalhotel -- git -C "$repo" show "$reviewed:$path" > "$tmp"
[[ "$(git hash-object --no-filters "$tmp")" == "$blob" ]]
bash -n "$tmp"
printf 'OPAL_PROBE_SCRIPT=%s\nOPAL_PROBE_TARGET=%s\n' "$reviewed" "$target"
# The reviewed script owns the deployment lock and all disposable runtime state.
bash "$tmp" "$target"
echo 'FIXED_OPAL_PROBE_COMPLETE'
