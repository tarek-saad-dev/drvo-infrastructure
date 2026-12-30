import contextlib,importlib.util,json,pathlib,unittest
from unittest.mock import Mock,patch
ROOT=pathlib.Path(__file__).resolve().parent.parent
def module(name,path):
 spec=importlib.util.spec_from_file_location(name,ROOT/'tools'/path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
m=module('meta','casher-member-reschedule-schema-facts.py')
ready=module('ready','casher-member-booking-runtime-readiness.py')
P=m.EXPECTED_PIN
def data(schema=False):
 r={k:True for k in ready.BOOLEAN_KEYS}
 r.update(ok=True,version=1,cutCanonicalBranches=False,cutNoUnexpectedActiveMappings=False,rescheduleEnabled=False,rescheduleActiveReady=False,rescheduleActivationReady=False,slotClaimsEnforced=False,rescheduleSchemaReady=schema)
 return r
def facts(schema=False,complete=True):
 r={k:True for k in m.FACT_KEYS}
 if not schema:r['slotClaimUniqueIndexReady']=False
 if not complete:r={k:False for k in m.FACT_KEYS}
 return dict(ok=True,version=1,metadataProbeComplete=complete,cancellationActiveReady=True,cutCanonicalPairVerified=True,rescheduleSchemaReady=schema,rescheduleActivationReady=False,rescheduleEnabled=False,slotClaimsEnforced=False,**r)
class ReadOnlyMetadata(unittest.TestCase):
 def test_exact_pin_and_pair(self):
  self.assertEqual(json.loads((ROOT/'docs/casher-member-reschedule-schema-facts-pin.json').read_text()),P)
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
  self.assertEqual(m.remote_failure('x'*10000),'TRANSPORT');self.assertEqual(m.remote_failure(None),'TRANSPORT')
  self.assertEqual(m.remote_failure(m.failure('LOCK')+'\nprivate config fixture'),'TRANSPORT')
 def test_exact_six_release_metadata_blob_urls_and_refusal_before_existing_stage_gate(self):
  root='https://api.github.com/repos/tarek-saad-dev/casher/contents/'
  urls=[root+path+'?ref='+P['releaseSha'] for path in m.PATHS]
  def response(sha):
   view=Mock();view.status=200;view.read.return_value=json.dumps({'sha':sha}).encode()
   ctx=contextlib.nullcontext(view);return ctx
  fake=Mock()
  with patch.object(m.urllib.request,'urlopen',side_effect=[response(P['metadataBlobs'][path]) for path in m.PATHS]) as opened:
   m.verify_release(fake,P)
  self.assertEqual([call.args[0].full_url for call in opened.call_args_list],urls)
  self.assertTrue(all(call.kwargs=={'timeout':10} for call in opened.call_args_list))
  fake.verify_release.assert_called_once_with(m.stage_pin(P),'activate')
  for bad in (response('a'*40),response(None),ValueError('missing fixture path')):
   fake=Mock()
   with patch.object(m.urllib.request,'urlopen',side_effect=[bad]) as opened:
    with self.assertRaises(ValueError):m.verify_release(fake,P)
   fake.verify_release.assert_not_called();self.assertEqual(opened.call_count,1)
  fake=Mock()
  with patch.object(m.urllib.request,'urlopen') as opened:
   with self.assertRaises(ValueError):m.verify_release(fake,dict(P,metadataBlobs={}))
  opened.assert_not_called();fake.verify_release.assert_not_called()
 def test_strict_facts_output_and_consistency(self):
  self.assertFalse(m.validate_facts(ready,P,data(),data(),facts())['slotClaimUniqueIndexReady'])
  self.assertTrue(m.validate_facts(ready,P,data(),data(True),facts(True))['rescheduleSchemaReady'])
  self.assertFalse(m.validate_facts(ready,P,data(),data(),facts(False,False))['metadataProbeComplete'])
  for bad in (dict(facts(),secret='fixture'),dict(facts(),slotClaimUniqueIndexReady=True),dict(facts(),metadataProbeComplete=False),dict(facts(),cancellationActiveReady=False)):
   with self.assertRaises(ValueError):m.validate_facts(ready,P,data(),data(),bad)
  import subprocess
  subprocess.run(['node','--check'],input=m.facts_node(ready),text=True,check=True)
 def test_each_fixed_category_is_independently_reported_and_never_raw(self):
  self.assertEqual(len(m.FACT_KEYS),34);self.assertEqual(len(set(m.FACT_KEYS)),34)
  for key in m.FACT_KEYS:
   f=facts(False);f.update({k:k!=key for k in m.FACT_KEYS})
   result=m.validate_facts(ready,P,data(),data(),f)
   self.assertEqual([k for k in m.FACT_KEYS if not result[k]],[key])
   self.assertTrue(result['metadataProbeComplete']);self.assertFalse(result['rescheduleSchemaReady'])
   for raw in ('private synthetic schema value',None,1):
    bad=dict(f,**{key:raw})
    with self.assertRaises(ValueError):m.validate_facts(ready,P,data(),data(),bad)
   missing=dict(f);missing.pop(key)
   with self.assertRaises(ValueError):m.validate_facts(ready,P,data(),data(),missing)
 def test_locked_probe_and_no_write(self):
  stage=Mock();stage.runtime.return_value=(1001,77);stage.snapshots.return_value={'fixture':b'unchanged'};stage.as_app.side_effect=[json.dumps(data()),json.dumps(data(True)),json.dumps(facts(True))]
  lock=Mock()
  @contextlib.contextmanager
  def locked():yield lock
  stage.shared_deployment_lock.side_effect=locked
  self.assertTrue(m.probe(stage,ready,P)['rescheduleSchemaReady'])
  self.assertIn('/api/internal/member-booking/reschedule-readiness',stage.as_app.call_args_list[1].args[0][-1]);self.assertIn('/api/internal/member-booking/readiness',stage.as_app.call_args_list[0].args[0][-1]);self.assertIn('/api/internal/member-booking/reschedule-schema-facts',stage.as_app.call_args_list[2].args[0][-1])
  for method in ('atomic_flag','record_intent','edit_flag','remote_locked'):
   getattr(stage,method).assert_not_called()
  stage.as_app.side_effect=[json.dumps(data()),json.dumps(data(True))];stage.runtime.side_effect=[(1001,77),(1001,78)]
  with self.assertRaises(ValueError):m.probe(stage,ready,P)
if __name__=='__main__':unittest.main()
