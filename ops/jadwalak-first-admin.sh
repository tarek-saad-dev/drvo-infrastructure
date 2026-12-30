#!/usr/bin/env bash
set -Eeuo pipefail
set +x
umask 077
test "$(id -u)" = 0
test -f /etc/jadwalak/bootstrap-transport.key
systemctl is-active --quiet jadwalak-api
exec 9>/run/lock/jadwalak-deploy.lock
flock -n 9
tmp=$(mktemp -d /run/jadwalak-admin.XXXXXX)
trap 'rm -rf -- "$tmp"' EXIT
printf '%s' 'MIICcQYJKoZIhvcNAQcDoIICYjCCAl4CAQAxggHZMIIB1QIBADA9MCUxIzAhBgNVBAMMGmphZHdhbGFrLXJlbGVhc2UtdHJhbnNwb3J0AhQV2IwWfg00grDrFrSs6oiITL8MozANBgkqhkiG9w0BAQEFAASCAYCHNFTIPeErw5oWsTVmfL/Zy6yLo/5x/fN7kQRAVuvedSZcVcCaUNUl+n2whr1qlWrawhp/lXK7nW3CLJtOV+cwE367RT/9j0xYerB6Bm5ToAVldN4+IibdS5XuMmEfVs+LSwGFh+pS5sjQKXotkr1LJU6gwWzCv3FfhDeymU0i+8Za+DWQgkBrYQQwt8OQ7IIZukrN2qs5l1x1BPLVzZlaG0THhwCJpaQIzx6650wgZoKREe2mzx2CLF2mOnChuYoOLILgIvkf5a0gslnglwxFvLt2dxWWd2xeheWZItvUv8P6GDz6k2aIOZVVBbkRPhwUKDKeoybbRSUQDHTShYVtqw+pDIm2edvQYf3mEG5bHml/3IiwCSObv7JQ46RNtI9a9S7ylou3UCEHd8S/BrJZ4Zynf0jOj4J/yIanNFIpa/38zN0vzRJ94aw2GPWkJMvZa6W6NU+oLI0n6S2bnoN4fPrRrvCKOpgRV2Main9Tu53/YbOa1dzKVa7QlRdWJ2gwfAYJKoZIhvcNAQcBMB0GCWCGSAFlAwQBKgQQtt/LE8vIpiJIufak75Uat4BQG0Op0F2AwWj+9cPKPMNwvuK81/Atle+IlDPSPWyoiHCqbp8Q/GBSLgL5/SMZfjplNSHMBrSLyB+IAJgwU2a5+R2dZfpfETGuJZnfaqlTEfQ=' | base64 -d > "$tmp/payload.cms"
openssl cms -decrypt -binary -inform DER -in "$tmp/payload.cms" -recip /etc/jadwalak/bootstrap-transport.crt -inkey /etc/jadwalak/bootstrap-transport.key -out "$tmp/admin.json"
python3 - "$tmp/admin.json" <<'PY'
import base64,hashlib,json,re,secrets,subprocess,sys,urllib.request,uuid
try:
    payload=json.load(open(sys.argv[1]))
    phone=payload['phone']; password=payload['password']
    assert re.fullmatch(r'\+20[0-9]{10}',phone)
    assert 20 <= len(password) <= 80 and re.fullmatch(r'[A-Za-z0-9_-]+', password)
    salt=secrets.token_bytes(16)
    b64=lambda b:base64.b64encode(b).decode()
    hashed='pbkdf2$100000$'+b64(salt)+'$'+b64(hashlib.pbkdf2_hmac('sha256',password.encode(),salt,100000,32))
    # Bootstrap already succeeded in the preceding verified run. Do not recreate or change the account.
    query=f"SELECT password_hash FROM account WHERE phone_e164='{phone}' AND role='admin' AND is_active"
    proc=subprocess.run(['runuser','-u','postgres','--','psql','-XAt','-v','ON_ERROR_STOP=1','-d','jadwalak_prod'],input=query,text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True)
    parts=proc.stdout.strip().split('$')
    assert len(parts)==4 and parts[0]=='pbkdf2'
    assert secrets.compare_digest(base64.b64decode(parts[3]),hashlib.pbkdf2_hmac('sha256',password.encode(),base64.b64decode(parts[2]),int(parts[1]),32))
    print('EXISTING_ADMIN_CREDENTIAL_VERIFIED')
    # Revoke only the test login from the previous run, never delete a session.
    revoke=f"""UPDATE user_session SET revoked_at=now() WHERE revoked_at IS NULL AND account_id=(SELECT id FROM account WHERE phone_e164='{phone}') AND created_at BETWEEN '2026-12-30T20:14:20Z' AND '2026-12-30T20:14:40Z';"""
    proc=subprocess.run(['runuser','-u','postgres','--','psql','-X','-v','ON_ERROR_STOP=1','-d','jadwalak_prod'],input=revoke,text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True)
    def req(path, data, token=None):
        h={'Content-Type':'application/json','Idempotency-Key':str(uuid.uuid4())}
        if token: h['Authorization']='Bearer '+token
        return urllib.request.urlopen(urllib.request.Request('https://jadwalak.drvotech.com/v1'+path,data=json.dumps(data).encode(),headers=h,method='POST'),timeout=20)
    with req('/auth/login',{'phone':phone,'password':password}) as response:
        session=json.load(response)
    assert session['identity']['role']=='admin' and session['accessToken']
    print('HTTPS_ADMIN_LOGIN_VERIFIED')
    with req('/auth/logout',{},session['accessToken']) as response:
        assert 200 <= response.status < 300
    print('TEST_SESSION_LOGGED_OUT')
except Exception as ex:
    print('ADMIN_BOOTSTRAP_OR_LOGIN_FAILED',type(ex).__name__)
    sys.exit(1)
PY
