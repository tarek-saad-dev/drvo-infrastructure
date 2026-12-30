import contextlib,importlib.util,json,pathlib,unittest
from unittest.mock import Mock
ROOT=pathlib.Path(__file__).resolve().parent.parent
def module(name,path):
 spec=importlib.util.spec_from_file_location(name,ROOT/'tools'/path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
m=module('meta','casher-member-reschedule-metadata.py')
ready=module('ready','casher-member-booking-runtime-readiness.py')
P=m.EXPECTED_PIN
def data(schema=False):
 r={k:True for k in ready.BOOLEAN_KEYS}
 r.update(ok=True,version=1,cutCanonicalBranches=False,cutNoUnexpectedActiveMappings=False,rescheduleEnabled=False,rescheduleActiveReady=False,rescheduleActivationReady=False,slotClaimsEnforced=False,rescheduleSchemaReady=schema)
 return r
class ReadOnlyMetadata(unittest.TestCase):
 def test_exact_pin_and_pair(self):
  self.assertEqual(json.loads((ROOT/'docs/casher-member-reschedule-metadata-pin.json').read_text()),P)
  self.assertEqual(set(P['metadataBlobs']),set(m.PATHS))
  with self.assertRaises(ValueError):m.pin_ok(dict(P,releaseSha='a'*40))
  self.assertTrue(m.validate_pair(ready,P,data(),data(True))['rescheduleSchemaReady'])
  self.assertFalse(m.validate_pair(ready,P,data(),data())['rescheduleSchemaReady'])
 def test_no_activation_scope_or_drift(self):
  for a,b in [(data(True),data(True)),(data(),dict(data(),rescheduleEnabled=True)),(data(),dict(data(),cancellationEnabled=False)),(data(),dict(data(),bookingEntitled=False)),(dict(data(),slotClaimsEnforced=True),dict(data(),slotClaimsEnforced=True)),(data(),dict(data(),secret='fixture'))]:
   with self.assertRaises(ValueError):m.validate_pair(ready,P,a,b)
 def test_owner_exact_command(self):
  ctx=dict(repo=m.REPO,ref='refs/heads/main',actor=m.OWNER,trigger=m.OWNER,event='issue_comment',attempt='1',sha='b'*40)
  event={'repository':{'full_name':m.REPO},'sender':{'login':m.OWNER},'action':'created','issue':{'number':114,'state':'open','user':{'login':m.OWNER}},'comment':{'author_association':'OWNER','user':{'login':m.OWNER},'id':1,'body':m.PREFIX+'b'*40+' | '+P['releaseSha']}}
  m.authorize(event,ctx,P)
  for k,v in [('actor','unknown'),('attempt','2'),('trigger','unknown')]:
   with self.assertRaises(ValueError):m.authorize(event,dict(ctx,**{k:v}),P)
 def test_fixed_failure_only(self):
  for code in m.STAGES:self.assertEqual(m.remote_failure(m.failure(code)+'\n'),code)
  self.assertEqual(m.remote_failure('private config fixture'),'TRANSPORT')
  self.assertEqual(m.remote_failure(m.failure('LOCK')+'\nprivate config fixture'),'TRANSPORT')
 def test_locked_probe_and_no_write(self):
  stage=Mock();stage.runtime.return_value=(1001,77);stage.snapshots.return_value={'fixture':b'unchanged'};stage.as_app.side_effect=[json.dumps(data()),json.dumps(data(True))]
  lock=Mock()
  @contextlib.contextmanager
  def locked():yield lock
  stage.shared_deployment_lock.side_effect=locked
  self.assertTrue(m.probe(stage,ready,P)['rescheduleSchemaReady'])
  self.assertIn('/api/internal/member-booking/reschedule-readiness',stage.as_app.call_args_list[1].args[0][-1]);self.assertIn('/api/internal/member-booking/readiness',stage.as_app.call_args_list[0].args[0][-1])
  for method in ('atomic_flag','record_intent','edit_flag','remote_locked'):
   getattr(stage,method).assert_not_called()
  stage.as_app.side_effect=[json.dumps(data()),json.dumps(data(True))];stage.runtime.side_effect=[(1001,77),(1001,78)]
  with self.assertRaises(ValueError):m.probe(stage,ready,P)
if __name__=='__main__':unittest.main()
