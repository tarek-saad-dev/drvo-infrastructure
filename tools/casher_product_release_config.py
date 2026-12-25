#!/usr/bin/env python3
"""Stage exact reviewed CUT product flags only. No deployment, restart, SQL write or backup."""
import base64, hashlib, json, os, pwd, re, shlex, stat, subprocess, sys, tempfile, threading, time, urllib.error, urllib.request
from collections import namedtuple
from pathlib import Path
import casher_product_scope_preflight as p
PREFIX='drvo casher product config | '
CASHER='tarek-saad-dev/casher'
APP=Path('/home/casher/app')
PIN='docs/casher-product-release-config-pin.json'
RECEIPT_DIR=Path('/var/lib/drvo-casher-product-release')
ALLOWED=set(p.PRODUCT_FLAGS)|{'CASHER_PRODUCT_TARGET_LEDGER_READ','PRODUCT_TARGET_RELEASE_MODE','PRODUCT_TARGET_RELEASE_SCOPES_JSON'}
ASSIGN=re.compile(rb'^[ \t]*(?:export[ \t]+)?([A-Za-z_][A-Za-z0-9_]*)[ \t]*=')
Snapshot=namedtuple('Snapshot','bytes identity uid gid mode')
STAGES={'VPS-RUNTIME_CAPACITY_VERIFIED','VPS-RUNTIME_CHECKOUT_VERIFIED','VPS-RUNTIME_BUILD_VERIFIED','VPS-RUNTIME_SERVICE_VERIFIED','VPS-RUNTIME_HEALTH_VERIFIED','VPS-PROTECTED_CONFIG_FILES_VERIFIED','VPS-RECEIPT_DIR_VERIFIED','OWNER_REQUEST_VERIFIED','EXACT_PIN_VERIFIED','CURRENT_MAIN_VERIFIED','HARDENING_PR_VERIFIED','SIGNED_QA_RUN_VERIFIED','SIGNED_QA_JOB_VERIFIED','QA_ONLY_DIFF_VERIFIED','HARDENING_TREE_VERIFIED','RECEIPT_DIFF_VERIFIED','LATEST_DEPLOY_VERIFIED','VPS-EXACT_RUNTIME_VERIFIED','VPS-CANONICAL_SCOPE_AND_PREREQS_VERIFIED','VPS-DOTENV_SEMANTICS_VERIFIED','VPS-FINAL_RECHECK_VERIFIED'}
def stage(s):
    if s not in STAGES:raise ValueError()
    print('CASHER_PRODUCT_CONFIG_STAGE='+s,flush=True)
def sha(v):return isinstance(v,str) and re.fullmatch('[a-f0-9]{40}',v) is not None
def request(event,c):
    i=event.get('issue',{});m=event.get('comment',{})
    if c.get('repo')!=p.REPO or c.get('ref')!='refs/heads/main' or c.get('actor')!=p.OWNER or c.get('trigger')!=p.OWNER or c.get('event')!='issue_comment' or c.get('attempt')!='1' or not sha(c.get('sha')):raise ValueError()
    if event.get('repository',{}).get('full_name')!=p.REPO or event.get('action')!='created' or event.get('sender',{}).get('login')!=p.OWNER or i.get('number')!=114 or i.get('state')!='open' or i.get('pull_request') is not None or i.get('user',{}).get('login')!=p.OWNER or m.get('author_association')!='OWNER' or m.get('user',{}).get('login')!=p.OWNER or type(m.get('id')) is not int or m['id']<=0:raise ValueError()
    body=m.get('body','')
    if not isinstance(body,str) or not body.startswith(PREFIX):raise ValueError()
    v=body[len(PREFIX):].split(' | ')
    ops={'ACTIVATE CUT PRODUCTS':'activate','PAUSE CUT PRODUCTS':'pause','VERIFY CUT PRODUCTS':'verify'}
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
    keys={'releaseSha','hardeningPr','hardeningHead','hardeningMergeSha','qaHead','qaRun','qaWorkflow','qaJob','qaFiles'}
    if not isinstance(pin,dict) or set(pin)!=keys or release!=pin.get('releaseSha') or qa!=pin.get('qaRun') or not all(sha(pin.get(k)) for k in ('releaseSha','hardeningHead','hardeningMergeSha','qaHead')):raise ValueError()
    if type(pin['hardeningPr']) is not int or pin['hardeningPr']<=816 or type(pin['qaRun']) is not int or pin['qaRun']<=0 or not re.fullmatch(r'\.github/workflows/[A-Za-z0-9_-]+\.yml',pin['qaWorkflow']) or not isinstance(pin['qaJob'],str) or not pin['qaJob'] or not isinstance(pin['qaFiles'],list) or not pin['qaFiles'] or any(not isinstance(v,str) for v in pin['qaFiles']):raise ValueError()
    return pin
def api(path,token=None):
    h={'User-Agent':'casher-product-release-fixed','Accept':'application/vnd.github+json'}
    if token:h['Authorization']='Bearer '+token
    try:
        with urllib.request.urlopen(urllib.request.Request('https://api.github.com/repos/'+CASHER+path,headers=h),timeout=15) as response:return json.loads(response.read(4*1024*1024))
    except urllib.error.HTTPError as e:
        if 400<=e.code<=599:print('CASHER_PRODUCT_CONFIG_API_HTTP='+str(e.code),flush=True)
        raise ValueError()
def verify_main(release,token=None):
    if api('/git/ref/heads/main',token).get('object',{}).get('sha')!=release:raise ValueError()
def verify_scope_proof(pin,token):
    release=pin['releaseSha'];merged=pin['hardeningMergeSha'];verify_main(release,token);stage('CURRENT_MAIN_VERIFIED')
    pr=api('/pulls/'+str(pin['hardeningPr']),token)
    if pr.get('merged') is not True or pr.get('merge_commit_sha')!=merged or pr.get('head',{}).get('sha')!=pin['hardeningHead'] or pr.get('head',{}).get('repo',{}).get('full_name')!=CASHER or pr.get('base',{}).get('ref')!='main':raise ValueError()
    stage('HARDENING_PR_VERIFIED')
    qa=api('/actions/runs/'+str(pin['qaRun']),token)
    if qa.get('id')!=pin['qaRun'] or qa.get('head_repository',{}).get('full_name')!=CASHER or qa.get('head_sha')!=pin['qaHead'] or qa.get('path','').split('@')[0]!=pin['qaWorkflow'] or qa.get('status')!='completed' or qa.get('conclusion')!='success' or qa.get('event')!='push' or qa.get('run_attempt')!=1:raise ValueError()
    stage('SIGNED_QA_RUN_VERIFIED')
    jobs=api('/actions/runs/'+str(pin['qaRun'])+'/jobs?per_page=100',token).get('jobs',[])
    if not any(j.get('name')==pin['qaJob'] and j.get('conclusion')=='success' for j in jobs):raise ValueError()
    stage('SIGNED_QA_JOB_VERIFIED')
    diff=api('/compare/'+pin['hardeningHead']+'...'+pin['qaHead'],token)
    if diff.get('status')!='ahead' or diff.get('behind_by')!=0 or sorted(f.get('filename') for f in diff.get('files',[]))!=sorted(pin['qaFiles']):raise ValueError()
    stage('QA_ONLY_DIFF_VERIFIED')
    # Compare actual Git trees, not a path count or a merge message.
    source=api('/git/commits/'+pin['hardeningHead'],token).get('tree',{}).get('sha')
    deployed=api('/git/commits/'+merged,token).get('tree',{}).get('sha')
    if not sha(source) or deployed!=source:raise ValueError()
    stage('HARDENING_TREE_VERIFIED')
    # A separately reviewed docs-only receipt can trigger the established
    # main push deployment when workflow_dispatch is unavailable. This one
    # literal non-runtime path is the only permitted post-hardening diff.
    if release!=merged:
        receipt=api('/compare/'+merged+'...'+release,token)
        if receipt.get('status')!='ahead' or receipt.get('behind_by')!=0 or len(receipt.get('files',[]))!=1 or receipt['files'][0].get('filename')!='docs/accounting/product-release-rollout-receipt.md' or receipt['files'][0].get('status') not in ('added','modified'):raise ValueError()
    stage('RECEIPT_DIFF_VERIFIED')
    verify_main(release,token)
def verify_release(pin,token,operation='activate'):
    verify_scope_proof(pin,token)
    release=pin['releaseSha'];merged=pin['hardeningMergeSha']
    runs=api('/actions/workflows/deploy-vps.yml/runs?branch=main&per_page=30',token).get('workflow_runs',[])
    if any(r.get('head_branch')=='main' and r.get('status')!='completed' for r in runs):raise ValueError()
    latest=next((r for r in runs if r.get('head_branch')=='main'),None)
    good=lambda r: r and r.get('conclusion')=='success' and r.get('status')=='completed' and r.get('path','').split('@')[0]=='.github/workflows/deploy-vps.yml'
    if operation in ('activate','verify'):
        if not good(latest) or latest.get('head_sha')!=release:raise ValueError()
    elif operation=='pause':
        # A failed receipt deploy must not prevent fail-safe pause. Require
        # proof hardening had successfully deployed before any activation.
        if not any(good(r) and r.get('head_sha') in (merged,release) for r in runs):raise ValueError()
    else:raise ValueError()
    verify_main(release,token);stage('LATEST_DEPLOY_VERIFIED')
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
    free=re.search(r'^MemAvailable:\s+(\d+) kB$',Path('/proc/meminfo').read_text(),re.M)
    if not free or int(free[1])<2*1024**2 or os.getloadavg()[0]>2*max(1,os.cpu_count() or 1):raise ValueError()
def runtime_ready(release,operation='activate',merged=None):
    if operation=='activate':capacity_ready();stage('VPS-RUNTIME_CAPACITY_VERIFIED')
    if os.geteuid()!=0 or APP.resolve()!=APP or not APP.is_dir():raise ValueError()
    for name in (('.git','.next','.next/BUILD_ID') if operation in ('activate','verify') else ('.git',)):
        target=APP/name
        if target.is_symlink() or not target.exists():raise ValueError()
    stage('VPS-RUNTIME_BUILD_VERIFIED')
    head=as_app(['/usr/bin/git','rev-parse','HEAD']).decode().strip()
    if head not in ((release,) if operation in ('activate','verify') else (release,merged)):raise ValueError()
    as_app(['/usr/bin/git','diff','--quiet']);as_app(['/usr/bin/git','diff','--cached','--quiet']);stage('VPS-RUNTIME_CHECKOUT_VERIFIED')
    def svc(arg):
        s=subprocess.run(['/usr/bin/systemctl',*arg],capture_output=True,text=True,timeout=6)
        if s.returncode:raise ValueError()
        return s.stdout.strip()
    if operation in ('activate','verify'):svc(['is-active','--quiet','casher'])
    if svc(['show','casher','-p','User','--value'])!='casher':raise ValueError()
    stage('VPS-RUNTIME_SERVICE_VERIFIED')
    for url in (('http://127.0.0.1:3000/login','http://127.0.0.1:3000/api/health/ready') if operation in ('activate','verify') else ()):
        c=subprocess.run(['/usr/bin/curl','--silent','--show-error','--max-time','8','--output','/dev/null','--write-out','%{http_code}',url],capture_output=True,text=True,timeout=10)
        if c.returncode or c.stdout!='200':raise ValueError()
    if operation in ('activate','verify'):stage('VPS-RUNTIME_HEALTH_VERIFIED')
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
    stage('VPS-PROTECTED_CONFIG_FILES_VERIFIED')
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
def receipt_dir(create=False):
    parent=RECEIPT_DIR.parent
    if parent.resolve()!=parent or parent.stat().st_uid!=0 or parent.stat().st_mode&0o022:raise ValueError()
    if create:
        try:RECEIPT_DIR.mkdir(mode=0o700)
        except FileExistsError:pass
    s=RECEIPT_DIR.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid!=0 or stat.S_IMODE(s.st_mode)!=0o700:raise ValueError()
    return RECEIPT_DIR
def product_values(raw):
    vals={}
    for line in raw.splitlines():
        a=ASSIGN.match(line)
        if not a:continue
        key=a.group(1).decode()
        if key not in ALLOWED:continue
        if key in vals or not line.startswith(key.encode()+b'='):raise ValueError()
        vals[key]=line[len(key)+1:].decode('utf-8')
    if set(vals)!=ALLOWED or vals['PRODUCT_TARGET_RELEASE_MODE'] not in ('approved','paused') or vals['CASHER_PRODUCT_TARGET_LEDGER_READ']!='1' or any(vals[k]!='true' for k in p.PRODUCT_FLAGS):raise ValueError()
    scopes=json.loads(vals['PRODUCT_TARGET_RELEASE_SCOPES_JSON'])
    if not isinstance(scopes,list) or len(scopes)!=2 or any(not isinstance(x,dict) or set(x)!={'tenantId','branchId'} for x in scopes):raise ValueError()
    if not re.fullmatch('[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}',str(scopes[0]['tenantId'])) or scopes[0]['tenantId']!=scopes[1]['tenantId'] or [x['branchId'] for x in scopes]!=[1,3]:raise ValueError()
    return vals
def product_digest(raw):
    return hashlib.sha256(json.dumps(product_values(raw),sort_keys=True,separators=(',',':')).encode()).hexdigest()
def stage_receipt(pin,raw,mode,stage_ns):
    if mode not in ('approved','paused') or product_values(raw)['PRODUCT_TARGET_RELEASE_MODE']!=mode or type(stage_ns) is not int or stage_ns<=0:raise ValueError()
    return dict(hardeningMergeSha=pin['hardeningMergeSha'],qaRun=pin['qaRun'],releaseSha=pin['releaseSha'],mode=mode,configSha256=hashlib.sha256(raw).hexdigest(),productConfigSha256=product_digest(raw),stagedUtcNs=stage_ns)
def load_stage_receipt(pin,raw=None):
    # Root-only metadata receipt, never a config copy or backup. Existing
    # records must have the exact schema, hardening identity and source hash.
    d=receipt_dir()
    o=json.loads(read_protected(d/'receipt.json',0,True).bytes)
    if set(o)!={'hardeningMergeSha','qaRun','releaseSha','mode','configSha256','productConfigSha256','stagedUtcNs'} or o['hardeningMergeSha']!=pin['hardeningMergeSha'] or o['qaRun']!=pin['qaRun'] or not sha(o['releaseSha']) or o['mode'] not in ('approved','paused') or not re.fullmatch('[a-f0-9]{64}',o['configSha256']) or not re.fullmatch('[a-f0-9]{64}',o['productConfigSha256']) or type(o['stagedUtcNs']) is not int or not 0<o['stagedUtcNs']<=time.time_ns():raise ValueError()
    if raw is not None and (hashlib.sha256(raw).hexdigest()!=o['configSha256'] or product_digest(raw)!=o['productConfigSha256']):raise ValueError()
    return o
def persist_stage_receipt(pin,raw,mode,stage_ns):
    d=receipt_dir();path=d/'receipt.json'
    data=json.dumps(stage_receipt(pin,raw,mode,stage_ns),sort_keys=True,separators=(',',':')).encode()
    # Existing receipt must be a protected regular root-only file; no secret
    # values and no duplicate config. Use atomic replacement + fsync.
    try:old=read_protected(path,0,True)
    except FileNotFoundError:old=None
    if old is not None:
        atomic_change(path,old,data,0);return
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    try:
        if os.write(fd,data)!=len(data):raise ValueError()
        os.fsync(fd)
    finally:os.close(fd)
    dirfd=os.open(d,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(dirfd)
    finally:os.close(dirfd)
def fallback_pause_bytes(raw,receipt,pin):
    # Safe reduction only. The prior exact whole-file hash proves immutable
    # canonical dotenv bytes and all prior semantic/scope/readers checks.
    if receipt!=stage_receipt(pin|{'releaseSha':receipt.get('releaseSha')},raw,receipt.get('mode'),receipt.get('stagedUtcNs')):raise ValueError()
    before=b'PRODUCT_TARGET_RELEASE_MODE='+receipt['mode'].encode()
    if sum(x.rstrip(b'\r\n')==before for x in raw.splitlines(keepends=True))!=1:raise ValueError()
    after=edit_config(raw,{'PRODUCT_TARGET_RELEASE_MODE':'paused'})
    if after!=raw.replace(before,b'PRODUCT_TARGET_RELEASE_MODE=paused',1):raise ValueError()
    return after
def service_main_pid():
    r=subprocess.run(['/usr/bin/systemctl','show','casher','-p','MainPID','--value'],capture_output=True,text=True,timeout=6)
    if r.returncode or not re.fullmatch('[1-9][0-9]*',r.stdout.strip()):raise ValueError()
    return int(r.stdout.strip())
def actual_runtime_evidence(pin,e,tenant,raw):
    # No signed session fabrication. Verify service start and built artifact
    # after protected staging, actual unauthenticated refusal and health.
    r=load_stage_receipt(pin)
    if e['mode']!=r['mode'] or not e['readersRetained']:raise ValueError()
    expected=changes(e,tenant,'activate',True);expected['PRODUCT_TARGET_RELEASE_MODE']=e['mode']
    full_hash_matches=hashlib.sha256(raw).hexdigest()==r['configSha256']
    # Sanctioned deploy may add an unrelated generated secret. Prove exact
    # prior canonical staged product values, not just a similar scope/mode.
    if product_values(raw)!=expected or product_digest(raw)!=r['productConfigSha256']:raise ValueError()
    pid=service_main_pid();proc=Path('/proc')/str(pid)
    uid=pwd.getpwnam('casher').pw_uid
    if proc.stat().st_uid!=uid:raise ValueError()
    s=(proc/'stat').read_text();fields=s[s.rfind(')')+2:].split()
    start=int(fields[19])/os.sysconf('SC_CLK_TCK')
    uptime=float(Path('/proc/uptime').read_text().split()[0])
    start_ns=time.time_ns()-int((uptime-start)*1e9)
    if start_ns<=r['stagedUtcNs'] or (APP/'.next/BUILD_ID').stat().st_mtime_ns<=r['stagedUtcNs']:raise ValueError()
    # Only compare fixed product keys inside process; never print values,
    # entire environment, tenant identity, credentials or raw API body.
    seen={}
    for kv in (proc/'environ').read_bytes().split(b'\x00'):
        if b'=' not in kv:continue
        k,v=kv.split(b'=',1)
        try:key=k.decode('ascii')
        except UnicodeError:continue
        if key in expected:
            if key in seen:raise ValueError()
            seen[key]=v.decode('utf-8')
    # Scope JSON may be inherited from an env file with equivalent whitespace.
    for key,val in seen.items():
        if key=='PRODUCT_TARGET_RELEASE_SCOPES_JSON':
            if json.loads(val)!=json.loads(expected[key]):raise ValueError()
        elif val!=expected[key]:raise ValueError()
    for branch in (1,3):
        url='http://127.0.0.1:3000/api/sales/product-target-availability?expectedBranchId='+str(branch)
        c=subprocess.run(['/usr/bin/curl','--silent','--show-error','--max-time','8','--output','/dev/null','--write-out','%{http_code}',url],capture_output=True,text=True,timeout=10)
        if c.returncode or c.stdout not in ('401','403'):raise ValueError()
    if pid!=service_main_pid():raise ValueError()
    return dict(status='CASHER_PRODUCT_CONFIG_DEPLOYED_READ_ONLY_VERIFIED',releaseSha=pin['releaseSha'],qaRun=pin['qaRun'],mode=e['mode'],canonicalBranchesVerified=True,readersRetained=True,healthReady=True,exactStagedProductConfigVerified=True,fullConfigHashMatches=full_hash_matches,runtimeStartAfterConfig=True,buildAfterConfig=True,explicitRuntimeEnvKeysMatched=len(seen),explicitRuntimeEnvComplete=len(seen)==len(expected),unauthenticatedBothBranchesDenied=True,signedProductionCapabilityVerified=False)
def remote(op,release,qa,pin):
    validate_pin(pin,release,qa)
    if op not in ('activate','pause','verify'):raise ValueError()
    uid=pwd.getpwnam('casher').pw_uid
    runtime_ready(release,op,pin['hardeningMergeSha']);verify_main(release)
    stage('VPS-EXACT_RUNTIME_VERIFIED')
    if op=='verify':
        e,tenant,snapshots=preflight(uid)
        changes(e,tenant,'activate',True)
        proof=actual_runtime_evidence(pin,e,tenant,snapshots['.env.local'].bytes)
        unchanged(snapshots,uid);verify_main(release)
        print(json.dumps(proof,sort_keys=True),flush=True)
        return
    receipt_dir(create=True);stage('VPS-RECEIPT_DIR_VERIFIED')
    try:load_stage_receipt(pin)
    except FileNotFoundError:pass
    fallback=False
    try:
        e,tenant,snapshots=preflight(uid)
    except Exception:
        if op!='pause':raise
        # Only when prior authenticated stage bytes exactly match durable
        # protected receipt. No activation or reader change via this path.
        old=read_protected(APP/'.env.local',uid,True)
        receipt=load_stage_receipt(pin,old.bytes)
        new=fallback_pause_bytes(old.bytes,receipt,pin)
        fallback=True
    else:
        d=changes(e,tenant,op,True);old=snapshots['.env.local'];stage('VPS-CANONICAL_SCOPE_AND_PREREQS_VERIFIED')
        new=edit_config(old.bytes,d);semantic_check(old.bytes,new,d);stage('VPS-DOTENV_SEMANTICS_VERIFIED')
    verify_main(release);runtime_ready(release,op,pin['hardeningMergeSha'])
    if fallback:
        if read_protected(APP/'.env.local',uid,True)!=old:raise ValueError()
        load_stage_receipt(pin,old.bytes)
        print('CASHER_PRODUCT_CONFIG_HASH_BOUND_PAUSE_ONLY',flush=True)
    else:unchanged(snapshots,uid)
    stage('VPS-FINAL_RECHECK_VERIFIED')
    print('CASHER_PRODUCT_CONFIG_ATOMIC_WRITE_ENTERING_NO_RETRY',flush=True)
    # Verify complete canonical product flag set before publishing bytes.
    stage_receipt(pin,new,'approved' if op=='activate' else 'paused',time.time_ns())
    changed=atomic_change(APP/'.env.local',old,new,uid)
    persist_stage_receipt(pin,new,'approved' if op=='activate' else 'paused',time.time_ns())
    print(json.dumps(dict(status='CASHER_PRODUCT_CONFIG_STAGED_REDEPLOY_REQUIRED',operation=op,releaseSha=release,qaRun=qa,changed=changed,scopedHardeningVerified=True,unrelatedConfigPreserved=True,readersRetained=True,needsSanctionedDeploy=True),sort_keys=True),flush=True)
# Same one-session fail-closed transport as the reviewed recovery operator.
# Remote code cannot reach any mutation until the runner has seen its marker
# and explicitly acknowledges on this exact session. Never retry past marker.
TRANSPORT_READY=b'CASHER_PRODUCT_CONFIG_REMOTE_READY_NO_MUTATION\n'
TRANSPORT_ACK=b'CASHER_PRODUCT_CONFIG_ACK_FIXED_OPERATION\n'
MAX_LINE=8192
class PreflightConnectTimeout(ValueError):pass
def transport_diag(stream,observed):
    while True:
        raw=stream.readline(MAX_LINE+1)
        if not raw:return
        if len(raw)>MAX_LINE:
            while raw and not raw.endswith(b'\n'):raw=stream.readline(MAX_LINE+1)
            continue
        raw=raw.rstrip(b'\r\n')
        if re.fullmatch(rb'ssh: connect to host [^\r\n]+ port [0-9]{1,5}: Connection timed out',raw):
            observed.add('SSH_CONNECT_TIMEOUT')
            print('CASHER_PRODUCT_CONFIG_SSH_CONNECT_TIMEOUT',flush=True)
        elif raw==b'CASHER_PRODUCT_CONFIG_REFUSED':
            print('CASHER_PRODUCT_CONFIG_REMOTE_REFUSED',flush=True)
def remote_handshake(op,release,qa,pin):
    validate_pin(pin,release,qa)
    if op not in ('activate','pause','verify') or os.geteuid()!=0:raise ValueError()
    # No config file read/write, directory creation, SQL, network mutation or
    # process restart before ACK. EOF or unexpected frame is a refusal.
    sys.stdout.buffer.write(TRANSPORT_READY);sys.stdout.buffer.flush()
    if sys.stdin.buffer.readline(MAX_LINE+1)!=TRANSPORT_ACK:raise ValueError()
    remote(op,release,qa,pin)
def transport(ssh):
    print('CASHER_PRODUCT_CONFIG_SSH_CONNECTING_NO_MUTATION',flush=True)
    with subprocess.Popen(ssh,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as proc:
        observed=set()
        diag=threading.Thread(target=transport_diag,args=(proc.stderr,observed),daemon=True)
        diag.start()
        try:
            marker=proc.stdout.readline(MAX_LINE+1)
            if not marker:
                # Only exact OpenSSH connect-timeout, exit255, EOF before
                # marker and no ACK ever sent permits one retry.
                try:rc=proc.wait(timeout=2)
                except subprocess.TimeoutExpired:raise ValueError()
                diag.join(timeout=2)
                if rc==255 and not diag.is_alive() and 'SSH_CONNECT_TIMEOUT' in observed:raise PreflightConnectTimeout()
                raise ValueError()
            if marker!=TRANSPORT_READY:raise ValueError()
            print('CASHER_PRODUCT_CONFIG_REMOTE_MARKER_VERIFIED_ACK_NO_RETRY',flush=True)
            proc.stdin.write(TRANSPORT_ACK);proc.stdin.flush();proc.stdin.close()
            # Bound output and keep only known diagnostic/prevalidated proof
            # lines for later handling. Unknown output is discarded.
            lines=[];size=0
            while True:
                raw=proc.stdout.readline(MAX_LINE+1)
                if not raw:break
                if len(raw)>MAX_LINE:
                    while raw and not raw.endswith(b'\n'):raw=proc.stdout.readline(MAX_LINE+1)
                    continue
                line=raw.rstrip(b'\r\n').decode('utf-8',errors='replace')
                if line in ('CASHER_PRODUCT_CONFIG_ATOMIC_WRITE_ENTERING_NO_RETRY','CASHER_PRODUCT_CONFIG_HASH_BOUND_PAUSE_ONLY') or (line.startswith('CASHER_PRODUCT_CONFIG_STAGE=') and line.split('=',1)[1] in STAGES) or re.fullmatch(r'CASHER_PRODUCT_CONFIG_API_HTTP=[45][0-9]{2}',line) or line.startswith('{'):
                    size+=len(raw)
                    if size>65536:raise ValueError()
                    lines.append(line)
            rc=proc.wait(timeout=10);diag.join(timeout=2)
            return subprocess.CompletedProcess(ssh,rc,stdout='\n'.join(lines))
        finally:
            if proc.poll() is None:proc.kill();proc.wait(timeout=10)
            diag.join(timeout=2)
def run_session(ssh):
    try:return transport(ssh)
    except PreflightConnectTimeout:
        print('CASHER_PRODUCT_CONFIG_ONE_PRE_MARKER_CONNECT_TIMEOUT_RETRY',flush=True)
        return transport(ssh)
def live():
    c={k:os.environ[v] for k,v in dict(repo='GITHUB_REPOSITORY',ref='GITHUB_REF',actor='GITHUB_ACTOR',trigger='GITHUB_TRIGGERING_ACTOR',event='GITHUB_EVENT_NAME',attempt='GITHUB_RUN_ATTEMPT',sha='GITHUB_SHA').items()}
    op,release,qa=request(json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text()),c)
    stage('OWNER_REQUEST_VERIFIED')
    pin=validate_pin(json.loads(Path(PIN).read_text()),release,qa);stage('EXACT_PIN_VERIFIED')
    verify_release(pin,os.environ.pop('GH_TOKEN',None),op)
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
        ssh=['timeout','175s','ssh','-T','-F','/dev/null','-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(pins),'-o','ConnectTimeout=15','-i',str(key),'drvo-automation@'+host,command]
        # One retry only for exact SSH timeout before the remote handshake.
        r=run_session(ssh)
        proof=None
        for line in r.stdout.splitlines():
            if line in ('CASHER_PRODUCT_CONFIG_ATOMIC_WRITE_ENTERING_NO_RETRY','CASHER_PRODUCT_CONFIG_HASH_BOUND_PAUSE_ONLY'):print(line,flush=True)
            elif line.startswith('CASHER_PRODUCT_CONFIG_STAGE=') and line.split('=',1)[1] in STAGES:print(line,flush=True)
            elif re.fullmatch(r'CASHER_PRODUCT_CONFIG_API_HTTP=[45][0-9]{2}',line):print(line,flush=True)
            elif line.startswith('{'):
                try:
                    v=json.loads(line)
                    expected=dict(status='CASHER_PRODUCT_CONFIG_STAGED_REDEPLOY_REQUIRED',operation=op,releaseSha=release,qaRun=qa,changed=v.get('changed'),scopedHardeningVerified=True,unrelatedConfigPreserved=True,readersRetained=True,needsSanctionedDeploy=True)
                    if op=='verify':
                        n=v.get('explicitRuntimeEnvKeysMatched')
                        expected=dict(status='CASHER_PRODUCT_CONFIG_DEPLOYED_READ_ONLY_VERIFIED',releaseSha=release,qaRun=qa,mode=v.get('mode'),canonicalBranchesVerified=True,readersRetained=True,healthReady=True,exactStagedProductConfigVerified=True,fullConfigHashMatches=v.get('fullConfigHashMatches'),runtimeStartAfterConfig=True,buildAfterConfig=True,explicitRuntimeEnvKeysMatched=n,explicitRuntimeEnvComplete=n==len(ALLOWED),unauthenticatedBothBranchesDenied=True,signedProductionCapabilityVerified=False)
                        if type(v.get('fullConfigHashMatches')) is bool and type(n) is int and 0<=n<=len(ALLOWED) and v.get('mode') in ('approved','paused') and v==expected:proof=v
                    elif type(v.get('changed')) is bool and v==expected:proof=v
                except Exception:pass
        if r.returncode or proof is None:raise ValueError()
        print(json.dumps(proof,sort_keys=True),flush=True)
if __name__=='__main__':
    try:
        if sys.argv[1:]==['--live']:live()
        elif sys.argv[1:]==['--fixture-api']:
            pin=json.loads(Path(PIN).read_text())
            if not pin:print('CASHER_PRODUCT_PIN_EMPTY_FAILS_CLOSED',flush=True)
            else:
                validate_pin(pin,pin['releaseSha'],pin['qaRun'])
                verify_scope_proof(pin,os.environ.get('GH_TOKEN'))
                verify_scope_proof(pin,None)
                print('CASHER_PRODUCT_EXACT_PUBLIC_AND_AUTHENTICATED_PROOF_FIXTURE_PASS',flush=True)
        elif len(sys.argv)==6 and sys.argv[1]=='--remote':remote_handshake(sys.argv[2],sys.argv[3],int(sys.argv[4]),json.loads(base64.b64decode(sys.argv[5],validate=True)))
        else:raise ValueError()
    except Exception:
        print('CASHER_PRODUCT_CONFIG_REFUSED',file=sys.stderr,flush=True)
        raise SystemExit(1)
