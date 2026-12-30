import importlib.util,json,pathlib,subprocess,unittest,tempfile,os,stat
from unittest.mock import patch
ROOT=pathlib.Path(__file__).resolve().parent.parent
def module(name,path):
 spec=importlib.util.spec_from_file_location(name,ROOT/'tools'/path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
m=module('stage','casher-member-cancellation-config-stage.py')
ready=module('ready','casher-member-booking-runtime-readiness.py')
SHA='a'*40
PIN=dict(reviewedContractSource='b'*40,reviewedContractBlob='c'*40,releaseSha='d'*40,deployRunId=11,cancellationReleaseSha='e'*40)
def event(op='activate'):
 return {'repository':{'full_name':m.REPO},'sender':{'login':m.OWNER},'action':'created','issue':{'number':114,'state':'open','user':{'login':m.OWNER}},'comment':{'author_association':'OWNER','user':{'login':m.OWNER},'id':1,'body':'drvo casher member cancellation config | '+m.PHRASES[op]+' | '+SHA+' | '+PIN['releaseSha']}}
def ctx():return dict(repo=m.REPO,ref='refs/heads/main',actor=m.OWNER,trigger=m.OWNER,event='issue_comment',attempt='1',sha=SHA)
class FixedCancellationStage(unittest.TestCase):
 def test_edit_is_exact_single_flag_and_preserves_other_bytes(self):
  raw=b'// comment\r\nCUT_CLUB_MEMBER_RESCHEDULE_ENABLED=false\r\nUNRELATED=preserve\r\n'
  new=m.edit_flag(raw,'true')
  self.assertEqual(new,raw+b'CUT_CLUB_MEMBER_CANCELLATION_ENABLED=true\r\n')
  self.assertEqual(m.edit_flag(new,'false'),raw+b'CUT_CLUB_MEMBER_CANCELLATION_ENABLED=false\r\n')
  raw=b'KEY=example\nCUT_CLUB_MEMBER_CANCELLATION_ENABLED=false\nSESSION_SECRET=fixture'
  self.assertEqual(m.edit_flag(raw,'true'),raw.replace(b'ENABLED=false',b'ENABLED=true'))
 def test_reject_duplicate_malformed_already_on_and_unproven_pause(self):
  k=m.KEY.encode()
  for raw in [k+b'=false\n'+k+b'=false\n',b'export '+k+b'=false\n',k+b': false\n',k+b'=true\n',k+b'=maybe\n',k+b'\0']:
   with self.assertRaises(ValueError):m.edit_flag(raw,'true')
  with self.assertRaises(ValueError):m.edit_flag(k+b'=false\n','false')
 def test_blank_pin_refuses_and_owner_exact_scope(self):
  with self.assertRaises(ValueError):m.pin_ok({})
  self.assertEqual(m.authorize(event(),ctx(),PIN),'activate')
  self.assertEqual(m.authorize(event('pause'),ctx(),PIN),'pause')
  for key,val in [('actor','other'),('trigger','other'),('ref','refs/heads/feature'),('attempt','2')]:
   c=ctx();c[key]=val
   with self.assertRaises(ValueError):m.authorize(event(),c,PIN)
  e=event();e['comment']['body']+=' | arbitrary'
  with self.assertRaises(ValueError):m.authorize(e,ctx(),PIN)
 def test_activation_requires_canonical_cut_local_schema_and_other_flag_off(self):
  req={k:True for k in ready.BOOLEAN_KEYS}
  req.update(ok=True,version=1,cancellationEnabled=False,rescheduleEnabled=False,cancellationActiveReady=False,rescheduleActiveReady=False)
  with patch.object(m,'READY',ready):
   self.assertTrue(m.require_ready(req,PIN)['cancellationActivationReady'])
   extra=dict(req,cutCanonicalBranches=False,cutNoUnexpectedActiveMappings=False,rescheduleActivationReady=False)
   self.assertTrue(m.require_ready(extra,PIN)['cancellationActivationReady'])
   for k in ('cutCanonicalPairVerified','cutGleemMapped','cutCampMapped','cutCanonicalMappingsUnique','cutTenantMapped','bookingEntitled','memberSessionSchemaReady','localTarget','principalIdentityMatches','metadataVisible','cancellationSchemaReady','cancellationActivationReady'):
    bad=dict(req);bad[k]=False
    with self.assertRaises(ValueError):m.require_ready(bad,PIN)
   for k in ('cancellationEnabled','rescheduleEnabled'):
    bad=dict(req);bad[k]=True;bad[k.replace('Enabled','ActiveReady')]=True
    with self.assertRaises(ValueError):m.require_ready(bad,PIN)
 def test_exact_deploy_and_no_active_workflow(self):
  def api(path):
   if path.endswith('/commits/main'):return {'sha':PIN['releaseSha']}
   if '/compare/' in path:return {'status':'ahead'}
   if '/contents/' in path:return {'sha':PIN['reviewedContractBlob']}
   if path.endswith('/jobs'):return {'jobs':[{'name':'Deploy Production','status':'completed','conclusion':'success','steps':[{'name':'Deploy to VPS','conclusion':'success'},{'name':'Verify Production','conclusion':'success'}]}]}
   if '/workflows/' in path:return {'workflow_runs':[{'id':11,'status':'completed'}]}
   return {'head_sha':PIN['releaseSha'],'head_branch':'main','name':'Deploy Casher to VPS','status':'completed','conclusion':'success'}
  m.verify_release(PIN,'activate',api)
  for mode in ('activate','pause'):
   for status in ('queued','in_progress','waiting','requested','pending'):
    def bad(path):return {'workflow_runs':[{'id':12,'status':status}]} if '/workflows/' in path else api(path)
    with self.assertRaises(ValueError):m.verify_release(PIN,mode,bad)
 def test_exact_verified_lock_release_activate_only(self):
  accepted={'reviewedContractSource':'1c75d15867442c83ae0b5a8f6c9cdbbc3dbfce2e','reviewedContractBlob':'81b96dbda82d82c47136474b4955221d04e63aad','releaseSha':'b80d73473a7989389ae0b272aaba4ecaa6d96bc8','deployRunId':52690736943,'cancellationReleaseSha':'e590b8933de2b78758e5f0f08daafbb6d57a61a0'}
  m.require_exclusive_deployment_window(accepted,'activate')
  self.assertEqual(json.loads((ROOT/'docs/casher-member-cancellation-config-pin.json').read_text()),accepted)
  self.assertEqual(json.loads((ROOT/'docs/casher-member-booking-runtime-pin.json').read_text()),m.readiness_pin(accepted))
  for previous in [dict(accepted,releaseSha='21f958940fbc06293303a95f043bd8adf96f307a',deployRunId=52241351902),dict(accepted,releaseSha='d5a261864214cdc4c8a61bbd56b80a8eb2678999',deployRunId=52686518581)]:
   with self.assertRaises(ValueError):m.require_exclusive_deployment_window(previous,'activate')
  for key,value in (('releaseSha','d'*40),('deployRunId',1),('reviewedContractSource','b'*40),('cancellationReleaseSha','e'*40)):
   with self.assertRaises(ValueError):m.require_exclusive_deployment_window(dict(accepted,**{key:value}),'activate')
  with self.assertRaises(ValueError):m.require_exclusive_deployment_window(accepted,'pause')
  from inspect import getsource
  live=getsource(m.live)
  self.assertLess(live.index('require_exclusive_deployment_window(pin,op)'),live.index("os.environ.pop('VPS_HOST')"))
  self.assertIn('require_exclusive_deployment_window(pin,op)',getsource(m.remote_locked))
 def test_exact_existing_lock_stat_and_real_contention(self):
  from types import SimpleNamespace
  valid=SimpleNamespace(st_mode=stat.S_IFREG|0o640,st_uid=0,st_gid=77,st_nlink=1)
  m.verify_lock_stat(valid,0,77,0o640,'file')
  for key,value in (('st_uid',1001),('st_gid',0),('st_mode',stat.S_IFREG|0o660),('st_mode',stat.S_IFLNK|0o640),('st_nlink',2)):
   bad=vars(valid).copy();bad[key]=value
   with self.assertRaises(ValueError):m.verify_lock_stat(SimpleNamespace(**bad),0,77,0o640,'file')
  with tempfile.TemporaryDirectory() as directory:
   p=pathlib.Path(directory)/'fixture.lock';p.write_bytes(b'')
   a=os.open(p,os.O_RDONLY);b=os.open(p,os.O_RDONLY)
   try:
    m.acquire_flock(a)
    with self.assertRaises(BlockingIOError):m.acquire_flock(b)
    os.close(a);a=None
    m.acquire_flock(b)
   finally:
    if a is not None:os.close(a)
    os.close(b)
  from inspect import getsource
  self.assertIn("with shared_deployment_lock()",getsource(m.remote))
  self.assertGreaterEqual(getsource(m.remote_locked).count("assert_locked()"),3)
  self.assertNotIn("os.O_CREAT",getsource(m.shared_deployment_lock))
 def test_post_transport_release_and_unknown_no_retry(self):
  from types import SimpleNamespace
  from io import StringIO
  from contextlib import redirect_stdout
  outcome=dict(status='CASHER_MEMBER_CANCELLATION_CONFIG_STAGED_REDEPLOY_REQUIRED',operation='activate',releaseSha=PIN['releaseSha'],unrelatedConfigPreserved=True,rescheduleFlagUntouched=True,needsSanctionedDeploy=True)
  response=SimpleNamespace(stdout=m.ATOMIC_MARKER+'\n'+json.dumps(outcome)+'\n',returncode=0)
  with patch.object(m,'verify_release') as verify,redirect_stdout(StringIO()) as output:
   m.finish_stage_transport(response,PIN,'activate')
   verify.assert_called_once_with(PIN,'activate')
   self.assertIn(outcome['status'],output.getvalue())
  with patch.object(m,'verify_release',side_effect=ValueError()),redirect_stdout(StringIO()) as output:
   with self.assertRaises(m.StageUnknown):m.finish_stage_transport(response,PIN,'activate')
   self.assertEqual(output.getvalue(),m.ATOMIC_MARKER+'\n')
  for bad in (SimpleNamespace(stdout='private',returncode=1),SimpleNamespace(stdout='x'*9000,returncode=0),SimpleNamespace(stdout=m.ATOMIC_MARKER+'\nprivate',returncode=0)):
   with redirect_stdout(StringIO()) as output:
    with self.assertRaises(m.StageUnknown):m.finish_stage_transport(bad,PIN,'activate')
    self.assertNotIn('private',output.getvalue())
  from inspect import getsource
  self.assertIn('except (subprocess.TimeoutExpired,OSError):raise StageUnknown()',getsource(m.live))
 def test_exact_protected_atomic_fixture_and_changed_source_refusal(self):
  with tempfile.TemporaryDirectory() as directory:
   p=pathlib.Path(directory)/'.env.local';uid=os.getuid()
   p.write_bytes(b'UNRELATED=fixture\nCUT_CLUB_MEMBER_CANCELLATION_ENABLED=false\n');p.chmod(0o600)
   before=m.protected_file(p,uid,True);new=m.edit_flag(before[0],'true')
   m.atomic_flag(p,before,new,uid)
   self.assertEqual(p.read_bytes(),new);self.assertEqual(p.stat().st_mode&0o777,0o600)
   self.assertEqual(p.stat().st_uid,uid)
   with self.assertRaises(ValueError):m.atomic_flag(p,before,new,uid)
   link=pathlib.Path(directory)/'link';link.symlink_to(p)
   with self.assertRaises(OSError):m.protected_file(link,uid,True)
 def test_pause_requires_exact_staged_digest(self):
  raw=b'CUT_CLUB_MEMBER_CANCELLATION_ENABLED=true\n'
  proof=dict(releaseSha=PIN['releaseSha'],beforeSha256='a'*64,stagedSha256=m.digest(raw),key=m.KEY,stagedValue='true')
  with patch.object(m,'receipt_path',return_value=pathlib.Path('fixture')),patch.object(m,'protected_file',return_value=(json.dumps(proof).encode(),)):
   m.verify_intent(PIN,raw)
   with self.assertRaises(ValueError):m.verify_intent(PIN,raw+b'UNRELATED=drift')
 def test_semantic_code_and_workflow_static(self):
  subprocess.run(['node','--check'],input=m.SEMANTIC,text=True,check=True)
  self.assertIn('after[target]!==x.value',m.SEMANTIC)
  self.assertIn("proc.toString('utf8')",m.SEMANTIC)
  wf=(ROOT/'.github/workflows/casher-member-cancellation-config-stage.yml').read_text()
  for x in ("github.event_name == 'issue_comment'","github.ref == 'refs/heads/main'","github.actor == 'tarek-saad-dev'","github.triggering_actor == 'tarek-saad-dev'","github.event.issue.number == 114","github.event.comment.author_association == 'OWNER'"):
   self.assertIn(x,wf)
  self.assertNotIn('SQL_SERVER_PASSWORD',wf);self.assertNotIn('workflow_dispatch:',wf)
if __name__=='__main__':unittest.main()
