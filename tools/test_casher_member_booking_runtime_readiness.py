import importlib.util,json,pathlib,subprocess,unittest
from unittest.mock import patch
ROOT=pathlib.Path(__file__).resolve().parent.parent
spec=importlib.util.spec_from_file_location('readiness',ROOT/'tools/casher-member-booking-runtime-readiness.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
SHA='a'*40
PIN=dict(reviewedContractSource='b'*40,reviewedContractBlob='c'*40,releaseSha='d'*40,deployRunId=1)
def event(**kwargs):
 e={'repository':{'full_name':m.REPO},'sender':{'login':m.OWNER},'action':'created','issue':{'number':114,'state':'open','user':{'login':m.OWNER}},'comment':{'author_association':'OWNER','user':{'login':m.OWNER},'id':1,'body':m.PREFIX+SHA+' | '+PIN['releaseSha']}}
 return e
def context():
 return dict(repo=m.REPO,ref='refs/heads/main',actor=m.OWNER,trigger=m.OWNER,event='issue_comment',attempt='1',sha=SHA)
def result(**kwargs):
 r={k:True for k in m.BOOLEAN_KEYS};r.update(ok=True,version=1,cancellationEnabled=False,rescheduleEnabled=False,cancellationActiveReady=False,rescheduleActiveReady=False);r.update(kwargs);return r
class ReadinessGate(unittest.TestCase):
 def test_pin_blank_refuses_before_ssh(self):
  with self.assertRaises(ValueError):m.verify_pin({'reviewedContractSource':'','reviewedContractBlob':'','releaseSha':'','deployRunId':0})
  self.assertEqual(m.verify_pin(PIN),PIN)
 def test_exact_owner_scope(self):
  m.approve(event(),context(),PIN)
  for key,value in [('actor','other'),('trigger','other'),('ref','refs/heads/branch'),('attempt','2')]:
   c=context();c[key]=value
   with self.assertRaises(ValueError):m.approve(event(),c,PIN)
  e=event();e['comment']['body']+=' | any'
  with self.assertRaises(ValueError):m.approve(e,context(),PIN)
 def test_fixed_response_and_off_can_be_ready(self):
  data=m.validate_response(result(),PIN);self.assertTrue(data['cancellationActivationReady']);self.assertFalse(data['cancellationActiveReady'])
  self.assertEqual(data['releaseSha'],PIN['releaseSha'])
  for bad in [result(extra='private'),result(ok=False),result(version=True),result(localTarget=False),result(metadataVisible=False),result(cutTenantMapped=False),result(cutCanonicalBranches=False),result(cutGleemMapped=False),result(cutCampMapped=False),result(cutCanonicalMappingsUnique=False),result(cutCanonicalPairVerified=False),result(bookingEntitled=False),result(memberSessionSchemaReady=False),
    result(cancellationActiveReady=True),result(cancellationEnabled=True,rescheduleActivationReady=False,rescheduleActiveReady=True),result(slotClaimsEnforced=False)]:
   with self.assertRaises(ValueError):m.validate_response(bad,PIN)
 def test_pair_and_unexpected_mapping_consistency(self):
  # Pair is sufficient only for signed cancellation hard-scoped to the pair.
  extra=result(cutNoUnexpectedActiveMappings=False,cutCanonicalBranches=False,rescheduleActivationReady=False)
  self.assertTrue(m.validate_response(extra,PIN)['cancellationActivationReady'])
  with self.assertRaises(ValueError):m.validate_response(dict(extra,rescheduleActivationReady=True),PIN)
  with self.assertRaises(ValueError):m.validate_response(dict(extra,cutCanonicalPairVerified=False),PIN)
  for key in ('cutGleemMapped','cutCampMapped','cutCanonicalMappingsUnique'):
   incomplete=result(**{key:False,'cutCanonicalPairVerified':False,'cutCanonicalBranches':False,'cancellationActivationReady':False,'rescheduleActivationReady':False})
   self.assertFalse(m.validate_response(incomplete,PIN)['cancellationActivationReady'])
   with self.assertRaises(ValueError):m.validate_response(dict(incomplete,cancellationActivationReady=True),PIN)
 def test_node_syntax_and_fixed_loopback_auth(self):
  subprocess.run(['node','--check'],input=m.NODE,text=True,check=True)
  self.assertIn("http://127.0.0.1:3000/api/internal/member-booking/readiness",m.NODE)
  self.assertIn("redirect:'error'",m.NODE);self.assertIn("method:'GET'",m.NODE);self.assertIn("authorization:'Bearer '+key",m.NODE)
  self.assertIn("total>8192",m.NODE);self.assertNotIn("console.log",m.NODE)
  self.assertNotIn('mssql',m.NODE)
 def test_production_workflow_owner_only(self):
  wf=(ROOT/'.github/workflows/casher-member-booking-runtime-readiness.yml').read_text()
  for x in ("github.event_name == 'issue_comment'","github.ref == 'refs/heads/main'","github.actor == 'tarek-saad-dev'","github.triggering_actor == 'tarek-saad-dev'","github.event.issue.number == 114","github.event.comment.author_association == 'OWNER'"):
   self.assertIn(x,wf)
  self.assertNotIn('SQL_SERVER_PASSWORD',wf);self.assertNotIn('workflow_dispatch:',wf)
if __name__=='__main__':unittest.main()
