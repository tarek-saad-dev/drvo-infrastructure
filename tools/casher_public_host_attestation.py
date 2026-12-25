#!/usr/bin/env python3
"""Only native server PUBLIC host keys, matched to preexisting pinned trust."""
import base64, json, os, re, shlex, struct, subprocess, tempfile
from pathlib import Path

OWNER = 'tarek-saad-dev'
REPO = OWNER + '/drvo-infrastructure'
PREFIX = 'drvo casher host public key attestation | APPROVE READ ONLY PUBLIC HOST KEY ATTESTATION | '
SUPPORTED = frozenset(('ssh-ed25519','ssh-rsa','ecdsa-sha2-nistp256','ecdsa-sha2-nistp384','ecdsa-sha2-nistp521'))
HOSTS = ('/etc/ssh/ssh_host_ed25519_key.pub','/etc/ssh/ssh_host_rsa_key.pub','/etc/ssh/ssh_host_ecdsa_key.pub')
REMOTE = '\n'.join(['from pathlib import Path', 'for name in '+repr(HOSTS)+':', ' p=Path(name)', ' if p.is_file():', '  parts=p.read_text().split()', '  if len(parts)>=2: print(parts[0],parts[1])'])

def approve(event, ctx):
    issue=event.get('issue',{}); comment=event.get('comment',{})
    sha=ctx.get('sha','')
    if ctx.get('repo')!=REPO or ctx.get('ref')!='refs/heads/main' or ctx.get('actor')!=OWNER or ctx.get('trigger')!=OWNER or ctx.get('event')!='issue_comment' or ctx.get('attempt')!='1' or not re.fullmatch('[a-f0-9]{40}',sha):raise ValueError()
    if event.get('repository',{}).get('full_name')!=REPO or event.get('sender',{}).get('login')!=OWNER or event.get('action')!='created' or issue.get('number')!=114 or issue.get('state')!='open' or issue.get('pull_request') is not None or issue.get('user',{}).get('login')!=OWNER or comment.get('author_association')!='OWNER' or comment.get('user',{}).get('login')!=OWNER or type(comment.get('id')) is not int or comment['id']<=0 or comment.get('body')!=PREFIX+sha:raise ValueError()

def public_key(alg, wire):
    if alg not in SUPPORTED or not re.fullmatch(r'[A-Za-z0-9+/]{1,8192}={0,2}',wire):raise ValueError()
    b=base64.b64decode(wire,validate=True)
    if len(b)<8:raise ValueError()
    n=struct.unpack('>I',b[:4])[0]
    if b[4:4+n]!=alg.encode() or n+4>=len(b):raise ValueError()
    return alg,wire

def verified_native_keys(pins, native):
    if len(pins)>65536 or len(native)>65536:raise ValueError()
    allowed=set()
    for raw in pins.splitlines():
        if raw.startswith('#') or not raw.strip():continue
        parts=raw.split()
        # Only direct pinned host keys (not certificate authority or revoked records).
        if len(parts)<3 or parts[0].startswith('@'):raise ValueError()
        allowed.add(public_key(parts[1],parts[2]))
    proven=set()
    for raw in native.splitlines():
        parts=raw.split()
        if len(parts)!=2:raise ValueError()
        key=public_key(*parts)
        if key in allowed:proven.add(key)
    if not proven:raise ValueError()
    return sorted(proven)

def read_live():
    ctx={k:os.environ[v] for k,v in dict(repo='GITHUB_REPOSITORY',ref='GITHUB_REF',actor='GITHUB_ACTOR',trigger='GITHUB_TRIGGERING_ACTOR',event='GITHUB_EVENT_NAME',attempt='GITHUB_RUN_ATTEMPT',sha='GITHUB_SHA').items()}
    approve(json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text()),ctx)
    host=os.environ.pop('VPS_HOST'); private=os.environ.pop('VPS_SSH_KEY'); pinned=os.environ.pop('VPS_KNOWN_HOSTS')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.-]*',host) or not private or not pinned:raise ValueError()
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as t:
        keys=Path(t)/'key'; pins=Path(t)/'known_hosts'
        keys.write_text(private+'\n');pins.write_text(pinned+'\n')
        keys.chmod(0o600);pins.chmod(0o600)
        matching=subprocess.run(['ssh-keygen','-F',host,'-f',str(pins)],capture_output=True,text=True,timeout=5,check=True).stdout
        # Exact read-only command; no private SSH host keys, DB, application files,
        # or credential outputs. Strict transport identity uses the existing pins.
        command='admin python3 -B -c '+shlex.quote(REMOTE)
        call=['ssh','-T','-F','/dev/null','-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(pins),'-o','ConnectTimeout=15','-i',str(keys),'drvo-automation@'+host,command]
        result=subprocess.run(call,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,timeout=25)
        if result.returncode==255:
            result=subprocess.run(call,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,timeout=25)
        if result.returncode:raise ValueError()
        verified=verified_native_keys(matching,result.stdout)
    # Public key from the native .pub file, not the GitHub secret; no host mapping.
    print(json.dumps(dict(status='CASHER_NATIVE_PUBLIC_HOST_KEY_ATTESTED',keys=[dict(algorithm=a,publicKey=k) for a,k in verified]),sort_keys=True),flush=True)

def fixture():
    def wire(alg, value):
        a=alg.encode();return base64.b64encode(struct.pack('>I',len(a))+a+struct.pack('>I',32)+bytes([value])*32).decode()
    a='ssh-ed25519';k=wire(a,1);other=wire(a,2)
    assert verified_native_keys('# found\n|1|hash|hash '+a+' '+k+'\n',a+' '+k+'\n')==[(a,k)]
    for pins,native in [('host '+a+' '+k,a+' '+other),('@revoked host '+a+' '+k,a+' '+k),('host '+a+' '+k,a+' '+k+'\nprivate leak'),('host '+a+' '+k,'ssh-rsa '+k)]:
        try:verified_native_keys(pins,native);raise AssertionError('unproved native key accepted')
        except ValueError:pass
    sha='a'*40;ctx=dict(repo=REPO,ref='refs/heads/main',actor=OWNER,trigger=OWNER,event='issue_comment',attempt='1',sha=sha)
    e=dict(repository=dict(full_name=REPO),sender=dict(login=OWNER),action='created',issue=dict(number=114,state='open',user=dict(login=OWNER)),comment=dict(id=1,author_association='OWNER',user=dict(login=OWNER),body=PREFIX+sha))
    approve(e,ctx)
    for key,value in [('actor','other'),('attempt','2'),('sha','b'*40),('event','pull_request')]:
        try:approve(e,{**ctx,key:value});raise AssertionError('unapproved request accepted')
        except ValueError:pass
    print('PUBLIC_HOST_ATTESTATION_FIXTURE=PASS')

if __name__=='__main__':
    import sys
    try:
        if sys.argv[1:]==['--fixture']:fixture()
        elif sys.argv[1:]==['--live']:read_live()
        else:raise ValueError()
    except Exception:
        print('PUBLIC_HOST_ATTESTATION_REFUSED',file=sys.stderr)
        raise SystemExit(1)
