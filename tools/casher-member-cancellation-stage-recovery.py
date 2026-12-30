#!/usr/bin/env python3
"""Resume only the protected existing prewrite CUT cancellation intent; no deploy or backup."""
import base64,json,os,re,shlex,subprocess,sys,tempfile,types
from pathlib import Path
OWNER='tarek-saad-dev'
REPO=OWNER+'/drvo-infrastructure'
PREFIX='drvo casher member cancellation recovery | RESUME EXACT CUT MEMBER CANCELLATION PREWRITE INTENT | '
PIN=None
STAGE_SOURCE=None
READY_SOURCE=None
DIAG_SOURCE=None
EXPECTED_PIN={'reviewedContractSource':'1c75d15867442c83ae0b5a8f6c9cdbbc3dbfce2e','reviewedContractBlob':'81b96dbda82d82c47136474b4955221d04e63aad','releaseSha':'b80d73473a7989389ae0b272aaba4ecaa6d96bc8','deployRunId':52690736943,'cancellationReleaseSha':'e590b8933de2b78758e5f0f08daafbb6d57a61a0'}
def sha(s):return isinstance(s,str) and re.fullmatch('[a-f0-9]{40}',s) is not None
def exact_pin(pin):
 if pin!=EXPECTED_PIN:raise ValueError()
 return pin
def authorize(event,ctx,pin):
 exact_pin(pin);issue=event.get('issue',{});comment=event.get('comment',{});infra=ctx.get('sha','')
 if ctx.get('repo')!=REPO or ctx.get('ref')!='refs/heads/main' or ctx.get('actor')!=OWNER or ctx.get('trigger')!=OWNER or ctx.get('event')!='issue_comment' or ctx.get('attempt')!='1' or not sha(infra):raise ValueError()
 if event.get('repository',{}).get('full_name')!=REPO or event.get('sender',{}).get('login')!=OWNER or event.get('action')!='created' or issue.get('number')!=114 or issue.get('state')!='open' or issue.get('pull_request') is not None or issue.get('user',{}).get('login')!=OWNER or comment.get('author_association')!='OWNER' or comment.get('user',{}).get('login')!=OWNER or type(comment.get('id')) is not int or comment['id']<=0 or comment.get('body')!=PREFIX+infra+' | '+pin['releaseSha']:raise ValueError()

ATOMIC_MARKER='CASHER_MEMBER_CANCELLATION_RECOVERY_ATOMIC_WRITE_ENTERING_NO_RETRY'
UNKNOWN='CASHER_MEMBER_CANCELLATION_RECOVERY_UNKNOWN_NO_RETRY'
STAGES=('PRECONDITION','LOCK','RUNTIME','SNAPSHOT','INTENT','READINESS','SEMANTIC','RECHECK')
class Refusal(ValueError):
 def __init__(self,code):
  self.code=code if code in STAGES else 'PRECONDITION'
  super().__init__(self.code)
class Unknown(ValueError):pass
def failure(code):return 'CASHER_MEMBER_CANCELLATION_RECOVERY_REFUSED_'+(code if code in STAGES else 'PRECONDITION')
def result(pin):
 return dict(status='CASHER_MEMBER_CANCELLATION_RECOVERED_REDEPLOY_REQUIRED',releaseSha=pin['releaseSha'],existingIntentPreserved=True,unrelatedConfigPreserved=True,rescheduleFlagUntouched=True,needsSanctionedDeploy=True)
def module(name,source):
 m=types.ModuleType(name);exec(compile(source,name,'exec'),m.__dict__);return m
def resume(stage,ready,diag,pin):
 phase='PRECONDITION';entered=False
 try:
  exact_pin(pin);stage.require_exclusive_deployment_window(pin,'activate')
  stage.READY=ready
  phase='LOCK'
  with stage.shared_deployment_lock() as locked:
   locked();phase='RUNTIME'
   uid,pid=stage.runtime(pin,'activate')
   phase='SNAPSHOT';snap=stage.snapshots(uid);before=snap['.env.local'];raw=before[0]
   phase='INTENT'
   flags=diag.strict_flag(raw)
   # This recovery is specifically for the observed absent target flag, not another intent.
   if flags!=dict(flagPresent=False,flagTrue=False,flagExplicitFalse=False):raise ValueError()
   state,receipt=diag.receipt_state(stage,pin,raw)
   if state!=dict(receiptExists=True,receiptProtected=True,receiptIntentValid=True,receiptBeforeDigestMatches=True,receiptStagedDigestMatches=False) or receipt is None:raise ValueError()
   new=stage.edit_flag(raw,'true')
   staged,staged_receipt=diag.receipt_state(stage,pin,new)
   if staged!=dict(receiptExists=True,receiptProtected=True,receiptIntentValid=True,receiptBeforeDigestMatches=False,receiptStagedDigestMatches=True) or staged_receipt!=receipt:raise ValueError()
   phase='READINESS'
   data=stage.require_ready(json.loads(stage.as_app(['/usr/bin/node','-e',ready.NODE])),pin)
   phase='SEMANTIC'
   request=dict(before=base64.b64encode(raw).decode(),after=base64.b64encode(new).decode(),value='true',pid=pid)
   if stage.as_app(['/usr/bin/node','-e',stage.SEMANTIC],json.dumps(request))!='OK':raise ValueError()
   phase='RECHECK';locked()
   if stage.runtime(pin,'activate')!=(uid,pid) or stage.require_ready(json.loads(stage.as_app(['/usr/bin/node','-e',ready.NODE])),pin)!=data:raise ValueError()
   if stage.snapshots(uid)!=snap or diag.receipt_state(stage,pin,raw)!=(state,receipt) or diag.receipt_state(stage,pin,new)!=(staged,receipt):raise ValueError()
   locked()
   # No receipt creation, replacement or removal. Any error after this marker is unknown.
   entered=True
   print(ATOMIC_MARKER,flush=True)
   stage.atomic_flag(stage.APP/'.env.local',before,new,uid)
   after=stage.snapshots(uid)
   if after['.env.local'][0]!=new or after['.env.local'][2:]!=before[2:] or any(after[k]!=snap[k] for k in snap if k!='.env.local'):raise ValueError()
   if diag.receipt_state(stage,pin,new)!=(staged,receipt) or stage.runtime(pin,'activate')!=(uid,pid):raise ValueError()
   locked()
  return result(pin)
 except Exception:
  if entered:raise Unknown() from None
  raise Refusal(phase) from None
def remote():
 try:
  stage=module('fixed_stage',STAGE_SOURCE);ready=module('fixed_ready',READY_SOURCE);diag=module('fixed_diag',DIAG_SOURCE)
  out=resume(stage,ready,diag,exact_pin(PIN))
 except Unknown:
  print(UNKNOWN,flush=True);raise SystemExit(1)
 except Refusal as e:
  print(failure(e.code),flush=True);raise SystemExit(1)
 except Exception:
  print(failure('PRECONDITION'),flush=True);raise SystemExit(1)
 print(json.dumps(out,sort_keys=True),flush=True)
def finish(r,pin,stage):
 # Any lost or malformed response after launching SSH is unknown. Never retry or echo raw logs.
 try:
  if not isinstance(r.stdout,str) or len(r.stdout)>4096:raise ValueError()
  lines=r.stdout.splitlines()
  if ATOMIC_MARKER in lines:print(ATOMIC_MARKER,flush=True)
  if r.returncode and len(lines)==1:
   for code in STAGES:
    if r.stdout==failure(code)+'\n':raise Refusal(code)
  if r.returncode or len(lines)!=2 or lines[0]!=ATOMIC_MARKER or json.loads(lines[1])!=result(pin):raise ValueError()
  stage.verify_release(pin,'activate')
  print(json.dumps(result(pin),sort_keys=True),flush=True)
 except Refusal:raise
 except Exception:raise Unknown() from None
def live():
 ctx={k:os.environ[v] for k,v in dict(repo='GITHUB_REPOSITORY',ref='GITHUB_REF',actor='GITHUB_ACTOR',trigger='GITHUB_TRIGGERING_ACTOR',event='GITHUB_EVENT_NAME',attempt='GITHUB_RUN_ATTEMPT',sha='GITHUB_SHA').items()}
 pin=exact_pin(json.loads(Path('docs/casher-member-cancellation-config-pin.json').read_text()))
 stage_source=Path('tools/casher-member-cancellation-config-stage.py').read_text();ready_source=Path('tools/casher-member-booking-runtime-readiness.py').read_text();diag_source=Path('tools/casher-member-cancellation-stage-diagnosis.py').read_text()
 stage=module('fixed_stage_release',stage_source)
 if json.loads(Path('docs/casher-member-booking-runtime-pin.json').read_text())!=stage.readiness_pin(pin):raise ValueError()
 authorize(json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text()),ctx,pin)
 stage.require_exclusive_deployment_window(pin,'activate');stage.verify_release(pin,'activate')
 host=os.environ.pop('VPS_HOST');private=os.environ.pop('VPS_SSH_KEY');pinned=os.environ.pop('VPS_KNOWN_HOSTS')
 if not re.fullmatch('[A-Za-z0-9][A-Za-z0-9.-]*',host) or not private or not pinned:raise ValueError()
 os.umask(0o077)
 with tempfile.TemporaryDirectory() as d:
  key=Path(d)/'key';pins=Path(d)/'pins';key.write_text(private+'\n');pins.write_text(pinned+'\n');key.chmod(0o600);pins.chmod(0o600)
  source=Path(__file__).read_text().replace('PIN=None','PIN='+repr(pin),1).replace('STAGE_SOURCE=None','STAGE_SOURCE='+repr(stage_source),1).replace('READY_SOURCE=None','READY_SOURCE='+repr(ready_source),1).replace('DIAG_SOURCE=None','DIAG_SOURCE='+repr(diag_source),1)
  compile(source,'fixed_recovery','exec')
  cmd='admin python3 -B -c '+shlex.quote(source)+' --remote'
  stage.verify_release(pin,'activate')
  try:r=subprocess.run(['ssh','-T','-F','/dev/null','-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(pins),'-o','ConnectTimeout=12','-i',str(key),'drvo-automation@'+host,cmd],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,timeout=120)
  except (subprocess.TimeoutExpired,OSError):raise Unknown() from None
  finish(r,pin,stage)
if __name__=='__main__':
 try:
  if sys.argv[1:]==['--remote']:remote()
  elif sys.argv[1:]==['--live']:live()
  else:raise ValueError()
 except Unknown:
  print(UNKNOWN,file=sys.stderr,flush=True);raise SystemExit(1)
 except Refusal as e:
  print(failure(e.code),file=sys.stderr,flush=True);raise SystemExit(1)
 except Exception:
  print(failure('PRECONDITION'),file=sys.stderr,flush=True);raise SystemExit(1)
