#!/usr/bin/env bash
set -Eeuo pipefail
set +x
umask 077
test "$(id -u)" = 0
[[ "$BUNDLE_SHA" =~ ^[a-f0-9]{64}$ ]]
systemctl is-active --quiet jadwalak-api
exec 9>/run/lock/jadwalak-deploy.lock
flock -n 9
test ! -e /etc/jadwalak/android-signing
test ! -e /var/www/jadwalak/web/downloads/jadwalak.apk
test ! -e /var/www/jadwalak/web/downloads/jadwalak.apk.sha256
test -f /etc/jadwalak/bootstrap-transport.key
[[ "$(df -Pm / | awk 'NR==2{print $4}')" -ge 1024 ]]
stage=$(mktemp -d /opt/jadwalak-apk.XXXXXX)
trap 'rm -rf -- "$stage"' EXIT
timeout 180 cat > "$stage/release.tar"
echo "$BUNDLE_SHA  $stage/release.tar" | sha256sum --check --status
python3 - "$stage/release.tar" <<'PY'
import sys,tarfile
expected={'jadwalak.apk','jadwalak.apk.sha256','signing.cms','SOURCE_SHA','APK_CERT_SHA256'}
with tarfile.open(sys.argv[1]) as f:
    assert {m.name for m in f}==expected and all(m.isfile() for m in f)
PY
mkdir "$stage/release"
tar --no-same-owner --no-same-permissions -xf "$stage/release.tar" -C "$stage/release"
cd "$stage/release"
test "$(cat SOURCE_SHA)" = 7479a5c3179beeacd04e6cea1e640bf2176f2966
sha256sum -c jadwalak.apk.sha256 --status
openssl cms -decrypt -binary -inform DER -in signing.cms -recip /etc/jadwalak/bootstrap-transport.crt -inkey /etc/jadwalak/bootstrap-transport.key -out "$stage/signing.tar"
python3 - "$stage/signing.tar" <<'PY'
import sys,tarfile
with tarfile.open(sys.argv[1]) as f:
    assert {m.name for m in f}=={'release.p12','release-password'} and all(m.isfile() for m in f)
PY
mkdir "$stage/private"
tar --no-same-owner --no-same-permissions -xf "$stage/signing.tar" -C "$stage/private"
# Verify the archived signing certificate without disclosing the signing key.
fingerprint=$(openssl pkcs12 -in "$stage/private/release.p12" -clcerts -nokeys -passin file:"$stage/private/release-password" 2>/dev/null | openssl x509 -noout -fingerprint -sha256 | cut -d= -f2 | tr -d ':' | tr '[:upper:]' '[:lower:]')
test "$fingerprint" = "$(cat APK_CERT_SHA256)"
install -d -m 0700 /etc/jadwalak/android-signing
install -m 0600 "$stage/private/release.p12" "$stage/private/release-password" /etc/jadwalak/android-signing/
install -m 0600 APK_CERT_SHA256 /etc/jadwalak/android-signing/certificate.sha256
echo SIGNING_KEY_CUSTODY_VERIFIED
install -d -m 0755 /var/www/jadwalak/web/downloads
install -m 0644 jadwalak.apk /var/www/jadwalak/web/downloads/jadwalak.apk
install -m 0644 jadwalak.apk.sha256 /var/www/jadwalak/web/downloads/jadwalak.apk.sha256
curl -fsS --max-time 90 https://jadwalak.drvotech.com/downloads/jadwalak.apk -o "$stage/download.apk"
test "$(sha256sum "$stage/download.apk" | cut -d' ' -f1)" = "$(cut -d' ' -f1 jadwalak.apk.sha256)"
test "$(sha256sum /var/www/jadwalak/web/downloads/jadwalak.apk | cut -d' ' -f1)" = "$(cut -d' ' -f1 jadwalak.apk.sha256)"
echo PUBLIC_APK_BYTES_VERIFIED
echo APK_SHA256="$(cut -d' ' -f1 jadwalak.apk.sha256)"
echo CERT_SHA256="$fingerprint"
du -h /var/www/jadwalak/web/downloads/jadwalak.apk
curl -fsS --max-time 15 https://jadwalak.drvotech.com/health | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["status"]==d["database"]=="ok"'
# One-time transport is no longer required after successful admin/bootstrap and key custody.
rm -f -- /etc/jadwalak/bootstrap-transport.key /etc/jadwalak/bootstrap-transport.crt
echo TRANSPORT_KEY_REMOVED
echo APK_PUBLICATION_OK
