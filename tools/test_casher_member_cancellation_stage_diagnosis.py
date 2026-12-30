import contextlib,hashlib,importlib.util,json,pathlib,subprocess,tempfile,unittest
from unittest.mock import Mock,patch
ROOT=pathlib.Path(__file__).resolve().parent.parent
def module(name,path):
 spec=importlib.util.spec_from_file_location(name,ROOT/'tools'/path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
m=module('diagnose','casher-member-cancellation-stage-diagnosis.py')
stage=module('stage','casher-member-cancellation-config-stage.py')
ready=module('ready','casher-member-booking-runtime-readiness.py')
P=m.EXPECTED_PIN
def ctx():return dict(repo=m.REPO,ref='refs/heads/main',actor=m.OWNER,trigger=m.OWNER,event='issue_comment',attempt='1',sha='a'*40)
def event():
 return {'repository':{'full_name':m.REPO},'sender':{'login':m.OWNER},'action':'created','issue':{'number':114,'state':'open','user':{'login':m.OWNER}},'comment':{'author_association':'OWNER','user':{'login':m.OWNER},'id':1,'body':m.PREFIX+'a'*40+' | '+P['releaseSha']}}
def bytes_digest(b):return hashlib.sha256(b).hexdigest()
BEFORE=b'UNRELATED=fixture\nCUT_CLUB_MEMBER_CANCELLATION_ENABLED=false\n'
AFTER=BEFORE.replace(b'ENABLED=false',b'ENABLED=true')
def intent():
 return dict(releaseSha=P['releaseSha'],key=m.KEY,stagedValue='true',beforeSha256=bytes_digest(BEFORE),stagedSha256=bytes_digest(AFTER))
class FixedReadOnlyDiagnosis(unittest.TestCase):
 def test_pin_matches_reviewed_stage_and_ready_manifests(self):
  self.assertEqual(json.loads((ROOT/'docs/casher-member-cancellation-config-pin.json').read_text()),P)
  self.assertEqual(json.loads((ROOT/'docs/casher-member-booking-runtime-pin.json').read_text()),stage.readiness_pin(P))
  stage.require_exclusive_deployment_window(P,'activate')
  for k,v in [('releaseSha','b'*40),('deployRunId',1),('reviewedContractBlob','b'*40)]:
   with self.assertRaises(ValueError):m.exact_pin(dict(P,**{k:v}))
 def test_exact_owner_only_issue_and_prefix(self):
  m.authorize(event(),ctx(),P)
  for k,v in [('actor','stranger'),('trigger','stranger'),('attempt','2'),('ref','refs/heads/other')]:
   with self.assertRaises(ValueError):m.authorize(event(),dict(ctx(),**{k:v}),P)
  for fragment in ('ACTIVATE CUT MEMBER CANCELLATION','arbitrary',''):
   e=event();e['comment']['body']=fragment
   with self.assertRaises(ValueError):m.authorize(e,ctx(),P)
  e=event();e['comment']['author_association']='COLLABORATOR'
  with self.assertRaises(ValueError):m.authorize(e,ctx(),P)
 def test_flag_strict_matches_only_exact_staged_literal(self):
  self.assertEqual(m.strict_flag(BEFORE),dict(flagPresent=True,flagTrue=False,flagExplicitFalse=True))
  self.assertEqual(m.strict_flag(AFTER),dict(flagPresent=True,flagTrue=True,flagExplicitFalse=False))
  self.assertFalse(m.strict_flag(b'UNRELATED=fixture\n')['flagPresent'])
  for raw in (AFTER+AFTER,b'export '+AFTER.splitlines()[-1],b'CUT_CLUB_MEMBER_CANCELLATION_ENABLED=maybe',b'\0'):
   with self.assertRaises(ValueError):m.strict_flag(raw)
 def test_receipt_distinguishes_staged_before_unknown_and_absent(self):
  with tempfile.TemporaryDirectory() as d:
   f=pathlib.Path(d)/'receipt';fake=Mock();fake.receipt_path.return_value=f;fake.digest.side_effect=bytes_digest
   self.assertFalse(m.receipt_state(fake,P,BEFORE)[0]['receiptExists'])
   f.write_text('synthetic fixture');fake.protected_file.return_value=(json.dumps(intent()).encode(),('identity',),0,0,0o600)
   staged,_=m.receipt_state(fake,P,AFTER);self.assertTrue(staged['receiptIntentValid']);self.assertTrue(staged['receiptStagedDigestMatches']);self.assertFalse(staged['receiptBeforeDigestMatches'])
   before,_=m.receipt_state(fake,P,BEFORE);self.assertTrue(before['receiptBeforeDigestMatches']);self.assertFalse(before['receiptStagedDigestMatches'])
   drift,_=m.receipt_state(fake,P,AFTER+b'OTHER=drift');self.assertFalse(drift['receiptStagedDigestMatches']);self.assertFalse(drift['receiptBeforeDigestMatches'])
   fake.protected_file.return_value=(b'{"duplicate":1,"duplicate":2}',('identity',),0,0,0o600)
   self.assertFalse(m.receipt_state(fake,P,AFTER)[0]['receiptIntentValid'])
   fake.protected_file.side_effect=ValueError();bad,_=m.receipt_state(fake,P,AFTER);self.assertTrue(bad['receiptExists']);self.assertFalse(bad['receiptProtected'])
 def test_output_allowlist_rejects_nonbooleans_and_impossible_receipt(self):
  data={k:False for k in m.FIELDS}
  self.assertEqual(m.validate_result(data),data)
  for bad in (dict(data,secret='fixture'),dict(data,flagTrue='true'),dict(data,receiptStagedDigestMatches=True),dict(data,runtimeCancellationActiveReady=True),dict(data,processFlagAbsent=True)):
   with self.assertRaises(ValueError):m.validate_result(bad)
 def test_diagnosis_no_mutation_and_lock_snapshot_revalidation(self):
  fake=Mock();fake.runtime.return_value=(1001,77);fake.snapshots.return_value={'.env.local':(AFTER,),' .env':None,'.env.production':None,'.env.production.local':None}
  lock=Mock()
  @contextlib.contextmanager
  def locked():
   yield lock
  fake.shared_deployment_lock.side_effect=locked
  fake.readiness_pin.return_value=stage.readiness_pin(P)
  data={k:True for k in ready.BOOLEAN_KEYS};data.update(ok=True,version=1,cutCanonicalBranches=False,cutNoUnexpectedActiveMappings=False,cancellationEnabled=False,cancellationActiveReady=False,rescheduleEnabled=False,rescheduleActiveReady=False,rescheduleActivationReady=False)
  shadow=dict(otherProductionFilesShadowFree=True,processEnvironmentReadable=True,processFlagAbsent=True)
  fake.as_app.side_effect=[json.dumps(data),json.dumps(shadow),json.dumps(data)]
  with tempfile.TemporaryDirectory() as d:
   f=pathlib.Path(d)/'receipt';f.write_text('fixture');fake.receipt_path.return_value=f;fake.digest.side_effect=bytes_digest
   fake.protected_file.return_value=(json.dumps(intent()).encode(),('identity',),0,0,0o600)
   result=m.diagnose(fake,ready,P)
   self.assertTrue(result['flagTrue']);self.assertTrue(result['receiptStagedDigestMatches']);self.assertFalse(result['runtimeCancellationEnabled']);self.assertTrue(result['runtimeCancellationActivationReady'])
   self.assertEqual(set(result),set(m.FIELDS));self.assertGreaterEqual(lock.call_count,2)
   for name in ('atomic_flag','record_intent','edit_flag','remote','remote_locked'):
    getattr(fake,name).assert_not_called()
   fake.as_app.side_effect=[json.dumps(data),json.dumps(shadow)]
   fake.snapshots.side_effect=[fake.snapshots.return_value,{**fake.snapshots.return_value,'.env.local':(b'changed',)}]
   with self.assertRaises(ValueError):m.diagnose(fake,ready,P)
 def test_allowlisted_failure_stages_never_echo_raw_remote_output(self):
  for code in m.FAILURE_STAGES:
   msg=m.failure_message(code)
   self.assertRegex(msg,r'^CASHER_MEMBER_CANCELLATION_STAGE_DIAGNOSIS_REFUSED_[A-Z_]+
  subprocess.run(['node','--check'],input=m.SHADOW_NODE,text=True,check=True)
  wf=(ROOT/'.github/workflows/casher-member-cancellation-stage-diagnosis.yml').read_text()
  for token in ("github.event_name == 'issue_comment'","github.ref == 'refs/heads/main'","github.actor == 'tarek-saad-dev'","github.triggering_actor == 'tarek-saad-dev'","github.event.issue.number == 114","github.event.comment.author_association == 'OWNER'"):
   self.assertIn(token,wf)
  self.assertNotIn('workflow_dispatch:',wf);self.assertNotIn('SQL_SERVER_PASSWORD',wf)
if __name__=='__main__':unittest.main()
)
   self.assertEqual(m.read_remote_failure(msg+'\n'),code)
  secret='SECRET_OR_CONFIG=fixture-sensitive'
  for raw in (secret,m.failure_message('LOCK')+'\n'+secret,m.FAILURE_PREFIX+secret+'\n','x'*300,None):
   self.assertEqual(m.read_remote_failure(raw),'TRANSPORT')
  self.assertNotIn(secret,m.failure_message(secret))
  self.assertEqual(m.DiagnosticRefusal(secret).code,'PRECONDITION')
 def test_diagnostic_failure_reports_only_fixed_phase(self):
  fake=Mock();fake.require_exclusive_deployment_window.side_effect=ValueError('fixture secret')
  with self.assertRaises(m.DiagnosticRefusal) as error:m.diagnose(fake,ready,P)
  self.assertEqual(str(error.exception),'REMOTE_SETUP')
  self.assertFalse(error.exception.__cause__)
  fake.require_exclusive_deployment_window.side_effect=None
  @contextlib.contextmanager
  def locked():yield Mock()
  fake.shared_deployment_lock.side_effect=locked
  fake.runtime.side_effect=PermissionError('private runtime data')
  with self.assertRaises(m.DiagnosticRefusal) as error:m.diagnose(fake,ready,P)
  self.assertEqual(str(error.exception),'RUNTIME_IDENTITY')
  fake.runtime.side_effect=None;fake.runtime.return_value=(1001,77)
  fake.snapshots.side_effect=PermissionError('private config data')
  with self.assertRaises(m.DiagnosticRefusal) as error:m.diagnose(fake,ready,P)
  self.assertEqual(str(error.exception),'PROTECTED_SNAPSHOT')
  self.assertNotIn('private',str(error.exception))
 def test_shadow_parser_compiles_and_workflow_has_no_dispatch(self):
  subprocess.run(['node','--check'],input=m.SHADOW_NODE,text=True,check=True)
  wf=(ROOT/'.github/workflows/casher-member-cancellation-stage-diagnosis.yml').read_text()
  for token in ("github.event_name == 'issue_comment'","github.ref == 'refs/heads/main'","github.actor == 'tarek-saad-dev'","github.triggering_actor == 'tarek-saad-dev'","github.event.issue.number == 114","github.event.comment.author_association == 'OWNER'"):
   self.assertIn(token,wf)
  self.assertNotIn('workflow_dispatch:',wf);self.assertNotIn('SQL_SERVER_PASSWORD',wf)
if __name__=='__main__':unittest.main()
