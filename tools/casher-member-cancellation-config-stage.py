#!/usr/bin/env python3
"""Fixed CUT cancellation-only config staging. No deployment/restart/DB/backup. Parent verifies release after stage."""
import contextlib,fcntl,grp,hashlib,importlib.util,json,os,pwd,re,shlex,stat,subprocess,sys,tempfile,time,urllib.request
from pathlib import Path
OWNER='tarek-saad-dev'
REPO=OWNER+'/drvo-infrastructure'
APP=Path('/home/casher/app')
KEY='CUT_CLUB_MEMBER_CANCELLATION_ENABLED'
RECEIPTS=Path('/var/lib/drvo-casher-member-booking-config')
LOCK_DIR='drvo-casher-config'
LOCK_NAME='operation.lock'
PIN=None
PHRASES={'activate':'ACTIVATE CUT MEMBER CANCELLATION','pause':'PAUSE CUT MEMBER CANCELLATION'}
READY=None
SEMANTIC=r"""
const fs=require('fs'),dotenv=require('dotenv'),x=JSON.parse(fs.readFileSync(0,'utf8'));
const before=dotenv.parse(Buffer.from(x.before,'base64')),after=dotenv.parse(Buffer.from(x.after,'base64'));
const target='CUT_CLUB_MEMBER_CANCELLATION_ENABLED';
for(const key of new Set([...Object.keys(before),...Object.keys(after)])){
  if(key===target){if(after[key]!==x.value)process.exit(2);}
  else if(before[key]!==after[key])process.exit(2);
}
if(after[target]!==x.value)process.exit(2);
// Other files and explicit service env must not shadow the only staged flag.
for(const file of ['.env.production','.env.production.local']){
  let z={};try{z=dotenv.parse(fs.readFileSync(file));}catch(e){if(e.code!=='ENOENT')throw e;}
  if(Object.hasOwn(z,target))process.exit(3);
}
const pid=x.pid;if(!Number.isSafeInteger(pid)||pid<1)process.exit(3);
const proc=fs.readFileSync('/proc/'+pid+'/environ');if(proc.length>1048576)process.exit(3);
for(const entry of proc.toString('utf8').split('\0'))if(entry.startsWith(target+'='))process.exit(3);
process.stdout.write('OK');
"""
def sha(s):return isinstance(s,str) and re.fullmatch('[a-f0-9]{40}',s) is not None
def digest(b):return hashlib.sha256(b).hexdigest()
def pin_ok(pin):
 if not isinstance(pin,dict) or set(pin)!={'reviewedContractSource','reviewedContractBlob','releaseSha','deployRunId','cancellationReleaseSha'}:raise ValueError()
 for k in ('reviewedContractSource','reviewedContractBlob','releaseSha','cancellationReleaseSha'):
  if not sha(pin[k]):raise ValueError()
 if type(pin['deployRunId']) is not int or pin['deployRunId']<=0:raise ValueError()
 return pin
def readiness_pin(pin):return {k:pin[k] for k in ('reviewedContractSource','reviewedContractBlob','releaseSha','deployRunId')}
def authorize(event,ctx,pin):
 pin_ok(pin);issue=event.get('issue',{});comment=event.get('comment',{});infra=ctx.get('sha','')
 if ctx.get('repo')!=REPO or ctx.get('ref')!='refs/heads/main' or ctx.get('actor')!=OWNER or ctx.get('trigger')!=OWNER or ctx.get('event')!='issue_comment' or ctx.get('attempt')!='1' or not sha(infra):raise ValueError()
 if event.get('repository',{}).get('full_name')!=REPO or event.get('sender',{}).get('login')!=OWNER or event.get('action')!='created' or issue.get('number')!=114 or issue.get('state')!='open' or issue.get('pull_request') is not None or issue.get('user',{}).get('login')!=OWNER or comment.get('author_association')!='OWNER' or comment.get('user',{}).get('login')!=OWNER or type(comment.get('id')) is not int or comment['id']<=0:raise ValueError()
 for op,phrase in PHRASES.items():
  if comment.get('body')=='drvo casher member cancellation config | '+phrase+' | '+infra+' | '+pin['releaseSha']:return op
 raise ValueError()
def public_api(path):
 if not isinstance(path,str) or not re.fullmatch(r'/repos/tarek-saad-dev/casher/(?:commits/main|compare/[0-9a-f]{40}\.\.\.[0-9a-f]{40}|contents/src/app/api/internal/member-booking/readiness/route\.ts\?ref=[0-9a-f]{40}|actions/runs/[0-9]+(?:/jobs)?|actions/workflows/deploy-vps\.yml/runs\?branch=main&per_page=10)',path):raise ValueError()
 req=urllib.request.Request('https://api.github.com'+path,headers={'Accept':'application/vnd.github+json','User-Agent':'DRVO fixed member cancellation stage'})
 with urllib.request.urlopen(req,timeout=10) as r:
  if r.status!=200:raise ValueError()
  data=r.read(5*1024*1024+1)
  if len(data)>5*1024*1024:raise ValueError()
  return json.loads(data)
def verify_release(pin,op,api=public_api):
 pin_ok(pin);root='/repos/tarek-saad-dev/casher'
 if api(root+'/commits/main').get('sha')!=pin['releaseSha']:raise ValueError()
 if api(root+'/compare/'+pin['cancellationReleaseSha']+'...'+pin['releaseSha']).get('status') not in ('ahead','identical'):raise ValueError()
 for ref in (pin['reviewedContractSource'],pin['releaseSha']):
  if api(root+'/contents/src/app/api/internal/member-booking/readiness/route.ts?ref='+ref).get('sha')!=pin['reviewedContractBlob']:raise ValueError()
 run=api(root+'/actions/runs/'+str(pin['deployRunId']))
 if run.get('head_sha')!=pin['releaseSha'] or run.get('head_branch')!='main' or run.get('name')!='Deploy Casher to VPS' or run.get('status')!='completed' or run.get('conclusion')!='success':raise ValueError()
 jobs=api(root+'/actions/runs/'+str(pin['deployRunId'])+'/jobs').get('jobs',[])
 job=[j for j in jobs if j.get('name')=='Deploy Production' and j.get('status')=='completed' and j.get('conclusion')=='success']
 if len(job)!=1 or not all(any(s.get('name')==k and s.get('conclusion')=='success' for s in job[0].get('steps',[])) for k in ('Deploy to VPS','Verify Production')):raise ValueError()
 latest=api(root+'/actions/workflows/deploy-vps.yml/runs?branch=main&per_page=10').get('workflow_runs',[])
 if not latest or any(x.get('status')!='completed' for x in latest):raise ValueError()
 if op=='activate' and latest[0].get('id')!=pin['deployRunId']:raise ValueError()
 if api(root+'/commits/main').get('sha')!=pin['releaseSha']:raise ValueError()
def ident(s):return(s.st_dev,s.st_ino,s.st_mode,s.st_uid,s.st_gid,s.st_nlink,s.st_size,s.st_mtime_ns,s.st_ctime_ns)
def protected_file(path,uid,exact=False):
 fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
 try:
  s=os.fstat(fd)
  if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or s.st_size>1024*1024 or s.st_uid not in ({uid} if exact else {0,uid}) or (stat.S_IMODE(s.st_mode)!=0o600 if exact else s.st_mode&0o022):raise ValueError()
  with os.fdopen(fd,'rb',closefd=False) as f:raw=f.read(1024*1024+1)
  if len(raw)!=s.st_size or ident(s)!=ident(os.fstat(fd)) or ident(s)!=ident(os.stat(path,follow_symlinks=False)):raise ValueError()
  return (raw,ident(s),s.st_uid,s.st_gid,stat.S_IMODE(s.st_mode))
 finally:os.close(fd)
def snapshots(uid):
 out={}
 for name in ('.env','.env.local','.env.production','.env.production.local'):
  try:out[name]=protected_file(APP/name,uid,name=='.env.local')
  except FileNotFoundError:
   if name=='.env.local':raise
   out[name]=None
 return out
def edit_flag(raw,value):
 if not isinstance(raw,bytes) or value not in ('true','false') or b'\0' in raw:raise ValueError()
 key=KEY.encode();rows=raw.splitlines(keepends=True);found=[]
 for i,line in enumerate(rows):
  logical=line.rstrip(b'\r\n')
  if re.match(rb'^\s*(?:export\s+)?'+key+rb'(?![A-Za-z0-9_])',logical):
   if not re.fullmatch(key+rb'=(?:true|false|)',logical):raise ValueError()
   found.append((i,logical,line[len(logical):]))
 if len(found)>1:raise ValueError()
 if found:
  i,logical,eol=found[0]
  if value=='true' and logical==key+b'=true':raise ValueError()
  if value=='false' and logical!=key+b'=true':raise ValueError()
  rows[i]=key+b'='+value.encode()+eol
  return b''.join(rows)
 if value!='true':raise ValueError()
 ending=b'\r\n' if b'\r\n' in raw else b'\n'
 return raw+(ending if raw and not raw.endswith((b'\n',b'\r')) else b'')+key+b'=true'+ending
def atomic_flag(path,before,new,uid):
 if protected_file(path,uid,True)!=before:raise ValueError()
 fd,name=tempfile.mkstemp(prefix='.member-cancel-stage-',dir=path.parent)
 try:
  os.fchmod(fd,before[4]);os.fchown(fd,before[2],before[3])
  with os.fdopen(fd,'wb',closefd=False) as f:f.write(new);f.flush();os.fsync(f.fileno())
  if protected_file(path,uid,True)!=before:raise ValueError()
  os.replace(name,path)
  d=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
  try:os.fsync(d)
  finally:os.close(d)
  if protected_file(path,uid,True)[0]!=new:raise ValueError()
 finally:
  os.close(fd)
  try:os.unlink(name)
  except FileNotFoundError:pass
def receipt_path(pin,create=False):
 if create and not RECEIPTS.exists():RECEIPTS.mkdir(mode=0o700)
 s=RECEIPTS.lstat()
 if not stat.S_ISDIR(s.st_mode) or s.st_uid!=0 or stat.S_IMODE(s.st_mode)!=0o700:raise ValueError()
 return RECEIPTS/('stage-'+pin['releaseSha']+'.json')
def record_intent(pin,before,new):
 path=receipt_path(pin,True)
 # Metadata-only intent: no config backup. Persist before atomic write.
 body=dict(releaseSha=pin['releaseSha'],beforeSha256=digest(before),stagedSha256=digest(new),key=KEY,stagedValue='true')
 fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
 try:
  with os.fdopen(fd,'wb',closefd=False) as f:f.write(json.dumps(body,sort_keys=True).encode());f.flush();os.fsync(f.fileno())
 finally:os.close(fd)
 d=os.open(RECEIPTS,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
 try:os.fsync(d)
 finally:os.close(d)
def verify_intent(pin,raw):
 data=json.loads(protected_file(receipt_path(pin),0,True)[0])
 if set(data)!={'releaseSha','beforeSha256','stagedSha256','key','stagedValue'} or data['releaseSha']!=pin['releaseSha'] or data['key']!=KEY or data['stagedValue']!='true' or data['stagedSha256']!=digest(raw) or not re.fullmatch('[a-f0-9]{64}',data['beforeSha256']):raise ValueError()
def as_app(args,s=None,timeout=25):
 r=subprocess.run(['/usr/sbin/runuser','-u','casher','--','/usr/bin/env','-i','PATH=/usr/bin:/bin','LANG=C.UTF-8','HOME=/home/casher',*args],cwd=APP,input=s,text=True,capture_output=True,timeout=timeout)
 if r.returncode:raise ValueError()
 return r.stdout
def svc(*args):
 r=subprocess.run(['/usr/bin/systemctl',*args],capture_output=True,text=True,timeout=6)
 if r.returncode:raise ValueError()
 return r.stdout.strip()
def runtime(pin,op):
 if os.geteuid()!=0 or APP.resolve()!=APP or not APP.is_dir():raise ValueError()
 if as_app(['/usr/bin/git','rev-parse','HEAD']).strip()!=pin['releaseSha']:raise ValueError()
 as_app(['/usr/bin/git','diff','--quiet']);as_app(['/usr/bin/git','diff','--cached','--quiet'])
 if svc('show','casher','-p','User','--value')!='casher':raise ValueError()
 uid=pwd.getpwnam('casher').pw_uid
 if op=='pause':return uid,None
 svc('is-active','--quiet','casher')
 for name in ('.git','.next','.next/BUILD_ID'):
  target=APP/name
  if target.is_symlink() or not target.exists():raise ValueError()
 pid=svc('show','casher','-p','MainPID','--value')
 if not re.fullmatch('[1-9][0-9]*',pid):raise ValueError()
 proc=Path('/proc')/pid
 if proc.stat().st_uid!=uid or (proc/'cwd').resolve()!=APP:raise ValueError()
 for url in ('http://127.0.0.1:3000/login','http://127.0.0.1:3000/api/health/ready'):
  r=subprocess.run(['/usr/bin/curl','--silent','--show-error','--max-time','8','--output','/dev/null','--write-out','%{http_code}',url],capture_output=True,text=True,timeout=10)
  if r.returncode or r.stdout!='200':raise ValueError()
 return uid,int(pid)
def require_ready(data,pin):
 result=READY.validate_response(data,readiness_pin(pin))
 for k in ('localTarget','localSqlServer','databaseIdentityMatches','principalIdentityMatches','metadataVisible','cutAuthConfigured','cutTenantMapped','cutCanonicalPairVerified','bookingEntitled','memberSessionSchemaReady','cancellationSchemaReady','cancellationActivationReady'):
  if result[k] is not True:raise ValueError()
 if result['cancellationEnabled'] or result['cancellationActiveReady'] or result['rescheduleEnabled'] or result['rescheduleActiveReady']:raise ValueError()
 return result
def verify_lock_stat(s,uid,gid,mode,kind):
 if s.st_uid!=uid or s.st_gid!=gid or stat.S_IMODE(s.st_mode)!=mode or not (stat.S_ISDIR(s.st_mode) if kind=='dir' else stat.S_ISREG(s.st_mode) and s.st_nlink==1):raise ValueError()
def protected_inode(s):return (s.st_dev,s.st_ino,s.st_mode,s.st_uid,s.st_gid,s.st_nlink)
def acquire_flock(fd):
 # Nonblocking refusal is bounded and never retries a competing deployment.
 fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
@contextlib.contextmanager
def shared_deployment_lock():
 # Existing canonical deploy lock only. Never create, unlink, chmod or follow symlinks.
 if os.geteuid()!=0:raise ValueError()
 gid=grp.getgrnam('casher').gr_gid
 fds=[];levels=[]
 try:
  root=os.open('/',os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC);fds.append(root)
  parent=root
  for name,group,mode in (('var',0,0o755),('lib',0,0o755),(LOCK_DIR,gid,0o750)):
   fd=os.open(name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=parent);fds.append(fd)
   s=os.fstat(fd);verify_lock_stat(s,0,group,mode,'dir');levels.append((parent,name,fd,protected_inode(s),group,mode,'dir'));parent=fd
  fd=os.open(LOCK_NAME,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=parent);fds.append(fd)
  s=os.fstat(fd);verify_lock_stat(s,0,gid,0o640,'file');levels.append((parent,LOCK_NAME,fd,protected_inode(s),gid,0o640,'file'))
  def still_same():
   for parent,name,fd,before,group,mode,kind in levels:
    current=os.fstat(fd);verify_lock_stat(current,0,group,mode,kind)
    if protected_inode(current)!=before or protected_inode(os.stat(name,dir_fd=parent,follow_symlinks=False))!=before:raise ValueError()
  acquire_flock(fd);still_same()
  yield still_same
  still_same()
 finally:
  for opened in reversed(fds):os.close(opened)
def remote(op):
 with shared_deployment_lock() as assert_locked:
  remote_locked(op,assert_locked)
def remote_locked(op,assert_locked):
 assert_locked()
 pin=pin_ok(PIN)
 require_exclusive_deployment_window(pin,op)
 if op not in PHRASES or READY is None:raise ValueError()
 uid,pid=runtime(pin,op);snap=snapshots(uid);before=snap['.env.local']
 if op=='activate':
  require_ready(json.loads(as_app(['/usr/bin/node','-e',READY.NODE])),pin)
  new=edit_flag(before[0],'true')
  import base64
  request=dict(before=base64.b64encode(before[0]).decode(),after=base64.b64encode(new).decode(),value='true',pid=pid)
  if as_app(['/usr/bin/node','-e',SEMANTIC],json.dumps(request))!='OK':raise ValueError()
  if runtime(pin,op)!=(uid,pid):raise ValueError()
  require_ready(json.loads(as_app(['/usr/bin/node','-e',READY.NODE])),pin)
  if snapshots(uid)!=snap:raise ValueError()
  record_intent(pin,before[0],new)
 elif op=='pause':
  # Fail-safe rollback only of this operator's exact staged digest. Never reset
  # unrelated flags, never broad restore, no need to claim unhealthy app is ready.
  verify_intent(pin,before[0]);new=edit_flag(before[0],'false')
  if snapshots(uid)!=snap:raise ValueError()
 else:raise ValueError()
 if snapshots(uid)!=snap:raise ValueError()
 assert_locked()
 if runtime(pin,op)!=(uid,pid):raise ValueError()
 print('CASHER_MEMBER_CANCELLATION_CONFIG_ATOMIC_WRITE_ENTERING_NO_RETRY',flush=True)
 atomic_flag(APP/'.env.local',before,new,uid)
 assert_locked()
 print(json.dumps(dict(status='CASHER_MEMBER_CANCELLATION_CONFIG_STAGED_REDEPLOY_REQUIRED',operation=op,releaseSha=pin['releaseSha'],unrelatedConfigPreserved=True,rescheduleFlagUntouched=True,needsSanctionedDeploy=True),sort_keys=True),flush=True)
def require_exclusive_deployment_window(pin,op):
 # Immutable independently reviewed lock rollout attestation. Actual current
 # release/run and live protected inode are separately verified, no fallback.
 if op!='activate' or pin!= {'reviewedContractSource':'1c75d15867442c83ae0b5a8f6c9cdbbc3dbfce2e','reviewedContractBlob':'81b96dbda82d82c47136474b4955221d04e63aad','releaseSha':'b80d73473a7989389ae0b272aaba4ecaa6d96bc8','deployRunId':52690736943,'cancellationReleaseSha':'e590b8933de2b78758e5f0f08daafbb6d57a61a0'}:raise ValueError()
class StageUnknown(ValueError):pass
ATOMIC_MARKER='CASHER_MEMBER_CANCELLATION_CONFIG_ATOMIC_WRITE_ENTERING_NO_RETRY'
UNKNOWN_MARKER='CASHER_MEMBER_CANCELLATION_CONFIG_STAGE_UNKNOWN_NO_RETRY'
def finish_stage_transport(r,pin,op):
 # Once SSH starts, any missing/inconsistent transport or postcondition
 # is an unknown stage outcome. Never dump stdout/stderr or retry.
 try:
  if not isinstance(r.stdout,str) or len(r.stdout)>8192:raise ValueError()
  lines=r.stdout.splitlines()
  if ATOMIC_MARKER in lines:print(ATOMIC_MARKER,flush=True)
  if r.returncode or len(lines)!=2 or lines[0]!=ATOMIC_MARKER:raise ValueError()
  out=json.loads(lines[1]);expected=dict(status='CASHER_MEMBER_CANCELLATION_CONFIG_STAGED_REDEPLOY_REQUIRED',operation=op,releaseSha=pin['releaseSha'],unrelatedConfigPreserved=True,rescheduleFlagUntouched=True,needsSanctionedDeploy=True)
  if out!=expected:raise ValueError()
  verify_release(pin,op)
  print(json.dumps(out,sort_keys=True),flush=True)
 except Exception:raise StageUnknown() from None
def live():
 ctx={k:os.environ[v] for k,v in dict(repo='GITHUB_REPOSITORY',ref='GITHUB_REF',actor='GITHUB_ACTOR',trigger='GITHUB_TRIGGERING_ACTOR',event='GITHUB_EVENT_NAME',attempt='GITHUB_RUN_ATTEMPT',sha='GITHUB_SHA').items()}
 pin=pin_ok(json.loads(Path('docs/casher-member-cancellation-config-pin.json').read_text()))
 rp=json.loads(Path('docs/casher-member-booking-runtime-pin.json').read_text())
 if rp!=readiness_pin(pin):raise ValueError()
 op=authorize(json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text()),ctx,pin)
 verify_release(pin,op)
 require_exclusive_deployment_window(pin,op)
 host=os.environ.pop('VPS_HOST');private=os.environ.pop('VPS_SSH_KEY');pinned=os.environ.pop('VPS_KNOWN_HOSTS')
 if not re.fullmatch('[A-Za-z0-9][A-Za-z0-9.-]*',host) or not private or not pinned:raise ValueError()
 os.umask(0o077)
 with tempfile.TemporaryDirectory() as d:
  key=Path(d)/'key';pins=Path(d)/'pins'
  key.write_text(private+'\n');pins.write_text(pinned+'\n');key.chmod(0o600);pins.chmod(0o600)
  module=Path('tools/casher-member-booking-runtime-readiness.py').read_text()
  source=Path(__file__).read_text().replace('PIN=None','PIN='+repr(pin),1).replace('READY=None',"import types\nREADY=types.ModuleType('fixed_readiness')\nexec("+repr(module)+",READY.__dict__)",1)
  compile(source,'fixed_member_cancellation_stage','exec')
  cmd='admin python3 -B -c '+shlex.quote(source)+' --remote '+op
  verify_release(pin,op)
  try:
   r=subprocess.run(['ssh','-T','-F','/dev/null','-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(pins),'-o','ConnectTimeout=12','-i',str(key),'drvo-automation@'+host,cmd],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,timeout=120)
  except (subprocess.TimeoutExpired,OSError):raise StageUnknown() from None
  finish_stage_transport(r,pin,op)
if __name__=='__main__':
 try:
  if len(sys.argv)==3 and sys.argv[1]=='--remote':remote(sys.argv[2])
  elif sys.argv[1:]==['--live']:live()
  else:raise ValueError()
 except StageUnknown:
  print(UNKNOWN_MARKER,file=sys.stderr,flush=True)
  raise SystemExit(1)
 except Exception:
  print('CASHER_MEMBER_CANCELLATION_CONFIG_STAGE_REFUSED',file=sys.stderr)
  raise SystemExit(1)
