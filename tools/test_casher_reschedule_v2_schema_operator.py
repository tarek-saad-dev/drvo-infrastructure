import contextlib, io, json, subprocess, unittest
from pathlib import Path
from unittest.mock import patch, Mock
import casher_owner_request as requests
import casher_metadata_provision_operator as operator

ROOT=Path(__file__).parent.parent
SHA='a'*40
APPROVAL='APPROVE CASHER READ ONLY BOOKING RESCHEDULE V2 SCHEMA'
COMMENT='drvo casher metadata booking-reschedule-v2-check | '+APPROVAL+' | '+SHA+' | fixture-reschedule-v2-check'
def event(body=COMMENT):
 return {'repository':{'full_name':requests.REPO},'sender':{'login':requests.OWNER},
  'action':'created','issue':{'number':114,'state':'open','user':{'login':requests.OWNER}},
  'comment':{'id':1,'user':{'login':requests.OWNER},'author_association':'OWNER','body':body}}
def ctx(**kwargs):
 return dict(repository=requests.REPO,ref='refs/heads/main',actor=requests.OWNER,
   triggering_actor=requests.OWNER,sha=SHA,event_name='issue_comment',run_attempt='1',**kwargs)

class SchemaOperator(unittest.TestCase):
 def test_exact_owner_comment_and_no_candidate_args(self):
  r=requests.parse('metadata',event(),ctx(),{})
  self.assertEqual(r['operation'],'booking-reschedule-v2-check')
  self.assertEqual(r['approved_infra_sha'],SHA)
  self.assertFalse(any(r[k] for k in requests.FIELDS if k not in ('operation','approved_infra_sha','approval','approval_ref')))
 def test_owner_comment_rejects_wrong_scope_and_extra_args(self):
  for body in [COMMENT+' | SELECT 1', COMMENT.replace(APPROVAL,'bad'),COMMENT.replace(SHA,'b'*40),COMMENT+'\n']:
   with self.assertRaises(ValueError):requests.parse('metadata',event(body),ctx(),{})
  for key,value in [('actor','another'),('triggering_actor','another'),('ref','refs/heads/unreviewed'),('run_attempt','2')]:
   c=ctx();c[key]=value
   with self.assertRaises(ValueError):requests.parse('metadata',event(),c,{})
  e=event();e['comment']['author_association']='MEMBER'
  with self.assertRaises(ValueError):requests.parse('metadata',e,ctx(),{})
  e=event();e['issue']['pull_request']={}
  with self.assertRaises(ValueError):requests.parse('metadata',e,ctx(),{})
 def test_manual_dispatch_exact_and_no_extra_inputs(self):
  e={'repository':{'full_name':requests.REPO},'sender':{'login':requests.OWNER},
     'inputs':{'operation':'booking-reschedule-v2-check','approved_infra_sha':SHA,'approval':APPROVAL,'approval_ref':'fixture-reschedule-v2-check'}}
  c=ctx();c['event_name']='workflow_dispatch'
  self.assertEqual(requests.parse('metadata',e,c,{})['operation'],'booking-reschedule-v2-check')
  e['inputs']['candidate_sha']='b'*40
  with self.assertRaises(ValueError):requests.parse('metadata',e,c,{})
 def test_result_contract(self):
  ok=dict(ready=True,claimKeyReady=True,receiptKeyReady=True,exceptionalHoursReady=True,legacyDayOffState='absent',issues=[],exceptionalHoursIssues=[],legacyDayOffIssues=[])
  self.assertEqual(operator.parse_reschedule_v2_schema_result(json.dumps(ok)),ok)
  bad=dict(ok,ready=False,issues=[dict(TableName='Bookings',ColumnName='BookingID',State='MISSING')])
  optional=dict(ok,exceptionalHoursReady=False,exceptionalHoursIssues=[dict(TableName='TblBranchExceptionalHours',ColumnName='ExceptionID',State='MISSING')])
  self.assertEqual(operator.parse_reschedule_v2_schema_result(json.dumps(optional)),optional)
  validLegacy=dict(ok,legacyDayOffState='present')
  self.assertEqual(operator.parse_reschedule_v2_schema_result(json.dumps(validLegacy)),validLegacy)
  invalidLegacy=dict(ok,ready=False,legacyDayOffState='invalid',legacyDayOffIssues=[dict(TableName='TblEmpDayOff',ColumnName='EmpID',State='MISSING')])
  self.assertEqual(operator.parse_reschedule_v2_schema_result(json.dumps(invalidLegacy)),invalidLegacy)
  self.assertEqual(operator.parse_reschedule_v2_schema_result(json.dumps(bad)),bad)
  for value in [dict(ok,legacyDayOffState='invalid'),dict(ok,legacyDayOffState='hidden'),dict(ok,legacyDayOffIssues=invalidLegacy['legacyDayOffIssues']),dict(invalidLegacy,legacyDayOffIssues=[]),dict(ok,ready=False),dict(ok,ready=1),dict(ok,raw='unapproved'),dict(ok,exceptionalHoursReady=False),dict(ok,claimKeyReady=False),dict(optional,exceptionalHoursIssues=[dict(TableName='Bookings',ColumnName='BookingID',State='MISSING')]),
    dict(bad,issues=[dict(TableName='Unknown',ColumnName='Private',State='MISSING')]),
    dict(bad,issues=bad['issues']*2),dict(ok,issues=[{'TableName':'Bookings','ColumnName':'BookingID','State':'MISSING','row':1}])]:
   with self.assertRaises(ValueError):operator.parse_reschedule_v2_schema_result(json.dumps(value))
 def test_operation_uses_only_fixed_source_and_existing_reader(self):
  active=Mock()
  active.read_text.return_value='fixture-password'
  valid=json.dumps(dict(ready=True,claimKeyReady=True,receiptKeyReady=True,exceptionalHoursReady=True,legacyDayOffState='absent',issues=[],exceptionalHoursIssues=[],legacyDayOffIssues=[]))
  with patch.multiple(operator,ACTIVE=active,RESCHEDULE_V2_SQL='fixed-catalog-only'),patch.object(operator,'protected'),patch.object(operator.os,'open',return_value=12) as op,patch.object(operator.os,'close'),patch.object(operator.fcntl,'flock'),patch.object(operator,'query',return_value=valid) as q:
   out=io.StringIO()
   with contextlib.redirect_stdout(out):operator.reschedule_v2_schema_check(SHA,'fixture-reschedule-v2-check')
   q.assert_called_once_with(operator.LOGIN,'fixture-password',operator.DB,'fixed-catalog-only',True)
   self.assertEqual(op.call_args.args[1],operator.os.O_RDONLY|operator.os.O_NOFOLLOW)
   result=json.loads(out.getvalue())
   self.assertTrue(result['ready']);self.assertEqual(result['infraSha'],SHA)
   self.assertEqual(result['casherContractSha'],'bda454f32a9a3911c62d9a6265ff850b3d1ac9a0')
   self.assertNotIn('fixture-password',out.getvalue())
 def test_workflow_is_main_owner_only_and_no_admin_for_booking(self):
  wf=(ROOT/'.github/workflows/casher-metadata-operator.yml').read_text()
  for label in ["github.ref == 'refs/heads/main'","github.actor == 'tarek-saad-dev'",
    "github.triggering_actor == 'tarek-saad-dev'","github.event.issue.number == 114",
    "APPROVE CASHER READ ONLY BOOKING RESCHEDULE V2 SCHEMA",
    "needs.authorize.outputs.operation == 'provision' && secrets.SQL_SERVER_USER",
    "needs.authorize.outputs.operation == 'provision' && secrets.SQL_SERVER_PASSWORD",
    'args="booking-reschedule-v2-check $APPROVED_SHA $APPROVAL_REF"',
    'RESCHEDULE_V2_SQL=None','StrictHostKeyChecking=yes']:
   self.assertIn(label,wf)
  for forbidden in ['pull_request:','pull_request_target:','  push:']:
   self.assertNotIn(forbidden,wf)
  for section in wf.split('        run: |\n')[1:]:
   lines=[]
   for line in section.splitlines():
    if line and not line.startswith(' '*10):break
    lines.append(line[10:])
   subprocess.run(['bash','-n'],input='\n'.join(lines)+'\n',text=True,check=True)
  fixture=(ROOT/'.github/workflows/casher-reschedule-v2-schema-fixture.yml').read_text()
  self.assertIn('pull_request:',fixture);self.assertIn('contents: read',fixture)
  self.assertNotIn('secrets.',fixture);self.assertNotIn('workflow_dispatch:',fixture)
  shell=(ROOT/'tools/casher-reschedule-v2-schema-fixture.sh').read_text()
  self.assertIn('--network none',shell);self.assertIn('github-hosted',shell)
  self.assertNotIn('ssh ',shell)
  subprocess.run(['bash','-n'],input=shell,text=True,check=True)

if __name__=='__main__':unittest.main()
