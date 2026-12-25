#!/usr/bin/env python3
"""Stage exact reviewed CUT product flags only. No deployment, restart, SQL write or backup."""
import base64, json, os, pwd, re, shlex, stat, subprocess, sys, tempfile, urllib.request
from collections import namedtuple
from pathlib import Path
import casher_product_scope_preflight as p
PREFIX='drvo casher product config | '
CASHER='tarek-saad-dev/casher'
APP=Path('/home/casher/app')
PIN='docs/casher-product-release-config-pin.json'
ALLOWED=set(p.PRODUCT_FLAGS)|{'CASHER_PRODUCT_TARGET_LEDGER_READ','PRODUCT_TARGET_RELEASE_MODE','PRODUCT_TARGET_RELEASE_SCOPES_JSON'}
ASSIGN=re.compile(rb'^[ \t]*(?:export[ \t]+)?([A-Za-z_][A-Za-z0-9_]*)[ \t]*=')
Snapshot=namedtuple('Snapshot','bytes identity uid gid mode')
def sha(v):return isinstance(v,str) and re.fullmatch('[a-f0-9]{40}',v) is not None
def request(event,c):
    i=event.get('issue',{});m=event.get('comment',{})
    if c.get('repo')!=p.REPO or c.get('ref')!='refs/heads/main' or c.get('actor')!=p.OWNER or c.get('trigger')!=p.OWNER or c.get('event')!='issue_comment' or c.get('attempt')!='1' or not sha(c.get('sha')):raise ValueError()
    if event.get('repository',{}).get('full_name')!=p.REPO or event.get('action')!='created' or event.get('sender',{}).get('login')!=p.OWNER or i.get('number')!=114 or i.get('state')!='open' or i.get('pull_request') is not None or i.get('user',{}).get('login')!=p.OWNER or m.get('author_association')!='OWNER' or m.get('user',{}).get('login')!=p.OWNER or type(m.get('id')) is not int or m['id']<=0:raise ValueError()
    body=m.get('body','')
    if not isinstance(body,str) or not body.startswith(PREFIX):raise ValueError()
    v=body[len(PREFIX):].split(' | ')
    ops={'ACTIVATE CUT PRODUCTS':'activate','PAUSE CUT PRODUCTS':'pause'}
    if len(v)!=4 or v[0] not in ops or v[1]!=c['sha'] or not sha(v[2]) or not re.fullmatch('[1-9][0-9]{0,15}',v[3]):raise ValueError()
    return ops[v[0]],v[2],int(v[3])
def changes(e,tenant,operation,hardening_proven):
    p.policy(e)
    if not hardening_proven or not re.fullmatch('[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}',tenant):raise ValueError()
    # #150's exclusiveScope requirement may only be waived by the independently
    # pinned hardening/deploy/QA checks, never by owner text or a fixture alone.
    if not all(e[k] for k in ('canonicalScope','exactRegistry','productSchema','configScope','prereqs','noConflicts','modeConsistent')):raise ValueError()
    if operation=='pause':
        if e['mode'] not in ('approved','paused') or not e['readersRetained']:raise ValueError()
        return {'PRODUCT_TARGET_RELEASE_MODE':'paused'}
    if operation!='activate' or e['mode'] not in ('off','paused','approved') or (e['mode'] in ('paused','approved') and not e['readersRetained']):raise ValueError()
    return {**{k:'true' for k in p.PRODUCT_FLAGS},'CASHER_PRODUCT_TARGET_LEDGER_READ':'1',
            'PRODUCT_TARGET_RELEASE_SCOPES_JSON':json.dumps([{'tenantId':tenant,'branchId':i} for i in (1,3)],separators=(',',':')),
            'PRODUCT_TARGET_RELEASE_MODE':'approved'}
def edit_config(raw,d):
    if not isinstance(raw,bytes) or not d or not set(d)<=ALLOWED:raise ValueError()
    if any(not isinstance(v,str) or not v or ('\n' in v or '\r' in v or '\x00' in v or '#' in v) for v in d.values()):raise ValueError()
    try:raw.decode('utf-8')
    except UnicodeError:raise ValueError()
    if b'\x00' in raw or b'\r' in raw.replace(b'\r\n',b''):raise ValueError()
    lines=raw.splitlines(keepends=True);new=[];seen=set()
    for line in lines:
        a=ASSIGN.match(line)
        k=a.group(1).decode() if a else None
        if k not in d:new.append(line);continue
        if k in seen:raise ValueError()
        seen.add(k)
        end=b'\r\n' if line.endswith(b'\r\n') else b'\n' if line.endswith(b'\n') else b''
        # Refuse existing target multiline/ambiguous assignment. A separate
        # dotenv semantic check against all non-target keys also runs live.
        val=line[a.end():].rstrip(b'\r\n').strip()
        if val.startswith((b'"',b"'",b'\x60')) and not val.endswith(val[:1]):raise ValueError()
        new.append(k.encode()+b'='+d[k].encode()+end)
    missing=[k for k in d if k not in seen]
    if missing:
        end=b'\r\n' if b'\r\n' in raw else b'\n'
        if raw and not raw.endswith(b'\n'):new.append(end)
        new.extend(k.encode()+b'='+d[k].encode()+end for k in missing)
    return b''.join(new)
def _identity(s):return (s.st_dev,s.st_ino,s.st_mode,s.st_uid,s.st_gid,s.st_nlink,s.st_size,s.st_mtime_ns,s.st_ctime_ns)
def read_protected(file,uid,exact_mode):
    fd=os.open(file,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        s=os.fstat(fd)
        if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or s.st_uid not in ({uid} if exact_mode else {0,uid}) or s.st_size>1024*1024 or (stat.S_IMODE(s.st_mode)!=0o600 if exact_mode else s.st_mode&0o022):raise ValueError()
        with os.fdopen(fd,'rb',closefd=False) as f:raw=f.read(1024*1024+1)
        if len(raw)!=s.st_size or _identity(s)!=_identity(os.fstat(fd)) or _identity(s)!=_identity(os.stat(file,follow_symlinks=False)):raise ValueError()
        return Snapshot(raw,_identity(s),s.st_uid,s.st_gid,stat.S_IMODE(s.st_mode))
    finally:os.close(fd)
def atomic_change(file,before,new,uid):
    current=read_protected(file,uid,True)
    if current!=before:raise ValueError()
    if current.bytes==new:return False
    fd,name=tempfile.mkstemp(prefix='.product-release-',dir=file.parent)
    try:
        os.fchmod(fd,before.mode)
        if os.fstat(fd).st_uid!=before.uid or os.fstat(fd).st_gid!=before.gid:os.fchown(fd,before.uid,before.gid)
        with os.fdopen(fd,'wb',closefd=False) as f:f.write(new);f.flush();os.fsync(f.fileno())
        if read_protected(file,uid,True)!=before:raise ValueError()
        os.replace(name,file)
        dirfd=os.open(file.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(dirfd)
        finally:os.close(dirfd)
        if read_protected(file,uid,True).bytes!=new:raise ValueError()
        return True
    finally:
        os.close(fd)
        try:os.unlink(name)
        except FileNotFoundError:pass
def validate_pin(pin,release,qa):
    keys={'releaseSha','hardeningPr','hardeningHead','qaHead','qaRun','qaWorkflow','qaJob','qaFiles'}
    if not isinstance(pin,dict) or set(pin)!=keys or release!=pin.get('releaseSha') or qa!=pin.get('qaRun') or not all(sha(pin.get(k)) for k in ('releaseSha','hardeningHead','qaHead')):raise ValueError()
    if type(pin['hardeningPr']) is not int or pin['hardeningPr']<=816 or type(pin['qaRun']) is not int or pin['qaRun']<=0 or not re.fullmatch(r'\.github/workflows/[A-Za-z0-9_-]+\.yml',pin['qaWorkflow']) or not isinstance(pin['qaJob'],str) or not pin['qaJob'] or not isinstance(pin['qaFiles'],list) or not pin['qaFiles'] or any(not isinstance(v,str) for v in pin['qaFiles']):raise ValueError()
    return pin
def api(path,token=None):
    h={'User-Agent':'casher-product-release-fixed','Accept':'application/vnd.github+json'}
    if token:h['Authorization']='Bearer '+token
    with urllib.request.urlopen(urllib.request.Request('https://api.github.com/repos/'+CASHER+path,headers=h),timeout=15) as response:return json.loads(response.read(4*1024*1024))
def verify_main(release,token=None):
    if api('/git/ref/heads/main',token).get('object',{}).get('sha')!=release:raise ValueError()
def verify_release(pin,token):
    release=pin['releaseSha'];verify_main(release,token)
    pr=api('/pulls/'+str(pin['hardeningPr']),token)
    if pr.get('merged') is not True or pr.get('merge_commit_sha')!=release or pr.get('head',{}).get('sha')!=pin['hardeningHead'] or pr.get('head',{}).get('repo',{}).get('full_name')!=CASHER or pr.get('base',{}).get('ref')!='main':raise ValueError()
    qa=api('/actions/runs/'+str(pin['qaRun']),token)
    if qa.get('id')!=pin['qaRun'] or qa.get('head_repository',{}).get('full_name')!=CASHER or qa.get('head_sha')!=pin['qaHead'] or qa.get('path','').split('@')[0]!=pin['qaWorkflow'] or qa.get('status')!='completed' or qa.get('conclusion')!='success' or qa.get('event')!='push' or qa.get('run_attempt')!=1:raise ValueError()
    jobs=api('/actions/runs/'+str(pin['qaRun'])+'/jobs?per_page=100',token).get('jobs',[])
    if not any(j.get('name')==pin['qaJob'] and j.get('conclusion')=='success' for j in jobs):raise ValueError()
    diff=api('/compare/'+pin['hardeningHead']+'...'+pin['qaHead'],token)
    if diff.get('status')!='ahead' or diff.get('behind_by')!=0 or sorted(f.get('filename') for f in diff.get('files',[]))!=sorted(pin['qaFiles']):raise ValueError()
    # Compare actual Git trees, not a path count or a merge message.
    source=api('/git/commits/'+pin['hardeningHead'],token).get('tree',{}).get('sha')
    deployed=api('/git/commits/'+release,token).get('tree',{}).get('sha')
    if not sha(source) or deployed!=source:raise ValueError()
    runs=api('/actions/workflows/deploy-vps.yml/runs?branch=main&per_page=30',token).get('workflow_runs',[])
    if any(r.get('head_branch')=='main' and r.get('status')!='completed' for r in runs):raise ValueError()
    latest=next((r for r in runs if r.get('head_branch')=='main'),None)
    if not latest or latest.get('head_sha')!=release or latest.get('conclusion')!='success' or latest.get('status')!='completed' or latest.get('path','').split('@')[0]!='.github/workflows/deploy-vps.yml':raise ValueError()
    verify_main(release,token)
def as_app(args,input=None,timeout=45):
    r=subprocess.run(['/usr/sbin/runuser','-u','casher','--','/usr/bin/env','-i','PATH=/usr/local/bin:/usr/bin:/bin','LANG=C.UTF-8','HOME=/home/casher',*args],cwd=APP,input=input,capture_output=True,timeout=timeout)
    if r.returncode:raise ValueError()
    return r.stdout
def capacity_ready():
    # Same free-space/inode floor as sanctioned deploy; avoid staging while
    # the host is under obvious memory/CPU pressure, no cleanup or restart.
    for target in (APP,Path('/tmp'),Path('/home/casher')):
        v=os.statvfs(target)
        if v.f_bavail*v.f_frsize<8*1024**3 or v.f_favail<100000:raise ValueError()
    free=re.search(r'^MemAvailable:\s+(\d+) kB    if os.geteuid()!=0 or APP.resolve()!=APP or not APP.is_dir():raise ValueError()
    for name in ('.git','.next','.next/BUILD_ID'):
        target=APP/name
        if target.is_symlink() or not target.exists():raise ValueError()
    if as_app(['/usr/bin/git','rev-parse','HEAD']).decode().strip()!=release:raise ValueError()
    as_app(['/usr/bin/git','diff','--quiet']);as_app(['/usr/bin/git','diff','--cached','--quiet'])
    def svc(arg):
        s=subprocess.run(['/usr/bin/systemctl',*arg],capture_output=True,text=True,timeout=6)
        if s.returncode:raise ValueError()
        return s.stdout.strip()
    svc(['is-active','--quiet','casher'])
    if svc(['show','casher','-p','User','--value'])!='casher':raise ValueError()
    for url in ('http://127.0.0.1:3000/login','http://127.0.0.1:3000/api/health/ready'):
        c=subprocess.run(['/usr/bin/curl','--silent','--show-error','--max-time','8','--output','/dev/null','--write-out','%{http_code}',url],capture_output=True,text=True,timeout=10)
        if c.returncode or c.stdout!='200':raise ValueError()
SEMANTIC=r"""
const fs=require('fs'),dotenv=require('dotenv'), x=JSON.parse(fs.readFileSync(0,'utf8'));
const before=dotenv.parse(Buffer.from(x.before,'base64')),after=dotenv.parse(Buffer.from(x.after,'base64'));
for(const key of new Set([...Object.keys(before),...Object.keys(after)])){
 if(Object.hasOwn(x.changed,key)){if(after[key]!==x.changed[key])process.exit(1);}
 else if(before[key]!==after[key])process.exit(1);
}
for(const key of Object.keys(x.changed))if(after[key]!==x.changed[key])process.exit(1);
process.stdout.write('OK');
"""
def semantic_check(before,new,d):
    val={'before':base64.b64encode(before).decode(),'after':base64.b64encode(new).decode(),'changed':d}
    if as_app(['/usr/bin/node','-e',SEMANTIC],json.dumps(val).encode(),timeout=10)!=b'OK':raise ValueError()
def preflight(uid):
    # Guard all files parsed by the previously reviewed #150 code; keep their
    # snapshots to detect any concurrent edit before atomic replacement.
    snapshots={}
    for name in ('.env','.env.local','.env.production','.env.production.local'):
        path=APP/name
        try:snapshots[name]=read_protected(path,uid,name=='.env.local')
        except FileNotFoundError:
            if name=='.env.local':raise ValueError()
            snapshots[name]=None
    # One exact same read-only query and policy from #150. Tenant kept only in
    # memory inside the VPS; all externally printed results are booleans.
    marker='process.stdout.write(JSON.stringify(result));'
    if p.NODE.count(marker)!=1:raise ValueError()
    node=p.NODE.replace(marker,'process.stdout.write(JSON.stringify({...result,tenant:id}));')
    evidence=json.loads(as_app(['/usr/bin/node','-e',node],json.dumps(p.SQL).encode()))
    tenant=evidence.pop('tenant')
    p.policy(evidence)
    return evidence,tenant,snapshots
def unchanged(snapshots,uid):
    for name,old in snapshots.items():
        try:new=read_protected(APP/name,uid,name=='.env.local')
        except FileNotFoundError:new=None
        if new!=old:raise ValueError()
def remote(op,release,qa,pin):
    validate_pin(pin,release,qa)
    if op not in ('activate','pause'):raise ValueError()
    uid=pwd.getpwnam('casher').pw_uid
    # No administrator command from the event; exact fixed action only.
    runtime_ready(release);verify_main(release)
    e,tenant,snapshots=preflight(uid)
    d=changes(e,tenant,op,True);old=snapshots['.env.local']
    new=edit_config(old.bytes,d);semantic_check(old.bytes,new,d)
    verify_main(release);runtime_ready(release);unchanged(snapshots,uid)
    print('CASHER_PRODUCT_CONFIG_ATOMIC_WRITE_ENTERING_NO_RETRY',flush=True)
    changed=atomic_change(APP/'.env.local',old,new,uid)
    print(json.dumps(dict(status='CASHER_PRODUCT_CONFIG_STAGED_REDEPLOY_REQUIRED',operation=op,releaseSha=release,qaRun=qa,changed=changed,scopedHardeningVerified=True,unrelatedConfigPreserved=True,readersRetained=True,needsSanctionedDeploy=True),sort_keys=True),flush=True)
def live():
    c={k:os.environ[v] for k,v in dict(repo='GITHUB_REPOSITORY',ref='GITHUB_REF',actor='GITHUB_ACTOR',trigger='GITHUB_TRIGGERING_ACTOR',event='GITHUB_EVENT_NAME',attempt='GITHUB_RUN_ATTEMPT',sha='GITHUB_SHA').items()}
    op,release,qa=request(json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text()),c)
    pin=validate_pin(json.loads(Path(PIN).read_text()),release,qa)
    verify_release(pin,os.environ.pop('GH_TOKEN',None))
    print('CASHER_PRODUCT_EXACT_HARDENED_DEPLOY_AND_QA_VERIFIED',flush=True)
    host=os.environ.pop('VPS_HOST');private=os.environ.pop('VPS_SSH_KEY');pinned=os.environ.pop('VPS_KNOWN_HOSTS')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.-]*',host) or not private or not pinned:raise ValueError()
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as d:
        key=Path(d)/'key';pins=Path(d)/'pins'
        key.write_text(private+'\n');pins.write_text(pinned+'\n');key.chmod(0o600);pins.chmod(0o600)
        enc=lambda path:base64.b64encode(path.read_bytes()).decode()
        source='import base64,sys,types;m=types.ModuleType("casher_product_scope_preflight");sys.modules[m.__name__]=m;exec(compile(base64.b64decode("'+enc(Path(__file__).with_name('casher_product_scope_preflight.py'))+'"),"preflight","exec"),m.__dict__);exec(compile(base64.b64decode("'+enc(Path(__file__))+'"),"scoped-release","exec"))'
        payload=base64.b64encode(json.dumps(pin).encode()).decode()
        command='admin python3 -B -c '+shlex.quote(source)+' --remote '+op+' '+release+' '+str(qa)+' '+payload
        ssh=['ssh','-T','-F','/dev/null','-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(pins),'-o','ConnectTimeout=15','-i',str(key),'drvo-automation@'+host,command]
        # No retry: a lost result may follow a successful atomic replacement.
        r=subprocess.run(ssh,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,timeout=175)
        proof=None
        for line in r.stdout.splitlines():
            if line=='CASHER_PRODUCT_CONFIG_ATOMIC_WRITE_ENTERING_NO_RETRY':print(line,flush=True)
            elif line.startswith('{'):
                try:
                    v=json.loads(line)
                    expected=dict(status='CASHER_PRODUCT_CONFIG_STAGED_REDEPLOY_REQUIRED',operation=op,releaseSha=release,qaRun=qa,changed=v.get('changed'),scopedHardeningVerified=True,unrelatedConfigPreserved=True,readersRetained=True,needsSanctionedDeploy=True)
                    if type(v.get('changed')) is bool and v==expected:proof=v
                except Exception:pass
        if r.returncode or proof is None:raise ValueError()
        print(json.dumps(proof,sort_keys=True),flush=True)
if __name__=='__main__':
    try:
        if sys.argv[1:]==['--live']:live()
        elif len(sys.argv)==6 and sys.argv[1]=='--remote':remote(sys.argv[2],sys.argv[3],int(sys.argv[4]),json.loads(base64.b64decode(sys.argv[5],validate=True)))
        else:raise ValueError()
    except Exception:
        print('CASHER_PRODUCT_CONFIG_REFUSED',file=sys.stderr,flush=True)
        raise SystemExit(1)
,Path('/proc/meminfo').read_text(),re.M)
    if not free or int(free[1])<2*1024**2 or os.getloadavg()[0]>2*max(1,os.cpu_count() or 1):raise ValueError()
def runtime_ready(release):
    capacity_ready()
    if os.geteuid()!=0 or APP.resolve()!=APP or not APP.is_dir():raise ValueError()
    for name in ('.git','.next','.next/BUILD_ID'):
        target=APP/name
        if target.is_symlink() or not target.exists():raise ValueError()
    if as_app(['/usr/bin/git','rev-parse','HEAD']).decode().strip()!=release:raise ValueError()
    as_app(['/usr/bin/git','diff','--quiet']);as_app(['/usr/bin/git','diff','--cached','--quiet'])
    def svc(arg):
        s=subprocess.run(['/usr/bin/systemctl',*arg],capture_output=True,text=True,timeout=6)
        if s.returncode:raise ValueError()
        return s.stdout.strip()
    svc(['is-active','--quiet','casher'])
    if svc(['show','casher','-p','User','--value'])!='casher':raise ValueError()
    for url in ('http://127.0.0.1:3000/login','http://127.0.0.1:3000/api/health/ready'):
        c=subprocess.run(['/usr/bin/curl','--silent','--show-error','--max-time','8','--output','/dev/null','--write-out','%{http_code}',url],capture_output=True,text=True,timeout=10)
        if c.returncode or c.stdout!='200':raise ValueError()
SEMANTIC=r"""
const fs=require('fs'),dotenv=require('dotenv'), x=JSON.parse(fs.readFileSync(0,'utf8'));
const before=dotenv.parse(Buffer.from(x.before,'base64')),after=dotenv.parse(Buffer.from(x.after,'base64'));
for(const key of new Set([...Object.keys(before),...Object.keys(after)])){
 if(Object.hasOwn(x.changed,key)){if(after[key]!==x.changed[key])process.exit(1);}
 else if(before[key]!==after[key])process.exit(1);
}
for(const key of Object.keys(x.changed))if(after[key]!==x.changed[key])process.exit(1);
process.stdout.write('OK');
"""
def semantic_check(before,new,d):
    val={'before':base64.b64encode(before).decode(),'after':base64.b64encode(new).decode(),'changed':d}
    if as_app(['/usr/bin/node','-e',SEMANTIC],json.dumps(val).encode(),timeout=10)!=b'OK':raise ValueError()
def preflight(uid):
    # Guard all files parsed by the previously reviewed #150 code; keep their
    # snapshots to detect any concurrent edit before atomic replacement.
    snapshots={}
    for name in ('.env','.env.local','.env.production','.env.production.local'):
        path=APP/name
        try:snapshots[name]=read_protected(path,uid,name=='.env.local')
        except FileNotFoundError:
            if name=='.env.local':raise ValueError()
            snapshots[name]=None
    # One exact same read-only query and policy from #150. Tenant kept only in
    # memory inside the VPS; all externally printed results are booleans.
    marker='process.stdout.write(JSON.stringify(result));'
    if p.NODE.count(marker)!=1:raise ValueError()
    node=p.NODE.replace(marker,'process.stdout.write(JSON.stringify({...result,tenant:id}));')
    evidence=json.loads(as_app(['/usr/bin/node','-e',node],json.dumps(p.SQL).encode()))
    tenant=evidence.pop('tenant')
    p.policy(evidence)
    return evidence,tenant,snapshots
def unchanged(snapshots,uid):
    for name,old in snapshots.items():
        try:new=read_protected(APP/name,uid,name=='.env.local')
        except FileNotFoundError:new=None
        if new!=old:raise ValueError()
def remote(op,release,qa,pin):
    validate_pin(pin,release,qa)
    if op not in ('activate','pause'):raise ValueError()
    uid=pwd.getpwnam('casher').pw_uid
    # No administrator command from the event; exact fixed action only.
    runtime_ready(release);verify_main(release)
    e,tenant,snapshots=preflight(uid)
    d=changes(e,tenant,op,True);old=snapshots['.env.local']
    new=edit_config(old.bytes,d);semantic_check(old.bytes,new,d)
    verify_main(release);runtime_ready(release);unchanged(snapshots,uid)
    print('CASHER_PRODUCT_CONFIG_ATOMIC_WRITE_ENTERING_NO_RETRY',flush=True)
    changed=atomic_change(APP/'.env.local',old,new,uid)
    print(json.dumps(dict(status='CASHER_PRODUCT_CONFIG_STAGED_REDEPLOY_REQUIRED',operation=op,releaseSha=release,qaRun=qa,changed=changed,scopedHardeningVerified=True,unrelatedConfigPreserved=True,readersRetained=True,needsSanctionedDeploy=True),sort_keys=True),flush=True)
def live():
    c={k:os.environ[v] for k,v in dict(repo='GITHUB_REPOSITORY',ref='GITHUB_REF',actor='GITHUB_ACTOR',trigger='GITHUB_TRIGGERING_ACTOR',event='GITHUB_EVENT_NAME',attempt='GITHUB_RUN_ATTEMPT',sha='GITHUB_SHA').items()}
    op,release,qa=request(json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text()),c)
    pin=validate_pin(json.loads(Path(PIN).read_text()),release,qa)
    verify_release(pin,os.environ.pop('GH_TOKEN',None))
    print('CASHER_PRODUCT_EXACT_HARDENED_DEPLOY_AND_QA_VERIFIED',flush=True)
    host=os.environ.pop('VPS_HOST');private=os.environ.pop('VPS_SSH_KEY');pinned=os.environ.pop('VPS_KNOWN_HOSTS')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.-]*',host) or not private or not pinned:raise ValueError()
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as d:
        key=Path(d)/'key';pins=Path(d)/'pins'
        key.write_text(private+'\n');pins.write_text(pinned+'\n');key.chmod(0o600);pins.chmod(0o600)
        enc=lambda path:base64.b64encode(path.read_bytes()).decode()
        source='import base64,sys,types;m=types.ModuleType("casher_product_scope_preflight");sys.modules[m.__name__]=m;exec(compile(base64.b64decode("'+enc(Path(__file__).with_name('casher_product_scope_preflight.py'))+'"),"preflight","exec"),m.__dict__);exec(compile(base64.b64decode("'+enc(Path(__file__))+'"),"scoped-release","exec"))'
        payload=base64.b64encode(json.dumps(pin).encode()).decode()
        command='admin python3 -B -c '+shlex.quote(source)+' --remote '+op+' '+release+' '+str(qa)+' '+payload
        ssh=['ssh','-T','-F','/dev/null','-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(pins),'-o','ConnectTimeout=15','-i',str(key),'drvo-automation@'+host,command]
        # No retry: a lost result may follow a successful atomic replacement.
        r=subprocess.run(ssh,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,timeout=175)
        proof=None
        for line in r.stdout.splitlines():
            if line=='CASHER_PRODUCT_CONFIG_ATOMIC_WRITE_ENTERING_NO_RETRY':print(line,flush=True)
            elif line.startswith('{'):
                try:
                    v=json.loads(line)
                    expected=dict(status='CASHER_PRODUCT_CONFIG_STAGED_REDEPLOY_REQUIRED',operation=op,releaseSha=release,qaRun=qa,changed=v.get('changed'),scopedHardeningVerified=True,unrelatedConfigPreserved=True,readersRetained=True,needsSanctionedDeploy=True)
                    if type(v.get('changed')) is bool and v==expected:proof=v
                except Exception:pass
        if r.returncode or proof is None:raise ValueError()
        print(json.dumps(proof,sort_keys=True),flush=True)
if __name__=='__main__':
    try:
        if sys.argv[1:]==['--live']:live()
        elif len(sys.argv)==6 and sys.argv[1]=='--remote':remote(sys.argv[2],sys.argv[3],int(sys.argv[4]),json.loads(base64.b64decode(sys.argv[5],validate=True)))
        else:raise ValueError()
    except Exception:
        print('CASHER_PRODUCT_CONFIG_REFUSED',file=sys.stderr,flush=True)
        raise SystemExit(1)
