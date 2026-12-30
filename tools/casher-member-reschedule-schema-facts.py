#!/usr/bin/env python3
"""Owner-only exact deployed CUT member reschedule metadata and old cancellation verification."""
import json,os,re,shlex,subprocess,sys,tempfile,types,urllib.request
from pathlib import Path
OWNER='tarek-saad-dev'
REPO=OWNER+'/drvo-infrastructure'
PREFIX='drvo casher member reschedule schema facts | APPROVE READ ONLY MEMBER RESCHEDULE SCHEMA FACTS | '
PIN=None
STAGE_SOURCE=None
READY_SOURCE=None
EXPECTED_PIN={"reviewedContractSource":"1c75d15867442c83ae0b5a8f6c9cdbbc3dbfce2e","reviewedContractBlob":"81b96dbda82d82c47136474b4955221d04e63aad","cancellationReleaseSha":"e590b8933de2b78758e5f0f08daafbb6d57a61a0","releaseSha":"88e59e3cffe0da13e99e07d1a4a94cbcb1dc692e","deployRunId":52710352154,"metadataBlobs":{"src/app/api/internal/member-booking/reschedule-schema-facts/route.ts":"f364989dbdc4bf5efb75cfd929b557bc290df440","src/app/api/internal/member-booking/reschedule-readiness/route.ts":"4fe87c9d860417aedc733520107d173a37b9408d","src/lib/booking/memberBookingReadiness.ts":"f6bbac70c37715dabf422b1b8d2028a925fcc709","src/lib/booking/memberRescheduleInstalledSchema.ts":"501d89ef560e4a6d1062ffd1d1dd29273300ada1","src/lib/availability/installedLegacyDayOffSchema.ts":"17144e4aeb27218faf8035a517a22f6908220858","src/lib/proxyPublicRoutes.ts":"63a05cc10a8ad86f738851308ea269f9573986f1"}}
STAGES=('PRECONDITION','RELEASE','LOCK','RUNTIME','SNAPSHOT','OLD_PROJECTION','NEW_PROJECTION','FACTS_PROJECTION','RECHECK','PAIR','TRANSPORT')
class Refusal(ValueError):
 def __init__(self,code):self.code=code if code in STAGES else 'PRECONDITION';super().__init__(self.code)
def failure(code):return 'CASHER_CUT_MEMBER_RESCHEDULE_SCHEMA_FACTS_REFUSED_'+(code if code in STAGES else 'PRECONDITION')
def remote_failure(stdout):
 if not isinstance(stdout,str) or len(stdout)>256:return 'TRANSPORT'
 for code in STAGES:
  if stdout==failure(code)+'\n':return code
 return 'TRANSPORT'
def module(name,source):
 m=types.ModuleType(name);exec(compile(source,name,'exec'),m.__dict__);return m
def pin_ok(pin):
 if pin!=EXPECTED_PIN:raise ValueError()
 return pin
def stage_pin(pin):
 return {k:pin[k] for k in ('reviewedContractSource','reviewedContractBlob','cancellationReleaseSha','releaseSha','deployRunId')}
def authorize(event,ctx,pin):
 pin_ok(pin);i=event.get('issue',{});c=event.get('comment',{});s=ctx.get('sha','')
 if ctx.get('repo')!=REPO or ctx.get('ref')!='refs/heads/main' or ctx.get('actor')!=OWNER or ctx.get('trigger')!=OWNER or ctx.get('event')!='issue_comment' or ctx.get('attempt')!='1' or not re.fullmatch('[0-9a-f]{40}',s):raise ValueError()
 if event.get('repository',{}).get('full_name')!=REPO or event.get('sender',{}).get('login')!=OWNER or event.get('action')!='created' or i.get('number')!=114 or i.get('state')!='open' or i.get('pull_request') is not None or i.get('user',{}).get('login')!=OWNER or c.get('author_association')!='OWNER' or c.get('user',{}).get('login')!=OWNER or type(c.get('id')) is not int or c['id']<=0 or c.get('body')!=PREFIX+s+' | '+pin['releaseSha']:raise ValueError()
PATHS=('src/app/api/internal/member-booking/reschedule-schema-facts/route.ts','src/app/api/internal/member-booking/reschedule-readiness/route.ts','src/lib/booking/memberBookingReadiness.ts','src/lib/booking/memberRescheduleInstalledSchema.ts','src/lib/availability/installedLegacyDayOffSchema.ts','src/lib/proxyPublicRoutes.ts')
def verify_release(stage,pin):
 pin_ok(pin)
 for path in PATHS:
  if not re.fullmatch('[0-9a-f]{40}',pin['releaseSha']) or path not in pin['metadataBlobs']:raise ValueError()
  url='https://api.github.com/repos/tarek-saad-dev/casher/contents/'+path+'?ref='+pin['releaseSha']
  req=urllib.request.Request(url,headers={'Accept':'application/vnd.github+json','User-Agent':'DRVO fixed reschedule metadata'})
  with urllib.request.urlopen(req,timeout=10) as r:
   if r.status!=200:raise ValueError()
   b=r.read(2*1024*1024+1)
   if len(b)>2*1024*1024 or json.loads(b).get('sha')!=pin['metadataBlobs'][path]:raise ValueError()
 stage.verify_release(stage_pin(pin),'activate')
def validate_pair(ready,pin,old,new):
 rp={k:pin[k] for k in ('reviewedContractSource','reviewedContractBlob','releaseSha','deployRunId')}
 ready.validate_response(old,rp);ready.validate_response(new,rp)
 if old['rescheduleSchemaReady'] or any(old[k]!=new[k] for k in old if k!='rescheduleSchemaReady'):raise ValueError()
 if not old['cancellationActiveReady'] or not old['cancellationEnabled'] or any(new[k] for k in ('rescheduleActivationReady','rescheduleActiveReady','rescheduleEnabled','slotClaimsEnforced')):raise ValueError()
 scope=all(new[k] for k in ('localTarget','localSqlServer','databaseIdentityMatches','principalIdentityMatches','metadataVisible','cutAuthConfigured','cutTenantMapped','cutCanonicalPairVerified','memberSessionSchemaReady','bookingEntitled'))
 if not scope:raise ValueError()
 return dict(status='CASHER_CUT_MEMBER_RESCHEDULE_SCHEMA_FACTS_READ_ONLY',releaseSha=pin['releaseSha'],cancellationActiveReady=True,cancellationEnabled=True,cutCanonicalPairVerified=True,rescheduleSchemaReady=new['rescheduleSchemaReady'],rescheduleActivationReady=False,rescheduleActiveReady=False,rescheduleEnabled=False,slotClaimsEnforced=False)
FACT_KEYS=["bookingHeaderColumnsReady","bookingLineColumnsReady","locationColumnsReady","clientColumnsReady","branchColumnsReady","employeeColumnsReady","branchAssignmentColumnsReady","serviceColumnsReady","categoryColumnsReady","weeklyScheduleColumnsReady","temporaryTransferColumnsReady","scheduleOverrideColumnsReady","attendanceColumnsReady","dailyAdjustmentColumnsReady","dailyWindowColumnsReady","queueSettingsColumnsReady","queueTicketsColumnsReady","holdColumnsReady","addonTransferColumnsReady","handoffColumnsReady","clientInventoryColumnsReady","offerRedemptionColumnsReady","invoiceHeaderColumnsReady","slotClaimColumnsReady","rescheduleReceiptColumnsReady","outboxColumnsReady","entitlementColumnsReady","queueDurationTypeReady","slotClaimTypesReady","rescheduleReceiptTypesReady","outboxTypesReady","slotClaimUniqueIndexReady","rescheduleReceiptUniqueIndexReady","legacyDayOffVariantReady"]
FACT_CONTEXT=['metadataProbeComplete','cancellationActiveReady','cutCanonicalPairVerified','rescheduleSchemaReady','rescheduleActivationReady','rescheduleEnabled','slotClaimsEnforced']
def validate_facts(ready,pin,old,new,facts):
 base=validate_pair(ready,pin,old,new)
 if not isinstance(facts,dict) or set(facts)!=set(['ok','version']+FACT_CONTEXT+FACT_KEYS) or facts['ok'] is not True or type(facts['version']) is not int or facts['version']!=1 or any(type(facts[k]) is not bool for k in FACT_CONTEXT+FACT_KEYS):raise ValueError()
 for k in FACT_CONTEXT:
  if k!='metadataProbeComplete' and facts[k]!=base[k]:raise ValueError()
 if facts['metadataProbeComplete']:
  if all(facts[k] for k in FACT_KEYS)!=facts['rescheduleSchemaReady']:raise ValueError()
 elif any(facts[k] for k in FACT_KEYS):raise ValueError()
 return dict(**base,metadataProbeComplete=facts['metadataProbeComplete'],**{k:facts[k] for k in FACT_KEYS})
def facts_node(ready):
 route='/api/internal/member-booking/readiness'
 if ready.NODE.count(route)!=1:raise ValueError()
 node=ready.NODE.replace(route,'/api/internal/member-booking/reschedule-schema-facts')
 expected='const expected='+json.dumps(['ok','version']+FACT_CONTEXT+FACT_KEYS,separators=(',',':'))+';'
 if node.count('const expected=')!=1:raise ValueError()
 begin=node.index('const expected=');end=node.index(';',begin)
 node=node[:begin]+expected+node[end+1:]
 return node
def probe(stage,ready,pin):
 p=stage_pin(pin);phase='LOCK'
 try:
  with stage.shared_deployment_lock() as locked:
   locked();phase='RUNTIME';uid,pid=stage.runtime(p,'activate')
   phase='SNAPSHOT';snap=stage.snapshots(uid)
   phase='OLD_PROJECTION';old=json.loads(stage.as_app(['/usr/bin/node','-e',ready.NODE]))
   phase='NEW_PROJECTION';route='/api/internal/member-booking/readiness'
   if ready.NODE.count(route)!=1:raise ValueError()
   node=ready.NODE.replace(route,'/api/internal/member-booking/reschedule-readiness')
   new=json.loads(stage.as_app(['/usr/bin/node','-e',node]))
   phase='FACTS_PROJECTION';facts=json.loads(stage.as_app(['/usr/bin/node','-e',facts_node(ready)]))
   phase='RECHECK'
   if stage.runtime(p,'activate')!=(uid,pid) or stage.snapshots(uid)!=snap:raise ValueError()
   locked();phase='PAIR';return validate_facts(ready,pin,old,new,facts)
 except Exception:raise Refusal(phase) from None
def remote():
 try:result=probe(module('fixed_stage',STAGE_SOURCE),module('fixed_ready',READY_SOURCE),pin_ok(PIN))
 except Refusal as e:print(failure(e.code),flush=True);raise SystemExit(1)
 except Exception:print(failure('PRECONDITION'),flush=True);raise SystemExit(1)
 print(json.dumps(result,sort_keys=True),flush=True)
def live():
 ctx={k:os.environ[v] for k,v in dict(repo='GITHUB_REPOSITORY',ref='GITHUB_REF',actor='GITHUB_ACTOR',trigger='GITHUB_TRIGGERING_ACTOR',event='GITHUB_EVENT_NAME',attempt='GITHUB_RUN_ATTEMPT',sha='GITHUB_SHA').items()}
 pin=pin_ok(json.loads(Path('docs/casher-member-reschedule-schema-facts-pin.json').read_text()))
 stage_source=Path('tools/casher-member-cancellation-config-stage.py').read_text();ready_source=Path('tools/casher-member-booking-runtime-readiness.py').read_text()
 stage=module('fixed_stage_release',stage_source)
 authorize(json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text()),ctx,pin)
 host=os.environ.pop('VPS_HOST');private=os.environ.pop('VPS_SSH_KEY');pinned=os.environ.pop('VPS_KNOWN_HOSTS')
 if not re.fullmatch('[A-Za-z0-9][A-Za-z0-9.-]*',host) or not private or not pinned:raise ValueError()
 os.umask(0o077)
 with tempfile.TemporaryDirectory() as d:
  key=Path(d)/'key';pins=Path(d)/'pins';key.write_text(private+'\n');pins.write_text(pinned+'\n');key.chmod(0o600);pins.chmod(0o600)
  source=Path(__file__).read_text().replace('PIN=None','PIN='+repr(pin),1).replace('STAGE_SOURCE=None','STAGE_SOURCE='+repr(stage_source),1).replace('READY_SOURCE=None','READY_SOURCE='+repr(ready_source),1)
  compile(source,'fixed_reschedule_metadata','exec')
  verify_release(stage,pin)
  try:r=subprocess.run(['ssh','-T','-F','/dev/null','-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(pins),'-o','ConnectTimeout=12','-i',str(key),'drvo-automation@'+host,'admin python3 -B -c '+shlex.quote(source)+' --remote'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,timeout=120)
  except (subprocess.TimeoutExpired,OSError):raise Refusal('TRANSPORT') from None
  if r.returncode:raise Refusal(remote_failure(r.stdout))
  if len(r.stdout)>4096:raise Refusal('TRANSPORT')
  result=json.loads(r.stdout)
  expected=dict(status='CASHER_CUT_MEMBER_RESCHEDULE_SCHEMA_FACTS_READ_ONLY',releaseSha=pin['releaseSha'],cancellationActiveReady=True,cancellationEnabled=True,cutCanonicalPairVerified=True,rescheduleSchemaReady=result.get('rescheduleSchemaReady'),rescheduleActivationReady=False,rescheduleActiveReady=False,rescheduleEnabled=False,slotClaimsEnforced=False)
  expected.update(metadataProbeComplete=result.get('metadataProbeComplete'),**{k:result.get(k) for k in FACT_KEYS})
  if result!=expected or any(type(result[k]) is not bool for k in ['rescheduleSchemaReady','metadataProbeComplete']+FACT_KEYS) or (result['metadataProbeComplete'] and all(result[k] for k in FACT_KEYS)!=result['rescheduleSchemaReady']) or (not result['metadataProbeComplete'] and any(result[k] for k in FACT_KEYS)):raise ValueError()
  verify_release(stage,pin);print(json.dumps(expected,sort_keys=True),flush=True)
if __name__=='__main__':
 try:
  if sys.argv[1:]==['--remote']:remote()
  elif sys.argv[1:]==['--live']:live()
  else:raise ValueError()
 except Refusal as e:
  print(failure(e.code),file=sys.stderr,flush=True);raise SystemExit(1)
 except Exception:
  print(failure('PRECONDITION'),file=sys.stderr,flush=True);raise SystemExit(1)
