#!/usr/bin/env python3
"""Fixed owner-only read-only diagnosis of one unknown CUT cancellation stage."""
import json,os,re,shlex,subprocess,sys,tempfile,types
from pathlib import Path
OWNER='tarek-saad-dev'
REPO=OWNER+'/drvo-infrastructure'
PREFIX='drvo casher member cancellation diagnosis | APPROVE READ ONLY MEMBER CANCELLATION STAGE STATE | '
PIN=None
STAGE_SOURCE=None
READY_SOURCE=None
EXPECTED_PIN={'reviewedContractSource':'1c75d15867442c83ae0b5a8f6c9cdbbc3dbfce2e','reviewedContractBlob':'81b96dbda82d82c47136474b4955221d04e63aad','releaseSha':'b80d73473a7989389ae0b272aaba4ecaa6d96bc8','deployRunId':52690736943,'cancellationReleaseSha':'e590b8933de2b78758e5f0f08daafbb6d57a61a0'}
KEY='CUT_CLUB_MEMBER_CANCELLATION_ENABLED'
FIELDS=('flagPresent','flagTrue','flagExplicitFalse','receiptExists','receiptProtected','receiptIntentValid','receiptBeforeDigestMatches','receiptStagedDigestMatches','runtimeCancellationEnabled','runtimeCancellationActiveReady','runtimeCancellationActivationReady','runtimeRescheduleEnabled','runtimeRescheduleActiveReady','runtimeCanonicalPairReady','otherProductionFilesShadowFree','processFlagAbsent','processEnvironmentReadable')
FAILURE_PREFIX='CASHER_MEMBER_CANCELLATION_STAGE_DIAGNOSIS_REFUSED_'
FAILURE_STAGES=('PRECONDITION','REMOTE_SETUP','LOCK','RUNTIME_IDENTITY','PROTECTED_SNAPSHOT','FLAG_LITERAL','RECEIPT_PATH','RUNTIME_READINESS','SHADOW_PROBE','RECHECK','LOCK_RECHECK','TRANSPORT')
class DiagnosticRefusal(ValueError):
 def __init__(self,code):
  if code not in FAILURE_STAGES:code='PRECONDITION'
  self.code=code
  super().__init__(code)
def failure_message(code):
 return FAILURE_PREFIX+(code if code in FAILURE_STAGES else 'PRECONDITION')
def read_remote_failure(stdout):
 if not isinstance(stdout,str) or len(stdout)>256:return 'TRANSPORT'
 for code in FAILURE_STAGES:
  if stdout==failure_message(code)+'\n':return code
 return 'TRANSPORT'
def sha(s):return isinstance(s,str) and re.fullmatch('[a-f0-9]{40}',s) is not None
def exact_pin(pin):
 if pin!=EXPECTED_PIN:raise ValueError()
 return pin
def authorize(event,ctx,pin):
 exact_pin(pin);issue=event.get('issue',{});comment=event.get('comment',{});infra=ctx.get('sha','')
 if ctx.get('repo')!=REPO or ctx.get('ref')!='refs/heads/main' or ctx.get('actor')!=OWNER or ctx.get('trigger')!=OWNER or ctx.get('event')!='issue_comment' or ctx.get('attempt')!='1' or not sha(infra):raise ValueError()
 if event.get('repository',{}).get('full_name')!=REPO or event.get('sender',{}).get('login')!=OWNER or event.get('action')!='created' or issue.get('number')!=114 or issue.get('state')!='open' or issue.get('pull_request') is not None or issue.get('user',{}).get('login')!=OWNER or comment.get('author_association')!='OWNER' or comment.get('user',{}).get('login')!=OWNER or type(comment.get('id')) is not int or comment['id']<=0 or comment.get('body')!=PREFIX+infra+' | '+pin['releaseSha']:raise ValueError()
def strict_flag(raw):
 if not isinstance(raw,bytes) or b'\0' in raw:raise ValueError()
 key=KEY.encode();found=[]
 for row in raw.splitlines():
  if re.match(rb'^\s*(?:export\s+)?'+key+rb'(?![A-Za-z0-9_])',row):
   if not re.fullmatch(key+rb'=(?:true|false|)',row):raise ValueError()
   found.append(row[len(key)+1:])
 if len(found)>1:raise ValueError()
 v=found[0] if found else None
 return dict(flagPresent=v is not None,flagTrue=v==b'true',flagExplicitFalse=v==b'false')
def receipt_state(stage,pin,raw):
 r=dict(receiptExists=False,receiptProtected=False,receiptIntentValid=False,receiptBeforeDigestMatches=False,receiptStagedDigestMatches=False)
 try:path=stage.receipt_path(pin,False)
 except FileNotFoundError:return r,None
 # The existing receipt_path validates the fixed root-owned 0700 directory.
 # Any malformed directory or unreadable parent is a refusal, not absence.
 try:path.lstat()
 except FileNotFoundError:return r,None
 r['receiptExists']=True
 try:receipt_snapshot=stage.protected_file(path,0,True)
 except (ValueError,OSError):return r,None
 receipt=receipt_snapshot[0]
 r['receiptProtected']=True
 def unique(pairs):
  out={}
  for k,v in pairs:
   if k in out:raise ValueError()
   out[k]=v
  return out
 try:d=json.loads(receipt,object_pairs_hook=unique)
 except (ValueError,UnicodeError):return r,receipt_snapshot
 keys={'releaseSha','beforeSha256','stagedSha256','key','stagedValue'}
 if not isinstance(d,dict) or set(d)!=keys or d['releaseSha']!=pin['releaseSha'] or d['key']!=KEY or d['stagedValue']!='true' or not all(isinstance(d[k],str) and re.fullmatch('[a-f0-9]{64}',d[k]) for k in ('beforeSha256','stagedSha256')) or d['beforeSha256']==d['stagedSha256']:return r,receipt_snapshot
 r.update(receiptIntentValid=True,receiptBeforeDigestMatches=d['beforeSha256']==stage.digest(raw),receiptStagedDigestMatches=d['stagedSha256']==stage.digest(raw))
 return r,receipt_snapshot
SHADOW_NODE=r"""
const fs=require('fs'),dotenv=require('dotenv'),x=JSON.parse(fs.readFileSync(0,'utf8')),target='CUT_CLUB_MEMBER_CANCELLATION_ENABLED';
if(!Array.isArray(x.production)||x.production.length!==2||!Number.isSafeInteger(x.pid)||x.pid<1)process.exit(2);
const otherProductionFilesShadowFree=x.production.every(v=>v===null||!Object.hasOwn(dotenv.parse(Buffer.from(v,'base64')),target));
let processEnvironmentReadable=false,processFlagAbsent=false;
try{
 const f=fs.openSync('/proc/'+x.pid+'/environ',fs.constants.O_RDONLY|fs.constants.O_NOFOLLOW|fs.constants.O_NONBLOCK);
 try{
  const b=Buffer.alloc(1048577);let n=0,k=0;
  while(n<b.length&&(k=fs.readSync(f,b,n,b.length-n,null))>0)n+=k;
  if(n<=1048576){processEnvironmentReadable=true;processFlagAbsent=!b.subarray(0,n).toString('utf8').split('\0').some(e=>e.startsWith(target+'='));}
 }finally{fs.closeSync(f);}
}catch{}
process.stdout.write(JSON.stringify({otherProductionFilesShadowFree,processEnvironmentReadable,processFlagAbsent}));
"""
def validate_result(d):
 if not isinstance(d,dict) or set(d)!=set(FIELDS) or any(type(d[k]) is not bool for k in FIELDS):raise ValueError()
 if d['flagTrue'] and (not d['flagPresent'] or d['flagExplicitFalse']):raise ValueError()
 if d['flagExplicitFalse'] and not d['flagPresent']:raise ValueError()
 if d['receiptProtected'] and not d['receiptExists'] or d['receiptIntentValid'] and not d['receiptProtected']:raise ValueError()
 if (d['receiptBeforeDigestMatches'] or d['receiptStagedDigestMatches']) and not d['receiptIntentValid'] or d['receiptBeforeDigestMatches'] and d['receiptStagedDigestMatches']:raise ValueError()
 if d['processFlagAbsent'] and not d['processEnvironmentReadable']:raise ValueError()
 if d['runtimeCancellationActiveReady']!=(d['runtimeCancellationEnabled'] and d['runtimeCancellationActivationReady']):raise ValueError()
 if d['runtimeRescheduleActiveReady'] and not d['runtimeRescheduleEnabled']:raise ValueError()
 return d
def module(name,source):
 if not isinstance(source,str) or not source:raise ValueError()
 m=types.ModuleType(name);exec(compile(source,name,'exec'),m.__dict__);return m
def diagnose(stage,ready,pin):
 phase='REMOTE_SETUP'
 try:
  exact_pin(pin)
  # Pure pin assertion only: does not call the activation workflow.
  stage.require_exclusive_deployment_window(pin,'activate')
  phase='LOCK'
  with stage.shared_deployment_lock() as locked:
   locked()
   phase='RUNTIME_IDENTITY'
   uid,pid=stage.runtime(pin,'activate')
   phase='PROTECTED_SNAPSHOT'
   snap=stage.snapshots(uid);raw=snap['.env.local'][0]
   phase='FLAG_LITERAL'
   flags=strict_flag(raw)
   phase='RECEIPT_PATH'
   receipt,receipt_snapshot=receipt_state(stage,pin,raw)
   phase='RUNTIME_READINESS'
   data=ready.validate_response(json.loads(stage.as_app(['/usr/bin/node','-e',ready.NODE])),stage.readiness_pin(pin))
   phase='SHADOW_PROBE'
   import base64
   arg=dict(pid=pid,production=[None if snap[n] is None else base64.b64encode(snap[n][0]).decode('ascii') for n in ('.env.production','.env.production.local')])
   shadow=json.loads(stage.as_app(['/usr/bin/node','-e',SHADOW_NODE],json.dumps(arg)))
   if set(shadow)!={'otherProductionFilesShadowFree','processEnvironmentReadable','processFlagAbsent'} or any(type(v) is not bool for v in shadow.values()):raise ValueError()
   phase='RECHECK'
   # All evidence must refer to unchanged protected snapshots, receipt and current PID/release.
   if stage.snapshots(uid)!=snap or receipt_state(stage,pin,raw)!=(receipt,receipt_snapshot) or stage.runtime(pin,'activate')!=(uid,pid):raise ValueError()
   if ready.validate_response(json.loads(stage.as_app(['/usr/bin/node','-e',ready.NODE])),stage.readiness_pin(pin))!=data:raise ValueError()
   result=validate_result(dict(**flags,**receipt,**shadow,
     runtimeCancellationEnabled=data['cancellationEnabled'],runtimeCancellationActiveReady=data['cancellationActiveReady'],runtimeCancellationActivationReady=data['cancellationActivationReady'],
     runtimeRescheduleEnabled=data['rescheduleEnabled'],runtimeRescheduleActiveReady=data['rescheduleActiveReady'],runtimeCanonicalPairReady=data['cutCanonicalPairVerified']))
   phase='LOCK_RECHECK'
   locked()
  return result
 except Exception:raise DiagnosticRefusal(phase) from None
def remote():
 try:
  stage=module('fixed_cancellation_stage_read_only',STAGE_SOURCE);ready=module('fixed_readiness_read_only',READY_SOURCE)
  result=diagnose(stage,ready,exact_pin(PIN))
 except DiagnosticRefusal as e:
  print(failure_message(e.code),flush=True)
  raise SystemExit(1)
 except Exception:
  print(failure_message('REMOTE_SETUP'),flush=True)
  raise SystemExit(1)
 print(json.dumps(result,sort_keys=True),flush=True)
def live():
 ctx={k:os.environ[v] for k,v in dict(repo='GITHUB_REPOSITORY',ref='GITHUB_REF',actor='GITHUB_ACTOR',trigger='GITHUB_TRIGGERING_ACTOR',event='GITHUB_EVENT_NAME',attempt='GITHUB_RUN_ATTEMPT',sha='GITHUB_SHA').items()}
 pin=exact_pin(json.loads(Path('docs/casher-member-cancellation-config-pin.json').read_text()))
 stage_source=Path('tools/casher-member-cancellation-config-stage.py').read_text();ready_source=Path('tools/casher-member-booking-runtime-readiness.py').read_text()
 stage=module('fixed_cancellation_stage_release',stage_source)
 if json.loads(Path('docs/casher-member-booking-runtime-pin.json').read_text())!=stage.readiness_pin(pin):raise ValueError()
 authorize(json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text()),ctx,pin)
 stage.require_exclusive_deployment_window(pin,'activate');stage.verify_release(pin,'activate')
 host=os.environ.pop('VPS_HOST');private=os.environ.pop('VPS_SSH_KEY');pinned=os.environ.pop('VPS_KNOWN_HOSTS')
 if not re.fullmatch('[A-Za-z0-9][A-Za-z0-9.-]*',host) or not private or not pinned:raise ValueError()
 os.umask(0o077)
 with tempfile.TemporaryDirectory() as d:
  key=Path(d)/'key';pins=Path(d)/'pins';key.write_text(private+'\n');pins.write_text(pinned+'\n');key.chmod(0o600);pins.chmod(0o600)
  source=Path(__file__).read_text().replace('PIN=None','PIN='+repr(pin),1).replace('STAGE_SOURCE=None','STAGE_SOURCE='+repr(stage_source),1).replace('READY_SOURCE=None','READY_SOURCE='+repr(ready_source),1)
  compile(source,'fixed_member_cancellation_diagnosis','exec')
  cmd='admin python3 -B -c '+shlex.quote(source)+' --remote'
  stage.verify_release(pin,'activate')
  try:r=subprocess.run(['ssh','-T','-F','/dev/null','-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(pins),'-o','ConnectTimeout=12','-i',str(key),'drvo-automation@'+host,cmd],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,timeout=120)
  except (subprocess.TimeoutExpired,OSError):raise DiagnosticRefusal('TRANSPORT') from None
  if r.returncode:raise DiagnosticRefusal(read_remote_failure(r.stdout))
  if not isinstance(r.stdout,str) or len(r.stdout)>4096:raise DiagnosticRefusal('TRANSPORT')
  try:payload=validate_result(json.loads(r.stdout));stage.verify_release(pin,'activate')
  except Exception:raise DiagnosticRefusal('RECHECK') from None
  print(json.dumps(payload,sort_keys=True),flush=True)
if __name__=='__main__':
 try:
  if sys.argv[1:]==['--remote']:remote()
  elif sys.argv[1:]==['--live']:live()
  else:raise ValueError()
 except DiagnosticRefusal as e:
  print(failure_message(e.code),file=sys.stderr,flush=True)
  raise SystemExit(1)
 except Exception:
  print(failure_message('PRECONDITION'),file=sys.stderr,flush=True)
  raise SystemExit(1)
