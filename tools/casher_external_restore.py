#!/usr/bin/env python3
"""Owner-approved one retained backup; ephemeral isolated runner; no new BACKUP."""
import base64,contextlib,datetime,hashlib,json,os,re,secrets,shutil,signal,stat,subprocess,sys,tempfile,threading
from pathlib import Path
import casher_recovery_operator as r
from casher_external_restore_request import PRIOR,ORIGINAL
MAX_LINE=8192
PREFLIGHT={'status':'CASHER_EXTERNAL_TRANSPORT_READY_V1'}
REMOTE_STAGES=frozenset(('ENTRY','PLAN_VERIFIED','DBA_INPUT_RECEIVED','RETAINED_HISTORY_VERIFIED','RETAINED_MEDIA_HASH_VERIFIED','HEADER_SENT','RECEIVE_ACK_VERIFIED','BACKUP_BYTES_SENT','RUNNER_PROOF_VERIFIED','RECEIPT_PERSISTED'))
class PreflightConnectTimeout(RuntimeError):pass
def local_stage(code):
 print('CASHER_EXTERNAL_LOCAL_STAGE='+code,file=sys.stderr,flush=True)
def remote_stage(code):
 print('CASHER_EXTERNAL_REMOTE_STAGE='+code,file=sys.stderr,flush=True)
def drain_diagnostics(stream,observed):
 # Never retain or replay arbitrary SSH/remote output; bounded reads and exact
 # allowlist only. In particular host names, usernames and raw errors stay private.
 prefix=b'CASHER_EXTERNAL_REMOTE_STAGE='
 while True:
  raw=stream.readline(MAX_LINE+1)
  if not raw:return
  if len(raw)>MAX_LINE:
   while raw and not raw.endswith(b'\n'):raw=stream.readline(MAX_LINE+1)
   continue
  raw=raw.rstrip(b'\r\n')
  if re.fullmatch(rb'ssh: connect to host [^\r\n]+ port [0-9]{1,5}: Connection timed out',raw):
   observed.add('SSH_CONNECT_TIMEOUT')
   local_stage('SSH_CONNECT_TIMEOUT')
  elif raw.startswith(prefix):
   code=raw[len(prefix):].decode('ascii',errors='replace')
   if code in REMOTE_STAGES:remote_stage(code)
def line(stream):
 raw=stream.readline(MAX_LINE+1)
 if not raw or len(raw)>MAX_LINE or not raw.endswith(b'\n'):raise ValueError('invalid protocol framing')
 return raw[:-1]
def receive(stream):return json.loads(line(stream))
def send(stream,value):
 raw=json.dumps(value,sort_keys=True,separators=(',',':')).encode()
 if len(raw)>MAX_LINE:raise ValueError('invalid protocol size')
 stream.write(raw+b'\n');stream.flush()
def validate_binding(args):
 approval,infra,source,manifest,plan,plan_ref,registry,prior,original=args
 if not r.exact_hex(infra,40) or prior!=PRIOR or original!=ORIGINAL or not re.fullmatch(r'[A-Za-z0-9_.:/-]{8,180}',approval):raise ValueError('invalid approval')
 r.check_binding(prior,source,manifest,plan,plan_ref,registry)
 return dict(approvalRef=original,resumeApprovalRef=approval,infraSha=prior,restoreInfraSha=infra,accountingSourceSha=source,accountingManifestDigest=manifest,accountingPlanDigest=plan,planApprovalRef=plan_ref,registryManifestDigest=registry)
def header_ok(h,binding):
 if not isinstance(h,dict) or set(h)!=set(binding)|{'nonce','backupId','backupSha256','backupBytes','allocation','sourceEngineMajor','registeredRowsDigest'}:raise ValueError('header shape mismatch')
 if any(h.get(k)!=v for k,v in binding.items()) or not r.exact_hex(h['nonce'],64) or not re.fullmatch(r'casher-accounting-[0-9a-f]{32}\.bak',h['backupId']) or not r.exact_hex(h['backupSha256'],64) or not r.exact_hex(h['registeredRowsDigest'],64):raise ValueError('header identity mismatch')
 if h['sourceEngineMajor']!=17 or type(h['allocation']) is not int or not 0<h['allocation']<=r.MAX_BYTES or type(h['backupBytes']) is not int or not 0<h['backupBytes']<=h['allocation']+2*1024**3:raise ValueError('header capacity mismatch')
def stream_to_file(stream,path,count,expected):
 h=hashlib.sha256()
 with path.open('xb') as out:
  os.chmod(path,0o600)
  remaining=count
  while remaining:
   data=stream.read(min(1024*1024,remaining))
   if not data:raise ValueError('incomplete stream')
   h.update(data);out.write(data);remaining-=len(data)
  out.flush();os.fsync(out.fileno())
 if h.hexdigest()!=expected:raise ValueError('stream checksum mismatch')
def capacity_before_receive(folder,h):
 docker=Path(r.run(['docker','info','--format','{{.DockerRootDir}}']))
 size=h['backupBytes'];allocation=h['allocation'];reserve=2*1024**3
 if folder.stat().st_dev==docker.stat().st_dev:r.capacity(docker,allocation+2*size+reserve)
 else:
  r.capacity(folder,size+reserve);r.capacity(docker,allocation+size+reserve)
 mem=re.search(r'^MemAvailable:\s+(\d+) kB$',Path('/proc/meminfo').read_text(),re.M)
 if not mem or int(mem[1])<6*1024**2:raise ValueError('memory reserve')
def proof_ok(proof,h):
 want={'nonce':h['nonce'],'backupSha256':h['backupSha256'],'restoreDatabase':r.RECOVERY_DB,'restoreEngineMajor':17,'restoreEngineImage':r.IMAGE,'copyOnly':True,'checksumVerified':True,'restoreVerified':True,'integrityVerified':True,'runnerCleanupVerified':True}
 if not isinstance(proof,dict) or set(proof)!=set(want)|{'restoreEngineVersion'} or any(proof.get(k)!=v or type(proof.get(k))!=type(v) for k,v in want.items()) or not re.fullmatch(r'17\.[0-9]+\.[0-9]+\.[0-9]+',proof.get('restoreEngineVersion','')):raise ValueError('restore proof invalid')
def make_receipt(h,proof,binding):
 proof_ok(proof,h)
 return dict(scope='production-recovery',sourceDatabase='last132',sourceEngineMajor=17,backupId=h['backupId'],backupSha256=h['backupSha256'],registeredRowsDigest=h['registeredRowsDigest'],pendingMigrationId=53,pendingMigrationKey='casher-accounting-additive-v1',verifiedAtUtc=datetime.datetime.now(datetime.timezone.utc).isoformat(),restoreExecutionEnvironment='github-hosted-ephemeral',**binding,**{k:v for k,v in proof.items() if k not in ('nonce','backupSha256')})
def media_stat_identity(st):
 return tuple(getattr(st,k) for k in ('st_dev','st_ino','st_mode','st_uid','st_gid','st_nlink','st_size','st_mtime_ns','st_ctime_ns'))
def verify_media_identity(path,fd,prior,uid,gid):
 current=os.fstat(fd)
 if not stat.S_ISREG(current.st_mode) or current.st_nlink!=1 or current.st_uid!=uid or current.st_gid!=gid or stat.S_IMODE(current.st_mode)!=0o600 or current.st_size<=0:raise ValueError('protected media invalid')
 if media_stat_identity(prior)!=media_stat_identity(current) or media_stat_identity(path.lstat())!=media_stat_identity(current):raise ValueError('protected media identity changed')
@contextlib.contextmanager
def open_retained(path,prior,uid,gid):
 fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
 try:
  verify_media_identity(path,fd,prior,uid,gid)
  with os.fdopen(fd,'rb',closefd=False) as backup:yield backup
 finally:os.close(fd)
def remote(args):
 binding=validate_binding(args);approval,infra,source,manifest,plan,plan_ref,registry,prior,original=args
 if os.geteuid()!=0:raise ValueError('root operator required')
 os.umask(0o077);r.protected(r.ROOT,0o700,True)
 inp=sys.stdin.buffer;out=sys.stdout.buffer
 # All existing helper diagnostics go to stderr, never binary stdout.
 with contextlib.redirect_stdout(sys.stderr):
  remote_stage('ENTRY')
  plan_proof=r.verify_plan_receipt(prior,source,manifest,plan,plan_ref,registry)
  remote_stage('PLAN_VERIFIED')
  # Exact same pinned SSH session: prove the approved remote operator is
  # executing before SQL credentials are sent or any backup access is attempted.
  send(out,PREFLIGHT)
  login=line(inp).decode();password=line(inp).decode()
  if not re.fullmatch(r'[A-Za-z0-9_.-]{1,128}',login) or not password or '\r' in password:raise ValueError('invalid protected credentials')
  remote_stage('DBA_INPUT_RECEIVED')
  q=lambda query:r.sql_local(login,password,'master',query)
  major,folder,size=r.source_metadata(q)
  if not folder.is_absolute() or folder.resolve()!=folder or not folder.is_dir():raise ValueError('native path unavailable')
  uid,gid=r.sql_service_identity(q,folder)
  child=r.private_storage(folder,uid,gid)
  r.verify_private_sql(q,child)
  path,receipt_path,age=r.retained_identity(child,source,plan,original,uid,gid)
  if q(r.retained_history_sql(path,age))!='1':raise ValueError('unverified retained history')
  remote_stage('RETAINED_HISTORY_VERIFIED')
  prior_stat=path.lstat()
  with open_retained(path,prior_stat,uid,gid) as backup:
   st=os.fstat(backup.fileno())
   digest_obj=hashlib.sha256()
   for chunk in iter(lambda:backup.read(1024*1024),b''):digest_obj.update(chunk)
   digest=digest_obj.hexdigest()
   verify_media_identity(path,backup.fileno(),prior_stat,uid,gid)
   remote_stage('RETAINED_MEDIA_HASH_VERIFIED')
   h=dict(nonce=secrets.token_hex(32),backupId=path.name,backupSha256=digest,backupBytes=st.st_size,allocation=size,sourceEngineMajor=major,registeredRowsDigest=plan_proof['registeredRowsDigest'],**binding)
   header_ok(h,binding);send(out,h)
   remote_stage('HEADER_SENT')
   if receive(inp)!={'nonce':h['nonce'],'receiveApproved':True}:raise ValueError('capacity authorization absent')
   remote_stage('RECEIVE_ACK_VERIFIED')
   verify_media_identity(path,backup.fileno(),prior_stat,uid,gid)
   backup.seek(0)
   sent_hash=hashlib.sha256()
   remaining=st.st_size
   while remaining:
    chunk=backup.read(min(1024*1024,remaining))
    if not chunk:raise ValueError('retained file truncated')
    sent_hash.update(chunk);out.write(chunk);remaining-=len(chunk)
   verify_media_identity(path,backup.fileno(),prior_stat,uid,gid)
   if sent_hash.hexdigest()!=digest:raise ValueError('stream media changed')
   out.flush()
   remote_stage('BACKUP_BYTES_SENT')
  proof=receive(inp);proof_ok(proof,h)
  remote_stage('RUNNER_PROOF_VERIFIED')
  # Reconfirm original unchanged media and exact plan immediately before receipt.
  final_path,final_receipt,age=r.retained_identity(child,source,plan,original,uid,gid)
  if final_path!=path or final_receipt!=receipt_path or q(r.retained_history_sql(path,age))!='1' or r.verify_plan_receipt(prior,source,manifest,plan,plan_ref,registry)!=plan_proof:raise ValueError('retained identity changed')
  final_hash=hashlib.sha256()
  with open_retained(path,prior_stat,uid,gid) as check:
   for chunk in iter(lambda:check.read(1024*1024),b''):final_hash.update(chunk)
   verify_media_identity(path,check.fileno(),prior_stat,uid,gid)
  if final_hash.hexdigest()!=digest:raise ValueError('retained media hash changed')
  receipt=make_receipt(h,proof,binding)
  with receipt_path.open('x') as f:
   os.chmod(receipt_path,0o600);json.dump(receipt,f,sort_keys=True,separators=(',',':'));f.flush();os.fsync(f.fileno())
  fd=os.open(r.ROOT,os.O_RDONLY|os.O_DIRECTORY)
  try:os.fsync(fd)
  finally:os.close(fd)
 remote_stage('RECEIPT_PERSISTED')
 send(out,dict(backupReference=path.name+':sha256:'+digest,restoreVerifiedReference='sha256:'+r.digest(receipt_path)))
def local(args,ssh,login,password,folder):
 binding=validate_binding(args);path=folder/'retained.bak'
 # Host key verified and exact main-owned fixed remote program. No raw output.
 local_stage('SSH_CONNECTING_NO_CREDENTIALS_OR_BACKUP_BYTES')
 with subprocess.Popen(ssh,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as proc:
  observed=set()
  diag=threading.Thread(target=drain_diagnostics,args=(proc.stderr,observed),daemon=True)
  diag.start()
  try:
   try:marker=receive(proc.stdout)
   except (ValueError,OSError):
    # A re-attempt is valid only after SSH explicitly reports its connection
    # timeout, exit 255, and before the remote marker or any stdin data.
    try:rc=proc.wait(timeout=2)
    except subprocess.TimeoutExpired:raise ValueError('preflight failed without verified SSH exit')
    diag.join(timeout=2)
    if rc==255 and not diag.is_alive() and 'SSH_CONNECT_TIMEOUT' in observed:raise PreflightConnectTimeout()
    raise ValueError('preflight refused')
   if marker!=PREFLIGHT:raise ValueError('preflight marker mismatch')
   local_stage('SSH_OPERATOR_PREFLIGHT_VERIFIED')
   proc.stdin.write((login+'\n'+password+'\n').encode());proc.stdin.flush()
   h=receive(proc.stdout);header_ok(h,binding)
   local_stage('HEADER_VERIFIED_NO_BACKUP_BYTES')
   capacity_before_receive(folder,h)
   local_stage('CAPACITY_VERIFIED_ACK_DISPATCHING_NO_RETRY')
   send(proc.stdin,dict(nonce=h['nonce'],receiveApproved=True))
   try:
    stream_to_file(proc.stdout,path,h['backupBytes'],h['backupSha256'])
    local_stage('BACKUP_STREAM_CHECKSUM_VERIFIED')
    proof=r.restore_isolated(path,17,h['backupSha256'],live=True,expected_allocation=h['allocation'])
    local_stage('ISOLATED_RESTORE_INTEGRITY_VERIFIED')
   finally:
    if path.exists():path.unlink()
   if path.exists() or r.run(['docker','ps','-a','--filter','label=drvo.casher.recovery','--format','{{.ID}}']):raise ValueError('cleanup unverified')
   local_stage('RUNNER_CLEANUP_VERIFIED')
   proof.update(nonce=h['nonce'],backupSha256=h['backupSha256'],runnerCleanupVerified=True)
   proof_ok(proof,h);send(proc.stdin,proof)
   result=receive(proc.stdout)
   if not isinstance(result,dict) or set(result)!={'backupReference','restoreVerifiedReference'} or result['backupReference']!=h['backupId']+':sha256:'+h['backupSha256'] or not re.fullmatch(r'sha256:[0-9a-f]{64}',result['restoreVerifiedReference']):raise ValueError('receipt acknowledgement invalid')
   proc.stdin.close()
   if proc.wait(timeout=60)!=0:raise ValueError('remote receipt operator failed')
   return result
  finally:
   if proc.poll() is None:proc.kill();proc.wait(timeout=10)
   diag.join(timeout=2)
def run_session(args,ssh,login,password,folder):
 try:return local(args,ssh,login,password,folder)
 except PreflightConnectTimeout:
  local_stage('ONE_PRE_CREDENTIALS_CONNECT_TIMEOUT_RETRY')
  return local(args,ssh,login,password,folder)
def launch(args):
 if os.environ.get('GITHUB_ACTIONS')!='true' or os.environ.get('RUNNER_ENVIRONMENT')!='github-hosted' or os.environ.get('GITHUB_REF')!='refs/heads/main':raise ValueError('trusted hosted execution required')
 binding=validate_binding(args)
 if os.environ.get('GITHUB_SHA')!=binding['restoreInfraSha']:raise ValueError('reviewed revision mismatch')
 os.umask(0o077)
 host=os.environ.pop('VPS_HOST');key=os.environ.pop('VPS_SSH_KEY');known=os.environ.pop('VPS_KNOWN_HOSTS')
 login=os.environ.pop('DBA_LOGIN');password=os.environ.pop('DBA_PASSWORD')
 if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.-]*',host) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,128}',login) or not password or '\n' in password or '\r' in password:raise ValueError('invalid transport input')
 if r.run(['docker','ps','-a','--filter','label=drvo.casher.recovery','--format','{{.ID}}']):raise ValueError('unexpected prior restore container')
 # Blank startup before moving any data.
 r.startup_probe(live=True)
 root=Path(__file__).parent
 mods=[('casher_recovery_operator',root/'casher_recovery_operator.py'),('casher_external_restore_request',root/'casher_external_restore_request.py')]
 script="import base64,sys,types;"
 for name,path in mods:
  encoded=base64.b64encode(path.read_bytes()).decode()
  script+=f'm=types.ModuleType("{name}");sys.modules[m.__name__]=m;exec(compile(base64.b64decode("{encoded}"),"approved-module","exec"),m.__dict__);'
 encoded=base64.b64encode(Path(__file__).read_bytes()).decode()
 script+=f'exec(compile(base64.b64decode("{encoded}"),"approved-external-restore","exec"))'
 command="python3 -B -c '"+script+"' remote "+' '.join(args)
 with tempfile.TemporaryDirectory(prefix='casher-external-') as tmp:
  folder=Path(tmp);k=folder/'key';kh=folder/'known_hosts';k.write_text(key+'\n');kh.write_text(known+'\n');k.chmod(0o600);kh.chmod(0o600)
  ssh=['timeout','2100s','ssh','-T','-F','/dev/null','-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(kh),'-o','ConnectTimeout=15','-i',str(k),'drvo-automation@'+host,'admin export DRVO_OPERATION=external-restore; '+command]
  result=run_session(args,ssh,login,password,folder)
 print(json.dumps(dict(status='CASHER_EXTERNAL_ISOLATED_RESTORE_VERIFIED',**result),sort_keys=True))
if __name__=='__main__':
 try:
  for sig in (signal.SIGHUP,signal.SIGTERM,signal.SIGINT):signal.signal(sig,r.interrupted)
  if len(sys.argv)!=11:raise ValueError('fixed operation required')
  if sys.argv[1]=='remote':remote(sys.argv[2:])
  elif sys.argv[1]=='launch':launch(sys.argv[2:])
  else:raise ValueError('unknown operation')
 except Exception:
  print('CASHER_EXTERNAL_RESTORE_NOT_VERIFIED',file=sys.stderr);sys.exit(1)
