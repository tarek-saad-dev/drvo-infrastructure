#!/usr/bin/env python3
"""Owner-gated fixed loopback member booking readiness only. No SQL/config writes."""
import json,os,pwd,re,shlex,subprocess,sys,tempfile
from pathlib import Path
OWNER='tarek-saad-dev'
REPO=OWNER+'/drvo-infrastructure'
PREFIX='drvo casher member booking runtime readiness | APPROVE READ ONLY MEMBER BOOKING RUNTIME READINESS | '
APP=Path('/home/casher/app')
# The reviewed infrastructure workflow embeds an exact reviewed deployment pin.
# Immutable reviewed source/deploy attestation; not a live GitHub API check.
# A blank/unreviewed pin refuses BEFORE SSH; no dynamic target.
PIN=None
BOOLEAN_KEYS=['localTarget','localSqlServer','databaseIdentityMatches','principalIdentityMatches','metadataVisible','cutAuthConfigured','cutTenantMapped','cutCanonicalBranches','cutGleemMapped','cutCampMapped','cutCanonicalMappingsUnique','cutNoUnexpectedActiveMappings','cutCanonicalPairVerified','bookingEntitled','memberSessionSchemaReady','cancellationEnabled','rescheduleEnabled','slotClaimsEnforced','cancellationSchemaReady','rescheduleSchemaReady','cancellationActivationReady','rescheduleActivationReady','cancellationActiveReady','rescheduleActiveReady']
NODE="'use strict';\nconst fs=require('node:fs'),dotenv=require('dotenv');\nconst keys=['CUT_CLUB_BFF_SHARED_KEY','CUT_CLUB_MEMBER_WALLET_ENABLED'];\nfunction config(name){\n try { const fd=fs.openSync(name,fs.constants.O_RDONLY|fs.constants.O_NOFOLLOW|fs.constants.O_NONBLOCK);\n  try{const s=fs.fstatSync(fd);if(!s.isFile()||s.nlink!==1||s.size>1048576||s.mode&0o022||![0,process.getuid()].includes(s.uid)||(name==='.env.local'&&(s.uid!==process.getuid()||(s.mode&0o777)!==0o600)))throw Error();\n   return dotenv.parse(fs.readFileSync(fd));}finally{fs.closeSync(fd);}\n }catch(e){if(e.code==='ENOENT'&&name!=='.env.local')return {};throw e;}\n}\nconst base=Object.assign({},config('.env'),config('.env.local'));\nif([config('.env.production'),config('.env.production.local')].some(c=>keys.some(k=>Object.hasOwn(c,k)&&c[k]!==base[k])))process.exit(2);\nconst key=base.CUT_CLUB_BFF_SHARED_KEY;\nif(base.CUT_CLUB_MEMBER_WALLET_ENABLED!=='true'||!key||Buffer.byteLength(key,'utf8')<32)process.exit(2);\n(async()=>{\n const r=await fetch('http://127.0.0.1:3000/api/internal/member-booking/readiness',{method:'GET',headers:{authorization:'Bearer '+key},redirect:'error',cache:'no-store',signal:AbortSignal.timeout(10000)});\n if(r.status!==200||!String(r.headers.get('content-type')||'').includes('application/json'))throw Error();\n const reader=r.body.getReader(); const bytes=[];let total=0;\n for(;;){const {done,value}=await reader.read();if(done)break;total+=value.byteLength;if(total>8192){await reader.cancel();throw Error();}bytes.push(Buffer.from(value));}\n const raw=Buffer.concat(bytes).toString('utf8');\n const result=JSON.parse(raw);\n const expected=['ok','version','localTarget','localSqlServer','databaseIdentityMatches','principalIdentityMatches','metadataVisible','cutAuthConfigured','cutTenantMapped','cutCanonicalBranches','cutGleemMapped','cutCampMapped','cutCanonicalMappingsUnique','cutNoUnexpectedActiveMappings','cutCanonicalPairVerified','bookingEntitled','memberSessionSchemaReady','cancellationEnabled','rescheduleEnabled','slotClaimsEnforced','cancellationSchemaReady','rescheduleSchemaReady','cancellationActivationReady','rescheduleActivationReady','cancellationActiveReady','rescheduleActiveReady'];\n if(!result||typeof result!=='object'||Object.keys(result).length!==expected.length||!expected.every(k=>Object.hasOwn(result,k))||result.ok!==true||result.version!==1||!expected.filter(k=>k!=='ok'&&k!=='version').every(k=>typeof result[k]==='boolean'))throw Error();\n process.stdout.write(JSON.stringify(result));\n})().catch(()=>process.exit(3));"
def valid_sha(s):return isinstance(s,str) and re.fullmatch('[a-f0-9]{40}',s) is not None
def verify_pin(pin):
 if not isinstance(pin,dict) or set(pin)!={'reviewedContractSource','reviewedContractBlob','releaseSha','deployRunId'}:raise ValueError()
 if not all(valid_sha(pin[k]) for k in ('reviewedContractSource','reviewedContractBlob','releaseSha')) or type(pin['deployRunId']) is not int or pin['deployRunId']<=0:raise ValueError()
 return pin
def validate_response(e,pin):
 if not isinstance(e,dict) or set(e)!=set(BOOLEAN_KEYS+['ok','version']) or e['ok'] is not True or type(e['version']) is not int or e['version']!=1 or any(type(e[k]) is not bool for k in BOOLEAN_KEYS):raise ValueError()
 pair=e['cutTenantMapped'] and e['cutGleemMapped'] and e['cutCampMapped'] and e['cutCanonicalMappingsUnique']
 if e['cutCanonicalPairVerified']!=pair or e['cutCanonicalBranches']!=(pair and e['cutNoUnexpectedActiveMappings']):raise ValueError()
 scope=all(e[k] for k in ('localTarget','localSqlServer','databaseIdentityMatches','principalIdentityMatches','metadataVisible','cutAuthConfigured','cutTenantMapped','cutCanonicalPairVerified','bookingEntitled','memberSessionSchemaReady'))
 if (e['cancellationActivationReady'] and not (scope and e['cancellationSchemaReady'])) or (e['rescheduleActivationReady'] and not (scope and e['cutCanonicalBranches'] and e['rescheduleSchemaReady'] and e['slotClaimsEnforced'])):raise ValueError()
 if e['cancellationActiveReady']!=(e['cancellationActivationReady'] and e['cancellationEnabled']) or e['rescheduleActiveReady']!=(e['rescheduleActivationReady'] and e['rescheduleEnabled']):raise ValueError()
 return dict(status='CASHER_MEMBER_BOOKING_RUNTIME_READ_ONLY',releaseSha=pin['releaseSha'],reviewedContractSource=pin['reviewedContractSource'],**e)
def approve(event,ctx,pin):
 verify_pin(pin)
 issue=event.get('issue',{});comment=event.get('comment',{});sha=ctx.get('sha','')
 if ctx.get('repo')!=REPO or ctx.get('ref')!='refs/heads/main' or ctx.get('actor')!=OWNER or ctx.get('trigger')!=OWNER or ctx.get('event')!='issue_comment' or ctx.get('attempt')!='1' or not valid_sha(sha):raise ValueError()
 if event.get('repository',{}).get('full_name')!=REPO or event.get('sender',{}).get('login')!=OWNER or event.get('action')!='created' or issue.get('number')!=114 or issue.get('state')!='open' or issue.get('pull_request') is not None or issue.get('user',{}).get('login')!=OWNER or comment.get('author_association')!='OWNER' or comment.get('user',{}).get('login')!=OWNER or type(comment.get('id')) is not int or comment['id']<=0 or comment.get('body')!=PREFIX+sha+' | '+pin['releaseSha']:raise ValueError()
def svc(*args):
 r=subprocess.run(['/usr/bin/systemctl',*args],capture_output=True,text=True,timeout=6)
 if r.returncode:raise ValueError()
 return r.stdout.strip()
def as_app(args,timeout=25):
 r=subprocess.run(['/usr/sbin/runuser','-u','casher','--','/usr/bin/env','-i','PATH=/usr/bin:/bin','LANG=C.UTF-8','HOME=/home/casher',*args],cwd=APP,text=True,capture_output=True,timeout=timeout)
 if r.returncode:raise ValueError()
 return r.stdout
def remote():
 pin=verify_pin(PIN)
 if os.geteuid()!=0 or APP.resolve()!=APP or not APP.is_dir():raise ValueError()
 for name in ('.git','.next','.next/BUILD_ID'):
  target=APP/name
  if target.is_symlink() or not target.exists():raise ValueError()
 if as_app(['/usr/bin/git','rev-parse','HEAD']).strip()!=pin['releaseSha']:raise ValueError()
 as_app(['/usr/bin/git','diff','--quiet']);as_app(['/usr/bin/git','diff','--cached','--quiet'])
 svc('is-active','--quiet','casher')
 if svc('show','casher','-p','User','--value')!='casher':raise ValueError()
 pid=svc('show','casher','-p','MainPID','--value')
 if not re.fullmatch('[1-9][0-9]*',pid):raise ValueError()
 proc=Path('/proc')/pid;uid=pwd.getpwnam('casher').pw_uid
 if proc.stat().st_uid!=uid or (proc/'cwd').resolve()!=APP:raise ValueError()
 # Existing service identity and health only; no auth/login or business write.
 for url in ('http://127.0.0.1:3000/login','http://127.0.0.1:3000/api/health/ready'):
  r=subprocess.run(['/usr/bin/curl','--silent','--show-error','--max-time','8','--output','/dev/null','--write-out','%{http_code}',url],capture_output=True,text=True,timeout=10)
  if r.returncode or r.stdout!='200':raise ValueError()
 # The actual in-process fixed read-only projection handles target, tenant, entitlement and schema.
 data=json.loads(as_app(['/usr/bin/node','-e',NODE]))
 if svc('show','casher','-p','MainPID','--value')!=pid or as_app(['/usr/bin/git','rev-parse','HEAD']).strip()!=pin['releaseSha']:raise ValueError()
 print(json.dumps(validate_response(data,pin),sort_keys=True),flush=True)
def live():
 ctx={k:os.environ[v] for k,v in dict(repo='GITHUB_REPOSITORY',ref='GITHUB_REF',actor='GITHUB_ACTOR',trigger='GITHUB_TRIGGERING_ACTOR',event='GITHUB_EVENT_NAME',attempt='GITHUB_RUN_ATTEMPT',sha='GITHUB_SHA').items()}
 pin=verify_pin(json.loads(Path('docs/casher-member-booking-runtime-pin.json').read_text()))
 approve(json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text()),ctx,pin)
 host=os.environ.pop('VPS_HOST');private=os.environ.pop('VPS_SSH_KEY');pinned=os.environ.pop('VPS_KNOWN_HOSTS')
 if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.-]*',host) or not private or not pinned:raise ValueError()
 # Same previously reviewed pinned root dispatcher; no new privilege or command inputs.
 os.umask(0o077)
 with tempfile.TemporaryDirectory() as d:
  key=Path(d)/'key';pins=Path(d)/'pins'
  key.write_text(private+'\n');pins.write_text(pinned+'\n');key.chmod(0o600);pins.chmod(0o600)
  source=Path(__file__).read_text().replace('PIN=None','PIN='+repr(pin),1)
  compile(source,'fixed_member_booking_runtime','exec')
  cmd='admin python3 -B -c '+shlex.quote(source)+' --remote'
  r=subprocess.run(['ssh','-T','-F','/dev/null','-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(pins),'-o','ConnectTimeout=12','-i',str(key),'drvo-automation@'+host,cmd],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,timeout=75)
  if r.returncode or len(r.stdout)>8192:raise ValueError()
  data=json.loads(r.stdout)
  checked=validate_response({k:data[k] for k in BOOLEAN_KEYS+['ok','version']},pin)
  if data!=checked:raise ValueError()
  print(json.dumps(checked,sort_keys=True),flush=True)
if __name__=='__main__':
 try:
  if sys.argv[1:]==['--remote']:remote()
  elif sys.argv[1:]==['--live']:live()
  else:raise ValueError()
 except Exception:
  print('CASHER_MEMBER_BOOKING_RUNTIME_READINESS_REFUSED',file=sys.stderr)
  raise SystemExit(1)
