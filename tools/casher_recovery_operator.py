#!/usr/bin/env python3
"""Manual DBA recovery gate. No migration, schema apply, flags or history edits.
Only the fixed last132 target. No CLI SQL, paths, host, image, or credentials."""
import datetime,hashlib,json,os,re,secrets,shutil,signal,stat,subprocess,sys,tempfile,time,uuid,selectors
from pathlib import Path
IMAGE='mcr.microsoft.com/mssql/server@sha256:f37f7e7a69b4a2b009a838d72cc4327a8a54352e241e9cc245db95c85d166e3f'
# Official same CU11-GDR1, Ubuntu 22.04 variant; the source SQL is untouched.
CLIENT='/opt/mssql-tools18/bin/sqlcmd'
RECOVERY_DB='casher_accounting_recovery'
BACKUP_CONTAINER='/var/opt/mssql/data/casher-restore.bak'
ROOT=Path('/var/lib/drvo-casher-recovery')
MAX_BYTES=16*1024**3  # reviewed observed allocation 14864 MiB; no host/resource gate reduced
PRIVATE_CHILD='drvo-casher-private'
STAGE='ENTRY'
def stage(code):
 global STAGE
 STAGE=code
 print('CASHER_RECOVERY_STAGE='+code,flush=True)
def fail(msg): raise ValueError(msg)
def run(args,*,env=None,stdin=None,timeout=120):
 r=subprocess.run(args,input=stdin,text=True,capture_output=True,timeout=timeout,env=env)
 if r.returncode: fail('operation failed')
 return r.stdout.strip()
def sql_args(login,db):
 return [CLIENT,'-S','127.0.0.1,1433','-U',login,'-d',db,'-C','-b','-l','5','-t','600','-h','-1','-W','-s','|','-x','-r','1']
def sql_text(q):return 'SET NOCOUNT ON;\n'+q+'\nGO\n'
def sql_local(login,password,db,q):
 return run(sql_args(login,db),env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','SQLCMDPASSWORD':password},stdin=sql_text(q),timeout=650)
def sql_container(name,password,db,q,timeout=650):
 # Secret is stdin environment inherited by docker only; never put it in argv.
 env=dict(os.environ,SQLCMDPASSWORD=password)
 return run(['docker','exec','-i','-e','SQLCMDPASSWORD',name,*sql_args('sa',db)],env=env,stdin=sql_text(q),timeout=timeout)
def literal(s):return "N'"+s.replace("'","''")+"'"
def fixed_backup_sql(path):
 if not re.fullmatch(r'/[A-Za-z0-9_./-]+/casher-accounting-[0-9a-f]{32}\.bak',str(path)) or '..' in Path(path).parts:fail('invalid backup path')
 return 'BACKUP DATABASE [last132] TO DISK='+literal(str(path))+' WITH COPY_ONLY,CHECKSUM,NOINIT;'
def parse_filelist(raw):
 rows=[];names=set();total=0
 for line in raw.splitlines():
  cols=line.split('|')
  if len(cols)<7:fail('unexpected FILELISTONLY output')
  name,kind=cols[0].strip(),cols[2].strip()
  if not re.fullmatch(r'[A-Za-z0-9_. -]{1,128}',name) or name in names or kind not in ('D','L') or not cols[4].strip().isdigit():fail('unsupported backup layout')
  size=int(cols[4]); total+=size; names.add(name);rows.append((name,kind))
 if not 2<=len(rows)<=32 or not {'D','L'}<={k for _,k in rows} or total<=0 or total>MAX_BYTES:fail('unsupported restore capacity')
 return rows,total
def restore_sql(rows):
 moves=[]
 for i,(name,kind) in enumerate(rows):
  if not re.fullmatch(r'[A-Za-z0-9_. -]{1,128}',name) or kind not in ('D','L'):fail('unsupported logical file')
  moves.append('MOVE '+literal(name)+' TO '+literal('/var/opt/mssql/data/casher-restore-'+str(i)+('.mdf' if kind=='D' else '.ldf')))
 return 'RESTORE DATABASE ['+RECOVERY_DB+'] FROM DISK='+literal(BACKUP_CONTAINER)+' WITH '+','.join(moves)+',CHECKSUM,RECOVERY;'
def digest(path):
 h=hashlib.sha256()
 with path.open('rb') as f:
  for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
 return h.hexdigest()
def capacity(path,required):
 if shutil.disk_usage(path).free<required:fail('insufficient disk')
def staged_pre_backup_capacity(backup_root,docker_root,allocation):
 # Check each irreversible stage individually before creating a backup. The
 # actual backup will consume capacity; no restore starts until rechecked.
 if not isinstance(allocation,int) or not 0<allocation<=MAX_BYTES:fail('missing reviewed allocation')
 capacity(backup_root,allocation+2*1024**3)
 capacity(docker_root,allocation+2*1024**3)
def staged_post_backup_capacity(docker_root,backup_bytes,allocation):
 if not isinstance(allocation,int) or not 0<allocation<=MAX_BYTES or not isinstance(backup_bytes,int) or not 0<backup_bytes<=allocation+2*1024**3:fail('missing reviewed restore allocation or backup size')
 capacity(docker_root,backup_bytes+allocation+2*1024**3)
# Startup diagnostics operate only before any backup is attached. Never
# emit raw engine logs, runtime error text or environment.
STARTUP_MARKERS={
 'MEMORY_LIMIT_OR_OOM':r'out of memory|oom.kill|cannot allocate memory|unable to allocate memory|requires a machine with at least|insufficient memory',
 'CPU_OR_ARCHITECTURE':r'illegal instruction|sigill|unsupported (cpu|architecture|platform)|cpu.*not supported|avx.*required',
 'EULA_OR_EDITION':r'eula.*(accept|invalid)|license agreement.*(accept|invalid)|invalid product id|unsupported edition',
 'PASSWORD_POLICY':r'password.*(validation failed|does not meet|complexity|policy)',
 'DISK_OR_PERMISSION':r'no space left|not enough space|permission denied|read.only file system|unable to open the physical file',
 'SYSTEM_DB_STARTUP':r"database 'master' cannot be opened|error: 17113|error: 17058|failed to initialize sql server",
 'NETWORK_INITIALIZATION':r'tdssniclient initialization failed|error: 17182',
 'RUNTIME_OR_CGROUP':r'cgroup.*(error|fail|unsupported|not permitted)|seccomp.*(error|fail)|operation not permitted|failed to create.*thread|resource temporarily unavailable',
 'FATAL_ENGINE_ERROR':r'fatal error|cannot continue running|segmentation fault|sigsegv',
 'SQL_DATA_DIRECTORY_ACCESS':r'(?:/var/opt/mssql/(?:data|log|secrets)|master\.mdf|mastlog\.ldf|system data file).{0,160}(?:permission denied|access denied|read.only|operation not permitted|failed|cannot|unable)|(?:permission denied|access denied|read.only|operation not permitted).{0,160}(?:/var/opt/mssql|master\.mdf|mastlog\.ldf)',
 'SQL_DIRECTORY_CREATE_OR_OWNERSHIP':r'(?:chown|chmod|mkdir|cannot create directory).{0,120}(?:permission denied|operation not permitted|read.only file system)',
 'CGROUP_MOUNT_ACCESS':r'(?:/sys/fs/cgroup|cgroup).{0,160}(?:permission denied|read.only|operation not permitted|failed|not found|inaccessible)',
 'SECCOMP_OR_SYSCALL':r'seccomp.{0,120}(?:denied|error|fail)|(?:syscall|mprotect|mmap|prctl).{0,120}(?:operation not permitted|permission denied|not supported)',
 'THREAD_OR_PROCESS_LIMIT':r'(?:pthread_create|create.{0,30}thread|thread creation|fork|clone).{0,120}(?:resource temporarily unavailable|failed|operation not permitted|permission denied|error)',
 'CRASH_DUMP_SECONDARY_ACCESS':r'(?:core dump|crash dump|crash capture|pstack|gdb|dmesg|/proc/[0-9]+/(?:maps|mem|fd)).{0,160}(?:permission denied|operation not permitted|failed|not found)',
 'LOADER_OR_PAL':r'error while loading shared libraries|cannot open shared object file|exec format error|pal.{0,80}initialization.{0,80}failed|invalid mapping of address',
 'FILESYSTEM_READ_ONLY':r'read.only file system|no space left on device|disk quota exceeded',
 'CPU_TOPOLOGY_ASSERT':r'drtlgetprocessor(?:core)?count|sosnumap\.cpp|(?:assert.{0,180}(?:processor|cpu)|(?:processor|cpu).{0,180}(?:assert|topology mismatch)|number of processors.{0,100}(?:mismatch|invalid))',
 'SIGNAL_ABORT':r'\bsigabrt\b|\baborted\b',
 'SIGNAL_SEGFAULT':r'\bsigsegv\b|segmentation fault',
 'PAL_FATAL':r'\bpal.{0,160}(?:fatal|assert|failed)|fatal.{0,160}\bpal\b',
 'ENGINE_READY_MARKER':r'ready for client connections',
}
def classify_startup(raw):
 return [code for code,pattern in STARTUP_MARKERS.items() if re.search(pattern,raw,re.I)] or ['UNCLASSIFIED']
def startup_error_numbers(raw):
 # Only SQL-style decimal error codes; never arbitrary matching message text.
 return sorted({int(x) for x in re.findall(r'\bError:\s*([0-9]{3,6})\s*,\s*Severity:',raw,re.I)})[:12]
def startup_os_error_numbers(raw):
 return sorted({int(x) for x in re.findall(r'(?:operating system error|os error|errno)\s*[:=]?\s*([0-9]{1,5})\b',raw,re.I)})[:12]
def engine_state(name):
 v=json.loads(run(['docker','inspect','--format','{{json .State}}',name]))
 status=v.get('Status')
 if status not in ('created','running','paused','restarting','removing','exited','dead'):status='unknown'
 exit_code=v.get('ExitCode')
 if type(exit_code) is not int or not 0<=exit_code<=255:exit_code=None
 return dict(status=status,oomKilled=v.get('OOMKilled') is True,exitCode=exit_code),str(v.get('Error') or '')
def fatal_reason_codes(raw):
 return sorted(set(re.findall(r'(?im)^\s*Reason:\s*(0x[0-9a-f]{1,8})\s*(?:$|\r)',raw)))[:8]
def early_startup_logs(name):
 # Read at most 512 KiB of the first non-following Docker log stream.
 # No raw contents escape; the caller emits only the same static allowlist.
 limit=512*1024;chunks=[];remaining=limit;deadline=time.monotonic()+15
 with subprocess.Popen(['docker','logs',name],stdout=subprocess.PIPE,stderr=subprocess.STDOUT) as proc:
  try:
   with selectors.DefaultSelector() as sel:
    sel.register(proc.stdout,selectors.EVENT_READ)
    while remaining and time.monotonic()<deadline:
     if not sel.select(max(0,deadline-time.monotonic())):break
     data=os.read(proc.stdout.fileno(),min(65536,remaining))
     if not data:break
     chunks.append(data);remaining-=len(data)
  finally:
   if proc.poll() is None:proc.kill()
   proc.wait(timeout=5)
 return b''.join(chunks).decode('utf-8','replace')
def startup_summary(name,reason):
 try:
  state,error=engine_state(name)
  logs=subprocess.run(['docker','logs','--tail','150',name],capture_output=True,text=True,timeout=20)
  raw=error+'\n'+logs.stdout+'\n'+logs.stderr if logs.returncode==0 else error
  markers=classify_startup(raw) if logs.returncode==0 else ['LOG_UNAVAILABLE']
  early=early_startup_logs(name)
  print(json.dumps(dict(scope='isolated-engine-startup',reason=reason,markers=markers,earlyMarkers=classify_startup(early),earlyFatalReasonCodes=fatal_reason_codes(early),sqlErrorNumbers=startup_error_numbers(early+'\n'+raw),osErrorNumbers=startup_os_error_numbers(early+'\n'+raw),**state),sort_keys=True),flush=True)
 except Exception:print('CASHER_STARTUP_SUMMARY_UNAVAILABLE',flush=True)
def cpu_pair():
 allowed=sorted(os.sched_getaffinity(0))
 if len(allowed)<2 or any(type(x) is not int or x<0 for x in allowed):fail('insufficient allowed host CPUs')
 return ','.join(map(str,allowed[:2]))
def parse_cpu_pair(raw):
 if not re.fullmatch(r'[0-9]{1,7}(?:[-,][0-9]{1,7})',raw):fail('invalid CPU pair')
 a,b=map(int,re.split('[-,]',raw))
 if a>=b or ('-' in raw and b!=a+1):fail('invalid CPU pair')
 return (a,b)
def verify_cpu_pair(name,expected,effective=False):
 configured=run(['docker','inspect','--format','{{.HostConfig.CpusetCpus}}',name])
 if parse_cpu_pair(configured)!=parse_cpu_pair(expected):fail('configured CPU set mismatch')
 if effective:
  observed=run(['docker','exec',name,'awk','$1=="Cpus_allowed_list:" {print $2}', '/proc/self/status'])
  if parse_cpu_pair(observed)!=parse_cpu_pair(expected):fail('effective CPU set mismatch')
  print('CASHER_ISOLATED_CPUSET_VERIFIED_TWO_PERMITTED_CPUS',flush=True)
def create_engine(name,token,password):
 cpus=cpu_pair()
 run(['docker','create','--name',name,'--label','drvo.casher.recovery='+token,'--network','none','--memory','4g','--cpus','2','--cpuset-cpus',cpus,'-e','ACCEPT_EULA=Y','-e','MSSQL_PID=Developer','-e','MSSQL_MEMORY_LIMIT_MB=2048','-e','MSSQL_SA_PASSWORD',IMAGE],env=dict(os.environ,MSSQL_SA_PASSWORD=password))
 verify_cpu_pair(name,cpus)
 return cpus
def isolated_engine_mounts(name):
 if run(['docker','inspect','--format','{{.HostConfig.NetworkMode}}',name])!='none' or run(['docker','port',name]):fail('restore container not isolated')
 mounts=json.loads(run(['docker','inspect','--format','{{json .Mounts}}',name]))
 if any(m['Type']!='volume' for m in mounts):fail('unexpected restore mount')
 return [m['Name'] for m in mounts]
def wait_engine(name,password):
 stage('RESTORE_ENGINE_STARTUP_WAIT')
 deadline=time.monotonic()+360
 while True:
  state,_=engine_state(name)
  if state['status']!='running' or state['oomKilled']:
   stage('RESTORE_ENGINE_STOPPED_OR_OOM');startup_summary(name,'STOPPED_OR_OOM');fail('restore engine stopped')
  try:return int(sql_container(name,password,'master',"SELECT CONVERT(int,SERVERPROPERTY('ProductMajorVersion'));",timeout=12))
  except (ValueError,subprocess.TimeoutExpired):
   if time.monotonic()>deadline:
    startup_summary(name,'STARTUP_TIMEOUT');fail('restore engine unavailable')
   time.sleep(3)
def clean_engine(name,token,created,volumes):
 inspect=subprocess.run(['docker','container','inspect','--format','{{index .Config.Labels "drvo.casher.recovery"}}',name],capture_output=True,text=True,timeout=20)
 if inspect.returncode==0:
  if inspect.stdout.strip()!=token:fail('unexpected recovery container identity')
  if not volumes:
   mounts=json.loads(run(['docker','inspect','--format','{{json .Mounts}}',name]))
   volumes=[m['Name'] for m in mounts if m['Type']=='volume']
  run(['docker','rm','-fv',name],timeout=120)
  if subprocess.run(['docker','container','inspect',name],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0:fail('restore cleanup failed')
  for volume in volumes:
   if subprocess.run(['docker','volume','inspect',volume],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0:fail('restore volume cleanup failed')
 elif created:fail('restore container inspection unavailable')
FS_PROBE_SCRIPT=r"""
set -eu
printf 'UID_GID=%s:%s\n' "$(id -u)" "$(id -g)"
for item in SQL_ROOT:/var/opt/mssql SQL_DATA:/var/opt/mssql/data SQL_LOG:/var/opt/mssql/log SQL_SECRETS:/var/opt/mssql/secrets TMP:/tmp CGROUP:/sys/fs/cgroup; do
 label=${item%%:*}; path=${item#*:}
 if test -d "$path"; then
  meta=$(stat -c '%u:%g:%a' "$path")
  if test -w "$path"; then writable=YES; else writable=NO; fi
  printf '%s=%s:%s\n' "$label" "$meta" "$writable"
 else
  printf '%s=MISSING\n' "$label"
 fi
done
for item in Seccomp NoNewPrivs; do
 value=$(awk -v key="$item:" '$1==key {print $2}' /proc/self/status)
 printf '%s=%s\n' "$item" "${value:-UNKNOWN}"
done
"""
def parse_fs_probe(raw):
 result={}
 expected={'UID_GID','SQL_ROOT','SQL_DATA','SQL_LOG','SQL_SECRETS','TMP','CGROUP','Seccomp','NoNewPrivs'}
 for line in raw.splitlines():
  key,sep,value=line.partition('=')
  if sep!='=' or key not in expected or key in result:fail('unexpected filesystem diagnostic output')
  if key=='UID_GID':pattern=r'[0-9]{1,10}:[0-9]{1,10}'
  elif key in ('Seccomp','NoNewPrivs'):pattern=r'(?:[0-2]|UNKNOWN)'
  else:pattern=r'(?:MISSING|[0-9]{1,10}:[0-9]{1,10}:[0-7]{3,4}:(?:YES|NO))'
  if not re.fullmatch(pattern,value):fail('invalid filesystem diagnostic token')
  result[key]=value
 if set(result)!=expected:fail('incomplete filesystem diagnostic')
 return result
def filesystem_probe():
 stage('STARTUP_FILESYSTEM_PROBE')
 token=uuid.uuid4().hex;name='drvo-casher-recovery-'+token;created=False;volumes=[]
 try:
  # Same image default user, no credential, no host bind, no extra privilege,
  # same limits; fixed shell only inspects the blank image's own filesystem.
  run(['docker','create','--name',name,'--label','drvo.casher.recovery='+token,'--network','none','--memory','4g','--cpus','2','--entrypoint','/bin/sh',IMAGE,'-c',FS_PROBE_SCRIPT])
  created=True;volumes=isolated_engine_mounts(name)
  print('CASHER_BLANK_IMAGE_VOLUME_COUNT='+str(len(volumes)))
  raw=run(['docker','start','-a',name],timeout=45)
  print(json.dumps(dict(scope='isolated-blank-filesystem',**parse_fs_probe(raw)),sort_keys=True))
 finally:clean_engine(name,token,created,volumes)
def startup_probe(live=True):
 stage('STARTUP_RESOURCE_PROOF')
 if run(['docker','ps','-a','--filter','label=drvo.casher.recovery','--format','{{.ID}}']):fail('prior recovery container requires separate identity review')
 run(['docker','image','inspect',IMAGE])
 docker_root=Path(run(['docker','info','--format','{{.DockerRootDir}}']))
 capacity(docker_root,6*1024**3)
 mem=re.search(r'^MemAvailable:\s+(\d+) kB$',Path('/proc/meminfo').read_text(),re.M)
 if not mem or int(mem[1])<(6 if live else 4)*1024**2:fail('insufficient isolated recovery memory')
 host=run(['docker','info','--format','{{.OSType}}|{{.Architecture}}|{{.CgroupVersion}}']).split('|')
 image=run(['docker','image','inspect','--format','{{.Os}}|{{.Architecture}}',IMAGE]).split('|')
 if len(host)!=3 or len(image)!=2:fail('unknown engine platform')
 driver=run(['docker','info','--format','{{.Driver}}'])
 user=run(['docker','image','inspect','--format','{{.Config.User}}',IMAGE])
 driver=driver if driver in ('overlay2','overlayfs','fuse-overlayfs','vfs','btrfs','zfs','devicemapper','aufs') else 'OTHER'
 user=user if re.fullmatch(r'(?:mssql|[0-9]{1,10})(?::[0-9]{1,10})?',user) else ('DEFAULT_ROOT' if not user else 'OTHER')
 print(json.dumps(dict(scope='isolated-image-runtime',storageDriver=driver,imageUser=user,image=IMAGE),sort_keys=True))
 aliases={'x86_64':'amd64','aarch64':'arm64','amd64':'amd64','arm64':'arm64'}
 arch=aliases.get(host[1],'OTHER');image_arch=aliases.get(image[1],'OTHER')
 flags=set()
 for line in Path('/proc/cpuinfo').read_text().splitlines():
  if line.startswith('flags') and ':' in line:flags.update(line.split(':',1)[1].split())
 print(json.dumps(dict(scope='isolated-engine-platform',hostLinux=host[0]=='linux',imageLinux=image[0]=='linux',architectureMatch=arch==image_arch and arch!='OTHER',hostArchitecture=arch,cgroupVersion=host[2] if host[2] in ('1','2') else 'OTHER',cpuAVX='avx' in flags,cpuAVX2='avx2' in flags),sort_keys=True))
 if host[0]!='linux' or image[0]!='linux' or arch!=image_arch or arch=='OTHER':fail('platform mismatch')
 filesystem_probe()
 token=uuid.uuid4().hex;name='drvo-casher-recovery-'+token
 password='Fixture!Aa9'+secrets.token_hex(24);created=False;volumes=[]
 try:
  stage('STARTUP_CONTAINER_CREATE');cpus=create_engine(name,token,password);created=True
  stage('STARTUP_CONTAINER_START')
  try:run(['docker','start',name])
  except Exception:startup_summary(name,'START_FAILED');raise
  volumes=isolated_engine_mounts(name)
  if wait_engine(name,password)!=17:fail('unexpected SQL engine major')
  verify_cpu_pair(name,cpus,effective=True)
 finally:clean_engine(name,token,created,volumes)
 print('CASHER_ISOLATED_ENGINE_STARTUP_VERIFIED_NO_BACKUP_ATTACHED')
def startup(approval):
 if os.geteuid()!=0 or not re.fullmatch(r'[A-Za-z0-9_.:/-]{8,180}',approval):fail('trusted startup diagnostic approval required')
 startup_probe()
def restore_isolated(backup,source_major,expected_sha,live=False,expected_allocation=None):
 stage('RESTORE_RETAINED_FILE_HASH')
 if not backup.is_file() or backup.is_symlink() or digest(backup)!=expected_sha:fail('backup integrity mismatch')
 token=uuid.uuid4().hex;name='drvo-casher-recovery-'+token
 password='Fixture!Aa9'+secrets.token_hex(24)
 # Image must already have been reviewed and staged; never pull during recovery.
 stage('RESTORE_IMAGE_AND_CAPACITY')
 run(['docker','image','inspect',IMAGE])
 docker_root=Path(run(['docker','info','--format','{{.DockerRootDir}}']))
 if live:
  staged_post_backup_capacity(docker_root,backup.stat().st_size,expected_allocation)
 else:capacity(docker_root,backup.stat().st_size+1024**3)
 mem=re.search(r'^MemAvailable:\s+(\d+) kB$',Path('/proc/meminfo').read_text(),re.M)
 if not mem or int(mem[1])<(6 if live else 4)*1024**2:fail('insufficient isolated recovery memory')
 created=False;volumes=[]
 try:
  stage('RESTORE_CONTAINER_CREATE');cpus=create_engine(name,token,password);created=True
  stage('RESTORE_CONTAINER_START')
  try:run(['docker','start',name])
  except Exception:startup_summary(name,'START_FAILED');raise
  volumes=isolated_engine_mounts(name)
  major=wait_engine(name,password)
  verify_cpu_pair(name,cpus,effective=True)
  if major!=source_major:fail('restore engine differs from source')
  version=sql_container(name,password,'master',"SELECT CONVERT(varchar(40),SERVERPROPERTY('ProductVersion'));")
  if not re.fullmatch(r'17\.[0-9]+\.[0-9]+\.[0-9]+',version):fail('unknown SQL engine version')
  stage('RESTORE_COPY_AND_HASH')
  run(['docker','cp',str(backup),name+':'+BACKUP_CONTAINER],timeout=300)
  run(['docker','exec','-u','0',name,'chown','mssql:root',BACKUP_CONTAINER])
  run(['docker','exec','-u','0',name,'chmod','400',BACKUP_CONTAINER])
  if run(['docker','exec',name,'sha256sum',BACKUP_CONTAINER]).split()[0]!=expected_sha:fail('isolated copy mismatch')
  stage('RESTORE_CHECKSUM_VERIFY')
  sql_container(name,password,'master','RESTORE VERIFYONLY FROM DISK='+literal(BACKUP_CONTAINER)+' WITH CHECKSUM;')
  stage('RESTORE_FILELIST_CAPACITY')
  rows,total=parse_filelist(sql_container(name,password,'master','RESTORE FILELISTONLY FROM DISK='+literal(BACKUP_CONTAINER)+';'))
  capacity(docker_root,total+(2 if live else 1)*1024**3)
  if sql_container(name,password,'master',"SELECT COUNT(*) FROM sys.databases WHERE name=N'"+RECOVERY_DB+"';")!='0':fail('restore target exists')
  stage('RESTORE_DATABASE')
  sql_container(name,password,'master',restore_sql(rows))
  stage('RESTORE_INTEGRITY')
  sql_container(name,password,'master',"DBCC CHECKDB(N'"+RECOVERY_DB+"') WITH NO_INFOMSGS,ALL_ERRORMSGS;")
  stage('RESTORE_HISTORY_LINK')
  if sql_container(name,password,'master',"SELECT COUNT(*) FROM msdb.dbo.restorehistory r JOIN msdb.dbo.backupset b ON b.backup_set_id=r.backup_set_id WHERE r.destination_database_name=N'"+RECOVERY_DB+"' AND b.database_name=N'last132' AND b.is_copy_only=1 AND b.has_backup_checksums=1 AND b.is_damaged=0;")!='1':fail('restore linkage unverified')
  return {'restoreDatabase':RECOVERY_DB,'restoreEngineMajor':major,'restoreEngineImage':IMAGE,'restoreEngineVersion':version,'copyOnly':True,'checksumVerified':True,'restoreVerified':True,'integrityVerified':True}
 finally:clean_engine(name,token,created,volumes)
def protected(path,mode,directory=False):
 s=path.lstat()
 if s.st_uid!=0 or stat.S_IMODE(s.st_mode)!=mode or not (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode)):fail('unprotected operator configuration')
def exact_hex(value,n):return isinstance(value,str) and re.fullmatch('[0-9a-f]{'+str(n)+'}',value) is not None
def check_binding(infra,source,manifest,plan,plan_ref,registry):
 if not exact_hex(infra,40) or not exact_hex(source,40) or not exact_hex(manifest,64) or not exact_hex(plan,64) or not exact_hex(registry,64) or not re.fullmatch(r'[A-Za-z0-9_.:/-]{8,180}',plan_ref):fail('invalid candidate/PLAN approval binding')
def verify_plan_receipt(infra,source,manifest,plan,plan_ref,registry):
 receipt=ROOT/('plan-'+source+'-'+manifest+'-'+plan+'.json')
 protected(receipt,0o600)
 if receipt.stat().st_size>8192:fail('PLAN receipt too large')
 proof=json.loads(receipt.read_text())
 expected=dict(status='ready-to-apply',database='last132',infraSha=infra,accountingSourceSha=source,accountingManifestDigest=manifest,accountingPlanDigest=plan,planApprovalRef=plan_ref,registryManifestDigest=registry,pendingMigrationId=53,pendingMigrationKey='casher-accounting-additive-v1')
 if not exact_hex(proof.get('registeredRowsDigest'),64) or any(proof.get(k)!=v for k,v in expected.items()):fail('actual PLAN receipt binding mismatch')
 checked=datetime.datetime.fromisoformat(proof['verifiedAtUtc'])
 age=(datetime.datetime.now(datetime.timezone.utc)-checked).total_seconds()
 if not 0<=age<=86400:fail('actual PLAN receipt expired')
 return proof
def check_prior_backup(folder,source,plan):
 stage('PRIOR_BACKUP_SCAN')
 # Only fixed Casher-generated names; no paths or records are emitted.
 intent=ROOT/('recovery-intent-'+source+'-'+plan+'.json')
 if intent.exists() or intent.is_symlink():stage('PRIOR_INTENT_PRESENT');fail('prior attempt requires review')
 count=0
 for entry in folder.iterdir():
  if not re.fullmatch(r'casher-accounting-[0-9a-f]{32}\.bak',entry.name):continue
  receipt=ROOT/(entry.stem+'.receipt.json')
  if not receipt.exists() or receipt.is_symlink():count+=1
  else:
   protected(receipt,0o600)
   v=json.loads(receipt.read_text())
   if v.get('accountingSourceSha')==source:count+=1
 if count:stage('PRIOR_BACKUP_REVIEW_REQUIRED');fail('prior backup evidence')
 stage('PRIOR_BACKUP_NONE_OBSERVED')
 return intent
# Fixed typed scalar queries: do not combine nullable path and aggregate size
# in one SQLCMD row. Only the previously established Linux backup directory
# can be considered if the server property returns SQL NULL.
SOURCE_MAJOR_SQL="SELECT CONVERT(int,SERVERPROPERTY('ProductMajorVersion'));"
SOURCE_SIZE_SQL="SELECT COALESCE(SUM(CONVERT(bigint,size)),0)*CONVERT(bigint,8192) FROM sys.master_files WHERE database_id=DB_ID(N'last132');"
NATIVE_PATH_SQL="SELECT CASE WHEN SERVERPROPERTY('InstanceDefaultBackupPath') IS NULL THEN N'CASHER_PATH_UNAVAILABLE' ELSE CONVERT(nvarchar(4000),SERVERPROPERTY('InstanceDefaultBackupPath')) END;"
FIXED_BACKUP_FALLBACK='/var/opt/mssql/backup'
def typed_uint(raw):
 if not isinstance(raw,str) or not re.fullmatch(r'[0-9]{1,20}',raw):fail('invalid scalar metadata')
 return int(raw)
def native_backup_path(raw):
 if raw=='CASHER_PATH_UNAVAILABLE':return Path(FIXED_BACKUP_FALLBACK),True
 if not isinstance(raw,str) or not re.fullmatch(r'/[A-Za-z0-9_./-]{1,400}',raw):fail('invalid native path metadata')
 path=Path(raw.rstrip('/'))
 if not path.is_absolute() or '..' in path.parts or str(path)!=raw.rstrip('/'):fail('noncanonical native path')
 return path,False
def mib_bucket(value):
 return (value+1024**2-1)//1024**2
def source_metadata(q,diagnostic=False,used_q=None):
 stage('SQL_SOURCE_VERSION')
 major=typed_uint(q(SOURCE_MAJOR_SQL))
 if major!=17:fail('source version')
 stage('SQL_SOURCE_ALLOCATION_QUERY')
 raw_size=q(SOURCE_SIZE_SQL)
 stage('SQL_SOURCE_ALLOCATION_PARSE')
 size=typed_uint(raw_size)
 if not size:fail('zero allocation')
 if diagnostic:
  print('CASHER_SOURCE_ALLOCATED_MIB_CEIL='+str(mib_bucket(size)),flush=True)
  print('CASHER_SOURCE_ALLOCATION_CAP='+('PASS' if size<=MAX_BYTES else 'EXCEEDED'),flush=True)
  # Diagnostic-only aggregate physical page usage; no table or data reads.
  if used_q is not None:
   stage('SQL_SOURCE_USED_DATA')
   data=typed_uint(used_q("SELECT CASE WHEN COUNT(*)>0 AND COUNT(FILEPROPERTY(name,'SpaceUsed'))=COUNT(*) THEN SUM(CONVERT(bigint,FILEPROPERTY(name,'SpaceUsed')))*CONVERT(bigint,8192) ELSE NULL END FROM sys.database_files WHERE type=0;"))
   print('CASHER_SOURCE_USED_DATA_MIB_CEIL='+str(mib_bucket(data)),flush=True)
   stage('SQL_SOURCE_USED_LOG')
   log=typed_uint(used_q('SELECT CONVERT(bigint,used_log_space_in_bytes) FROM sys.dm_db_log_space_usage;'))
   print('CASHER_SOURCE_USED_LOG_MIB_CEIL='+str(mib_bucket(log)),flush=True)
 elif size>MAX_BYTES:
  stage('SQL_SOURCE_ALLOCATION_CAP_EXCEEDED');fail('source allocation outside reviewed cap')
 stage('SQL_NATIVE_BACKUP_PROPERTY')
 folder,fallback=native_backup_path(q(NATIVE_PATH_SQL))
 if fallback:stage('SQL_NATIVE_BACKUP_FALLBACK')
 # Verify the directory from SQL Server's own filesystem, then independently
 # verify host visibility/canonical path/mode in preflight. No raw path printed.
 stage('SQL_SERVER_DIRECTORY_PROOF')
 if typed_uint(q('SELECT CONVERT(int,file_is_a_directory) FROM sys.dm_os_file_exists('+literal(str(folder))+');'))!=1:fail('SQL-native backup directory unavailable')
 return major,folder,size
def sql_service_identity(q,folder):
 stage('SQL_SERVICE_IDENTITY')
 # SQL Server's ProcessID property can be virtual on Linux. Bind the exact
 # local SQL endpoint to the native listening socket owner instead.
 if q("SELECT CASE WHEN DB_NAME()=N'master' AND DB_ID(N'last132') IS NOT NULL AND CONVERT(int,SERVERPROPERTY('ProductMajorVersion'))=17 THEN 1 ELSE 0 END;")!='1':fail('SQL identity mismatch')
 inodes=set()
 for table in (Path('/proc/net/tcp'),Path('/proc/net/tcp6')):
  for line in table.read_text().splitlines()[1:]:
   fields=line.split()
   if len(fields)<10:fail('unexpected listener metadata')
   address,port=fields[1].split(':')
   if port=='0599' and fields[3]=='0A' and address in ('00000000','0100007F','00000000000000000000000000000000','0000000000000000FFFF00000100007F'):
    inodes.add(fields[9])
 if not inodes:fail('fixed SQL listener unavailable')
 verified=set();identities=set()
 for proc in Path('/proc').iterdir():
  if not proc.name.isdigit():continue
  try:
   if (proc/'comm').read_text().strip()!='sqlservr':continue
   if (proc/'exe').resolve().name!='sqlservr':continue
   owned=set()
   for fd in (proc/'fd').iterdir():
    try:
     match=re.fullmatch(r'socket:\[(\d+)\]',os.readlink(fd))
     if match and match[1] in inodes:owned.add(match[1])
    except FileNotFoundError:continue
   if not owned:continue
   status=(proc/'status').read_text()
   uid=re.search(r'^Uid:\s+\d+\s+(\d+)\s+\d+\s+\d+$',status,re.M)
   gid=re.search(r'^Gid:\s+\d+\s+(\d+)\s+\d+\s+\d+$',status,re.M)
   if not uid or not gid or int(uid[1])==0:fail('SQL service identity unavailable')
   native=(proc/'root'/str(folder).lstrip('/')).stat();host=folder.stat()
   if (native.st_dev,native.st_ino)!=(host.st_dev,host.st_ino):fail('SQL service native filesystem differs')
   verified.update(owned);identities.add((int(uid[1]),int(gid[1])))
  except FileNotFoundError:continue
  except PermissionError:continue
 if verified!=inodes or len(identities)!=1:fail('fixed SQL listener owner unverified')
 return next(iter(identities))
def private_storage(folder,uid,gid,create=False):
 stage('BACKUP_PARENT_SAFETY')
 st=folder.lstat()
 if not stat.S_ISDIR(st.st_mode) or folder.resolve()!=folder or st.st_uid not in (0,uid) or stat.S_IMODE(st.st_mode)&0o022:fail('unsafe native backup parent')
 child=folder/PRIVATE_CHILD
 stage('PRIVATE_BACKUP_DIRECTORY')
 if not child.exists() and not child.is_symlink():
  if not create:fail('private backup directory required')
  fd=os.open(folder,os.O_DIRECTORY|os.O_RDONLY|os.O_NOFOLLOW)
  try:
   os.mkdir(PRIVATE_CHILD,0o700,dir_fd=fd)
   os.chown(PRIVATE_CHILD,uid,gid,dir_fd=fd,follow_symlinks=False)
   os.fsync(fd)
  finally:os.close(fd)
 st=child.lstat()
 if not stat.S_ISDIR(st.st_mode) or child.resolve()!=child or st.st_uid!=uid or st.st_gid!=gid or stat.S_IMODE(st.st_mode)!=0o700:fail('unsafe existing private backup directory')
 return child
def verify_private_sql(q,child):
 stage('PRIVATE_SQL_DIRECTORY_PROOF')
 if typed_uint(q('SELECT CONVERT(int,file_is_a_directory) FROM sys.dm_os_file_exists('+literal(str(child))+');'))!=1:fail('SQL server cannot see private directory')
def prepare_storage(approval,infra,source,manifest,plan,plan_ref,registry,prior_infra):
 stage('STORAGE_APPROVAL_BINDING')
 check_binding(prior_infra,source,manifest,plan,plan_ref,registry)
 if os.geteuid()!=0 or not exact_hex(infra,40) or not re.fullmatch(r'[A-Za-z0-9_.:/-]{8,180}',approval):fail('trusted storage approval required')
 os.umask(0o077);protected(ROOT,0o700,True)
 verify_plan_receipt(prior_infra,source,manifest,plan,plan_ref,registry)
 login=sys.stdin.readline().rstrip('\n');password=sys.stdin.readline().rstrip('\n')
 if not re.fullmatch(r'[A-Za-z0-9_.-]{1,128}',login) or not password or '\n' in password or '\r' in password:fail('invalid protected credentials')
 q=lambda query:sql_local(login,password,'master',query)
 major,folder,size=source_metadata(q)
 if not folder.is_absolute() or folder.resolve()!=folder or not folder.is_dir():fail('native backup path unavailable')
 stage('STORAGE_RESOURCE_PRECHECK')
 run(['docker','image','inspect',IMAGE])
 docker_root=Path(run(['docker','info','--format','{{.DockerRootDir}}']))
 staged_pre_backup_capacity(folder,docker_root,size)
 mem=re.search(r'^MemAvailable:\s+(\d+) kB$',Path('/proc/meminfo').read_text(),re.M)
 if not mem or int(mem[1])<6*1024**2:fail('insufficient isolated recovery memory reserve')
 uid,gid=sql_service_identity(q,folder)
 child=private_storage(folder,uid,gid,create=True)
 verify_private_sql(q,child)
 print('CASHER_PRIVATE_BACKUP_STORAGE_VERIFIED')
def preflight(approval,infra,source,manifest,plan,plan_ref,registry,diagnostic=False):
 stage('APPROVAL_BINDING')
 check_binding(infra,source,manifest,plan,plan_ref,registry)
 if os.geteuid()!=0 or not re.fullmatch(r'[A-Za-z0-9_.:/-]{8,180}',approval):fail('trusted DBA approval reference required')
 stage('PROTECTED_ROOT');protected(ROOT,0o700,True)
 stage('PROTECTED_PLAN');plan_proof=verify_plan_receipt(infra,source,manifest,plan,plan_ref,registry)
 stage('DBA_INPUT')
 login=sys.stdin.readline().rstrip('\n');password=sys.stdin.readline().rstrip('\n')
 if not re.fullmatch(r'[A-Za-z0-9_.-]{1,128}',login) or not password or '\n' in password or '\r' in password:fail('invalid protected credentials')
 q=lambda query:sql_local(login,password,'master',query)
 stage('SQL_IDENTITY')
 if q("SELECT CASE WHEN DB_NAME()=N'master' AND DB_ID(N'last132') IS NOT NULL AND CONVERT(int,SERVERPROPERTY('ProductMajorVersion'))=17 THEN 1 ELSE 0 END;")!='1':fail('SQL identity mismatch')
 stage('SQL_SOURCE_STATE')
 if q("SELECT COUNT(*) FROM sys.databases WHERE name=N'last132' AND state_desc=N'ONLINE' AND is_encrypted=0;")!='1':fail('source offline/unknown or encrypted')
 major,folder,size=source_metadata(q,diagnostic,lambda query:sql_local(login,password,'last132',query))
 stage('BACKUP_PATH_ABSOLUTE')
 if not folder.is_absolute() or folder.resolve()!=folder:fail('noncanonical path')
 stage('BACKUP_PATH_VISIBLE')
 if not folder.is_dir():fail('native backup path unavailable')
 # Report all bounded host capacity signals before any capacity or private
 # folder refusal in diagnostic; no path/raw values are emitted.
 root_folder=folder
 stage('PINNED_IMAGE');run(['docker','image','inspect',IMAGE])
 stage('RECOVERY_RESOURCE_METADATA')
 docker_root=Path(run(['docker','info','--format','{{.DockerRootDir}}']))
 mem=re.search(r'^MemAvailable:\s+(\d+) kB$',Path('/proc/meminfo').read_text(),re.M)
 if diagnostic:
  print('CASHER_BACKUP_DISK_FREE_MIB_FLOOR='+str(shutil.disk_usage(folder).free//1024**2),flush=True)
  print('CASHER_RECOVERY_DISK_FREE_MIB_FLOOR='+str(shutil.disk_usage(docker_root).free//1024**2),flush=True)
  print('CASHER_BACKUP_AND_DOCKER_SAME_FILESYSTEM='+('YES' if folder.stat().st_dev==docker_root.stat().st_dev else 'NO'),flush=True)
  if mem:print('CASHER_HOST_AVAILABLE_MEMORY_MIB_FLOOR='+str(int(mem[1])//1024),flush=True)
 stage('BACKUP_DISK_CAPACITY');capacity(folder,size+2*1024**3)
 stage('RECOVERY_DISK_CAPACITY')
 # Staging permission is not restore permission: independently prove each
 # allocation before backup, then inspect actual remaining disk + backup size.
 staged_pre_backup_capacity(folder,docker_root,size)
 if diagnostic:print('CASHER_STAGING_INDIVIDUAL_CAPACITY_PASS_ACTUAL_RESTORE_RECHECK_REQUIRED',flush=True)
 stage('RECOVERY_MEMORY_RESERVE')
 if not mem or int(mem[1])<6*1024**2:fail('insufficient isolated recovery memory reserve')
 intent=check_prior_backup(root_folder,source,plan)
 if size>MAX_BYTES:
  stage('SQL_SOURCE_ALLOCATION_CAP_EXCEEDED');fail('source allocation outside reviewed cap')
 uid,gid=sql_service_identity(q,root_folder)
 folder=private_storage(root_folder,uid,gid)
 verify_private_sql(q,folder)
 intent=check_prior_backup(folder,source,plan)
 stage('PREFLIGHT_READY')
 return q,folder,major,plan_proof,intent,size
def diagnose(approval,infra,source,manifest,plan,plan_ref,registry,prior_infra):
 if not exact_hex(infra,40) or not exact_hex(prior_infra,40):fail('invalid infrastructure SHA')
 # Current workflow SHA is authenticated separately; prior SHA only identifies the
 # exact protected historical PLAN for diagnostics, never authorizes a backup.
 preflight(approval,prior_infra,source,manifest,plan,plan_ref,registry,diagnostic=True)
 print('CASHER_RECOVERY_READ_ONLY_PREFLIGHT_VERIFIED')
def production(approval,infra,source,manifest,plan,plan_ref,registry):
 os.umask(0o077)
 q,folder,major,plan_proof,intent,size=preflight(approval,infra,source,manifest,plan,plan_ref,registry)
 stage('BACKUP_INTENT')
 path=folder/('casher-accounting-'+uuid.uuid4().hex+'.bak')
 if path.exists() or path.is_symlink():fail('backup path collision')
 with intent.open('x') as f:
  os.chmod(intent,0o600);json.dump(dict(approvalRef=approval,backupId=path.name,sourceSha=source,planDigest=plan),f);f.flush();os.fsync(f.fileno())
 fd=os.open(ROOT,os.O_RDONLY|os.O_DIRECTORY)
 try:os.fsync(fd)
 finally:os.close(fd)
 stage('BACKUP_EXECUTION')
 q(fixed_backup_sql(path))
 stage('BACKUP_FILE_VERIFICATION')
 if not path.is_file() or path.is_symlink() or not path.stat().st_size:fail('backup inaccessible on native host')
 os.chmod(path,0o600);sha=digest(path)
 if path.stat().st_size>size+2*1024**3:fail('actual backup size exceeds staged reserve')
 stage('ISOLATED_RESTORE')
 proof=restore_isolated(path,major,sha,live=True,expected_allocation=size)
 stage('RECOVERY_RECEIPT')
 receipt=dict(scope='production-recovery',sourceDatabase='last132',sourceEngineMajor=major,backupId=path.name,backupSha256=sha,approvalRef=approval,infraSha=infra,accountingSourceSha=source,accountingManifestDigest=manifest,accountingPlanDigest=plan,planApprovalRef=plan_ref,registryManifestDigest=registry,pendingMigrationId=53,pendingMigrationKey='casher-accounting-additive-v1',registeredRowsDigest=plan_proof['registeredRowsDigest'],verifiedAtUtc=datetime.datetime.now(datetime.timezone.utc).isoformat(),**proof)
 out=ROOT/(path.stem+'.receipt.json')
 with out.open('x') as f:
  os.chmod(out,0o600);json.dump(receipt,f,sort_keys=True,separators=(',',':'));f.flush();os.fsync(f.fileno())
 print(json.dumps(dict(receipt=receipt,receiptSha256=digest(out),backupReference=path.name+':sha256:'+sha,restoreVerifiedReference='sha256:'+digest(out)),sort_keys=True))
def retained_history_sql(path,intent_age):
 # Exact protected path is derived only from the original intent, not caller
 # input. Return count only; no media path/LSN/customer data is emitted.
 if not re.fullmatch(r'/[A-Za-z0-9_./-]+/drvo-casher-private/casher-accounting-[0-9a-f]{32}\.bak',str(path)) or '..' in Path(path).parts or not 0<=intent_age<=86400:fail('retained backup identity invalid')
 return "SELECT COUNT(*) FROM msdb.dbo.backupset b JOIN msdb.dbo.backupmediafamily m ON m.media_set_id=b.media_set_id WHERE b.database_name=N'last132' AND b.type='D' AND b.is_copy_only=1 AND b.has_backup_checksums=1 AND b.is_damaged=0 AND m.device_type=2 AND m.physical_device_name="+literal(str(path))+" AND DATEDIFF_BIG(second,b.backup_start_date,GETDATE()) BETWEEN 0 AND "+str(intent_age+120)+" AND DATEDIFF_BIG(second,b.backup_finish_date,GETDATE()) BETWEEN 0 AND 86400 AND (SELECT COUNT(*) FROM msdb.dbo.backupmediafamily x WHERE x.media_set_id=b.media_set_id)=1;"
def retained_identity(folder,source,plan,original,uid,gid):
 stage('RESUME_PROTECTED_ORIGINAL_INTENT')
 intent=ROOT/('recovery-intent-'+source+'-'+plan+'.json')
 protected(intent,0o600)
 if intent.stat().st_size>4096:fail('intent too large')
 v=json.loads(intent.read_text())
 if v.get('approvalRef')!=original or v.get('sourceSha')!=source or v.get('planDigest')!=plan or not re.fullmatch(r'casher-accounting-[0-9a-f]{32}\.bak',v.get('backupId','')):fail('intent binding mismatch')
 path=folder/v['backupId'];out=ROOT/(path.stem+'.receipt.json')
 if out.exists() or out.is_symlink():fail('recovery receipt already exists')
 stage('RESUME_RETAINED_FILE_IDENTITY')
 st=path.lstat();age=int(time.time()-intent.stat().st_mtime)
 if not stat.S_ISREG(st.st_mode) or path.resolve()!=path or st.st_uid!=uid or st.st_gid!=gid or stat.S_IMODE(st.st_mode)!=0o600 or st.st_nlink!=1 or st.st_size<=0 or not 0<=age<=86400 or st.st_mtime<intent.stat().st_mtime-5 or st.st_mtime>time.time()+5:fail('retained backup metadata mismatch')
 return path,out,age
def resume_existing(approval,infra,source,manifest,plan,plan_ref,registry,prior_infra,original):
 stage('RESUME_APPROVAL_BINDING')
 if not exact_hex(infra,40) or not re.fullmatch(r'[A-Za-z0-9_.:/-]{8,180}',approval) or not re.fullmatch(r'[A-Za-z0-9_.:/-]{8,180}',original):fail('resume approval required')
 check_binding(prior_infra,source,manifest,plan,plan_ref,registry)
 if os.geteuid()!=0:fail('trusted restore operator required')
 os.umask(0o077);protected(ROOT,0o700,True)
 stage('RESUME_PROTECTED_PLAN');proof_plan=verify_plan_receipt(prior_infra,source,manifest,plan,plan_ref,registry)
 stage('RESUME_DBA_INPUT')
 login=sys.stdin.readline().rstrip('\n');password=sys.stdin.readline().rstrip('\n')
 if not re.fullmatch(r'[A-Za-z0-9_.-]{1,128}',login) or not password or '\n' in password or '\r' in password:fail('invalid protected credentials')
 q=lambda query:sql_local(login,password,'master',query)
 major,folder,size=source_metadata(q)
 if not folder.is_absolute() or folder.resolve()!=folder or not folder.is_dir():fail('native backup path unavailable')
 uid,gid=sql_service_identity(q,folder);child=private_storage(folder,uid,gid)
 verify_private_sql(q,child)
 path,out,age=retained_identity(child,source,plan,original,uid,gid)
 stage('RESUME_EXACT_BACKUP_HISTORY')
 if q(retained_history_sql(path,age))!='1':fail('retained backup history not unique/verified')
 stage('RESUME_NO_UNPROVED_ORPHANS')
 if run(['docker','ps','-a','--filter','label=drvo.casher.recovery','--format','{{.ID}}']):fail('prior recovery container requires separate identity review')
 stage('RESUME_RETAINED_BACKUP_HASH')
 sha=digest(path)
 if path.stat().st_size>size+2*1024**3:fail('retained backup size exceeds reserve')
 proof=restore_isolated(path,major,sha,live=True,expected_allocation=size)
 stage('RESUME_RECOVERY_RECEIPT')
 receipt=dict(scope='production-recovery',sourceDatabase='last132',sourceEngineMajor=major,backupId=path.name,backupSha256=sha,approvalRef=original,resumeApprovalRef=approval,infraSha=prior_infra,restoreInfraSha=infra,accountingSourceSha=source,accountingManifestDigest=manifest,accountingPlanDigest=plan,planApprovalRef=plan_ref,registryManifestDigest=registry,pendingMigrationId=53,pendingMigrationKey='casher-accounting-additive-v1',registeredRowsDigest=proof_plan['registeredRowsDigest'],verifiedAtUtc=datetime.datetime.now(datetime.timezone.utc).isoformat(),**proof)
 with out.open('x') as f:
  os.chmod(out,0o600);json.dump(receipt,f,sort_keys=True,separators=(',',':'));f.flush();os.fsync(f.fileno())
 print(json.dumps(dict(receipt=receipt,receiptSha256=digest(out),backupReference=path.name+':sha256:'+sha,restoreVerifiedReference='sha256:'+digest(out)),sort_keys=True))
def prepare(approval):
 if os.geteuid()!=0 or not re.fullmatch(r'[A-Za-z0-9_.:/-]{8,180}',approval):fail('trusted preparation approval reference required')
 os.umask(0o077)
 if not ROOT.exists() and not ROOT.is_symlink():ROOT.mkdir(mode=0o700)
 protected(ROOT,0o700,True)
 docker_root=Path(run(['docker','info','--format','{{.DockerRootDir}}']))
 capacity(docker_root,8*1024**3)
 mem=re.search(r'^MemAvailable:\s+(\d+) kB$',Path('/proc/meminfo').read_text(),re.M)
 if not mem or int(mem[1])<6*1024**2:fail('insufficient isolated recovery memory reserve')
 try:run(['docker','image','inspect',IMAGE])
 except ValueError:run(['docker','pull',IMAGE],timeout=900)
 capacity(docker_root,6*1024**3)
 # Docker accepts only the exact pinned registry image, no tag or external input.
 if IMAGE not in json.loads(run(['docker','image','inspect','--format','{{json .RepoDigests}}',IMAGE])):fail('image digest unverified')
 print(json.dumps(dict(status='PREPARED',image=IMAGE,approvalRef=approval)))
def interrupted(signum,frame):
 raise InterruptedError('recovery interrupted; no receipt')
if __name__=='__main__':
 for signum in (signal.SIGHUP,signal.SIGTERM,signal.SIGINT):signal.signal(signum,interrupted)
 try:
  if len(sys.argv)==3 and sys.argv[1]=='prepare':prepare(sys.argv[2])
  elif len(sys.argv)==3 and sys.argv[1]=='startup':startup(sys.argv[2])
  elif len(sys.argv)==9 and sys.argv[1]=='recovery':production(*sys.argv[2:])
  elif len(sys.argv)==10 and sys.argv[1]=='diagnose':diagnose(*sys.argv[2:])
  elif len(sys.argv)==10 and sys.argv[1]=='storage':prepare_storage(*sys.argv[2:])
  elif len(sys.argv)==11 and sys.argv[1]=='resume':resume_existing(*sys.argv[2:])
  else:fail('unknown operation')
 except Exception:
  print('CASHER_RECOVERY_NOT_VERIFIED_STAGE='+STAGE,file=sys.stderr);sys.exit(1)
