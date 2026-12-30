import contextlib,hashlib,importlib.util,json,pathlib,subprocess,tempfile,unittest
from unittest.mock import Mock,patch
ROOT=pathlib.Path(__file__).resolve().parent.parent
def module(name,path):
 spec=importlib.util.spec_from_file_location(name,ROOT/'tools'/path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
m=module('recover','casher-member-cancellation-stage-recovery.py')
diag=module('diag','casher-member-cancellation-stage-diagnosis.py')
stage=module('stage','casher-member-cancellation-config-stage.py')
ready=module('ready','casher-member-booking-runtime-readiness.py')
P=m.EXPECTED_PIN
def ctx():return dict(repo=m.REPO,ref='refs/heads/main',actor=m.OWNER,trigger=m.OWNER,event='issue_comment',attempt='1',sha='a'*40)
def event():
 return {'repository':{'full_name':m.REPO},'sender':{'login':m.OWNER},'action':'created','issue':{'number':114,'state':'open','user':{'login':m.OWNER}},'comment':{'author_association':'OWNER','user':{'login':m.OWNER},'id':1,'body':m.PREFIX+'a'*40+' | '+P['releaseSha']}}
def bytes_digest(b):return hashlib.sha256(b).hexdigest()
BEFORE=b'UNRELATED=fixture\n'
AFTER=stage.edit_flag(BEFORE,'true')
def intent():
 return dict(releaseSha=P['releaseSha'],key=stage.KEY,stagedValue='true',beforeSha256=bytes_digest(BEFORE),stagedSha256=bytes_digest(AFTER))

class ExactRecovery(unittest.TestCase):
 def fixture(self):
  fake=Mock();fake.APP=pathlib.Path('/fixture-not-production');fake.runtime.return_value=(1001,77);fake.digest.side_effect=bytes_digest
  before=(BEFORE,('old',),1001,1001,0o600);after=(AFTER,('new',),1001,1001,0o600)
  current={'.env.local':before,'.env':None,'.env.production':None,'.env.production.local':None};updated=dict(current,**{'.env.local':after})
  fake.snapshots.return_value=current
  fake.edit_flag.side_effect=stage.edit_flag
  fake.require_ready.return_value={'proof':True};fake.as_app.side_effect=['{}','OK','{}']
  lock=Mock()
  @contextlib.contextmanager
  def locked():yield lock
  fake.shared_deployment_lock.side_effect=locked
  temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
  path=pathlib.Path(temp.name)/'receipt';path.write_text('synthetic')
  fake.receipt_path.return_value=path
  fake.protected_file.return_value=(json.dumps(intent()).encode(),('receipt',),0,0,0o600)
  def write(*args):fake.snapshots.return_value=updated
  fake.atomic_flag.side_effect=write
  return fake,current,updated,lock
 def test_owner_and_pin(self):
  m.authorize(event(),ctx(),P)
  for k,v in [('actor','stranger'),('trigger','stranger'),('attempt','2'),('ref','refs/heads/other')]:
   with self.assertRaises(ValueError):m.authorize(event(),dict(ctx(),**{k:v}),P)
  e=event();e['comment']['body']=diag.PREFIX+'a'*40+' | '+P['releaseSha']
  with self.assertRaises(ValueError):m.authorize(e,ctx(),P)
  with self.assertRaises(ValueError):m.exact_pin(dict(P,releaseSha='a'*40))
  stage.require_exclusive_deployment_window(P,'activate')
 def test_resume_existing_exact_receipt_once(self):
  fake,current,updated,lock=self.fixture()
  self.assertEqual(m.resume(fake,ready,diag,P),m.result(P))
  fake.atomic_flag.assert_called_once_with(fake.APP/'.env.local',current['.env.local'],AFTER,1001)
  self.assertGreaterEqual(lock.call_count,3)
  for name in ('record_intent','remote','remote_locked'):
   getattr(fake,name).assert_not_called()
 def test_staged_or_drifted_or_invalid_receipt_never_mutates(self):
  for scenario in ('staged','drift','invalid','wrongdigest','missing','explicitFalse'):
   fake,current,updated,_=self.fixture()
   if scenario=='staged':fake.snapshots.return_value=updated
   if scenario=='drift':fake.snapshots.return_value=dict(current,**{'.env.local':(BEFORE+b'OTHER=drift\n',)})
   if scenario=='invalid':fake.protected_file.return_value=(b'{"duplicate":1,"duplicate":2}',('receipt',),0,0,0o600)
   if scenario=='wrongdigest':fake.protected_file.return_value=(json.dumps(dict(intent(),stagedSha256='a'*64)).encode(),('receipt',),0,0,0o600)
   if scenario=='missing':fake.receipt_path.return_value.unlink()
   if scenario=='explicitFalse':fake.snapshots.return_value=dict(current,**{'.env.local':(BEFORE+b'CUT_CLUB_MEMBER_CANCELLATION_ENABLED=false\n',)})
   with self.assertRaises(m.Refusal) as e:m.resume(fake,ready,diag,P)
   self.assertEqual(e.exception.code,'INTENT')
   fake.atomic_flag.assert_not_called();fake.record_intent.assert_not_called()
 def test_prewrite_runtime_or_snapshot_or_receipt_drift_refused(self):
  for scenario in ('runtime','snapshot','receipt','semantic'):
   fake,current,updated,_=self.fixture()
   if scenario=='runtime':fake.runtime.side_effect=[(1001,77),(1001,78)]
   if scenario=='snapshot':fake.snapshots.side_effect=[current,updated]
   if scenario=='receipt':
    r=fake.protected_file.return_value;fake.protected_file.side_effect=[r,r,(*r[:1],('changed',),*r[2:])]
   if scenario=='semantic':fake.as_app.side_effect=['{}','NOT_OK']
   with self.assertRaises(m.Refusal):m.resume(fake,ready,diag,P)
   fake.atomic_flag.assert_not_called()
 def test_atomic_exception_or_postwrite_mismatch_never_retries(self):
  for scenario in ('atomic','post'):
   fake,*_=self.fixture()
   fake.atomic_flag.side_effect=PermissionError('private fixture') if scenario=='atomic' else None
   with self.assertRaises(m.Unknown):m.resume(fake,ready,diag,P)
   fake.atomic_flag.assert_called_once();fake.record_intent.assert_not_called()
 def test_transport_only_exact_success_or_refusal_no_raw_output(self):
  from types import SimpleNamespace
  fake=Mock()
  ok=SimpleNamespace(stdout=m.ATOMIC_MARKER+'\n'+json.dumps(m.result(P))+'\n',returncode=0)
  m.finish(ok,P,fake);fake.verify_release.assert_called_once_with(P,'activate')
  with self.assertRaises(m.Refusal):m.finish(SimpleNamespace(stdout=m.failure('INTENT')+'\n',returncode=1),P,fake)
  for raw in ('private fixture',m.ATOMIC_MARKER+'\nprivate fixture',json.dumps(m.result(P))):
   with self.assertRaises(m.Unknown):m.finish(SimpleNamespace(stdout=raw,returncode=1),P,fake)
 def test_workflow_no_manual_dispatch(self):
  wf=(ROOT/'.github/workflows/casher-member-cancellation-stage-recovery.yml').read_text()
  self.assertNotIn('workflow_dispatch:',wf)
  self.assertIn('github.event.comment.author_association',wf)
  self.assertIn('drvo-production-admin',wf)
if __name__=='__main__':unittest.main()
