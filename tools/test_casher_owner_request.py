import copy,json,unittest
from pathlib import Path
from casher_owner_request import parse,PHRASES,PREFIX,OWNER,REPO
SHA='a'*40
PIN={'sourceSha':'b'*40,'bundleManifestDigest':'c'*64,'registryManifestDigest':'d'*64}
REF='owner-approved-fixture'
def event(body):
 return {'action':'created','repository':{'full_name':REPO},'sender':{'login':OWNER},'issue':{'number':114,'state':'open','user':{'login':OWNER}},'comment':{'id':10,'body':body,'user':{'login':OWNER},'author_association':'OWNER'}}
def ctx(**kwargs):
 return dict(repository=REPO,ref='refs/heads/main',actor=OWNER,triggering_actor=OWNER,sha=SHA,event_name='issue_comment',run_attempt='1',**kwargs)
def command(family,op,extra=()):
 return ' | '.join([PREFIX[(family,op)],PHRASES[op],SHA,REF,*extra])
class Gate(unittest.TestCase):
 def test_exact_owner_commands(self):
  for family,op,extra in [('metadata','provision',()),('metadata','reconcile',()),('metadata','plan',('b'*40,'c'*64,'d'*64)),('recovery','prepare',()),('recovery','recovery',('b'*40,'c'*64,'e'*64,'owner-plan-fixture','d'*64))]:
   out=parse(family,event(command(family,op,extra)),ctx(),PIN)
   self.assertEqual(out['operation'],op)
   self.assertEqual(out['approval_ref'],REF)
 def test_wrong_issue_closed_pr_author_comment_association_sender_and_rerun(self):
  good=event(command('metadata','provision'))
  for path,value in [(('issue','number'),115),(('issue','state'),'closed'),(('issue','pull_request'),{'url':'not allowed'}),(('issue','user','login'),'other'),(('comment','user','login'),'other'),(('comment','author_association'),'MEMBER'),(('sender','login'),'other'),(('action',),'edited'),(('comment','id'),0)]:
   bad=copy.deepcopy(good);p=bad
   for key in path[:-1]:p=p[key]
   p[path[-1]]=value
   with self.assertRaises(ValueError):parse('metadata',bad,ctx(),PIN)
  for change in [{'actor':'other'},{'triggering_actor':'other'},{'ref':'refs/heads/draft'},{'sha':'f'*40},{'run_attempt':'2'},{'repository':'other/repo'}]:
   bad=ctx();bad.update(change)
   with self.assertRaises(ValueError):parse('metadata',good,bad,PIN)
 def test_wrong_phrase_reference_format_and_pins(self):
  base=command('metadata','provision')
  for bad in [base.replace(PHRASES['provision'],'APPROVE SOMETHING ELSE'),base.replace(REF,'ref;command'),base+' | extra',base+'\n',base.replace(' | ','|'),base.lower(),command('metadata','plan',('f'*40,'c'*64,'d'*64)),command('metadata','plan',('b'*40,'f'*64,'d'*64)),command('metadata','plan',('b'*40,'c'*64,'f'*64)),command('recovery','prepare')]:
   with self.assertRaises(ValueError):parse('metadata',event(bad),ctx(),PIN)
  for extra in [('b'*40,'c'*64,'e'*64,'bad;ref','d'*64),('b'*40,'c'*64,'bad','owner-plan-ref','d'*64),('b'*40,'c'*64,'e'*64,'owner-plan-ref','f'*64)]:
   with self.assertRaises(ValueError):parse('recovery',event(command('recovery','recovery',extra)),ctx(),PIN)
 def test_diagnostic_prior_sha(self):
  extra=('b'*40,'c'*64,'e'*64,'owner-plan-fixture','d'*64,'f'*40)
  self.assertEqual(parse('recovery',event(command('recovery','diagnose',extra)),ctx(),PIN)['prior_plan_infra_sha'],'f'*40)
  self.assertEqual(parse('recovery',event(command('recovery','storage',extra)),ctx(),PIN)['operation'],'storage')
  with self.assertRaises(ValueError):parse('recovery',event(command('recovery','diagnose',extra[:-1]+('bad',))),ctx(),PIN)
 def test_existing_review_exact_owner_command(self):
  self.assertEqual(parse('recovery',event(command('recovery','existing')),ctx(),PIN)['operation'],'existing')
  with self.assertRaises(ValueError):parse('recovery',event(command('recovery','existing',('unexpected',))),ctx(),PIN)
 def test_resume_only_exact_original_approval(self):
  extra=('b'*40,'c'*64,'e'*64,'owner-plan-fixture','d'*64,'3f464a0813960cf81b303394da4087e12a4cdcd8','casher-20261225-owner-approved-one-new-backup')
  self.assertEqual(parse('recovery',event(command('recovery','resume',extra)),ctx(),PIN)['operation'],'resume')
  with self.assertRaises(ValueError):parse('recovery',event(command('recovery','resume',extra[:-1]+('other-approval',))),ctx(),PIN)
 def test_startup_diagnostic_has_no_candidate_or_backup_inputs(self):
  self.assertEqual(parse('recovery',event(command('recovery','startup')),ctx(),PIN)['operation'],'startup')
  with self.assertRaises(ValueError):parse('recovery',event(command('recovery','startup',('extra',))),ctx(),PIN)
 def test_manual_dispatch_preserved_and_validated(self):
  c=ctx();c['event_name']='workflow_dispatch'
  e={'repository':{'full_name':REPO},'sender':{'login':OWNER},'inputs':{'operation':'plan','approved_infra_sha':SHA,'approval':PHRASES['plan'],'approval_ref':REF,'candidate_sha':'b'*40,'approved_manifest_digest':'c'*64,'approved_registry_manifest_digest':'d'*64}}
  self.assertEqual(parse('metadata',e,c,PIN)['operation'],'plan')
  e['inputs']['unexpected']='x'
  with self.assertRaises(ValueError):parse('metadata',e,c,PIN)
 def test_real_pin_and_workflow_secret_boundary(self):
  root=Path(__file__).resolve().parent.parent
  pin=json.loads((root/'docs/casher-registry-manifest.json').read_text())
  actual=event(command('metadata','plan',(pin['sourceSha'],pin['bundleManifestDigest'],pin['registryManifestDigest'])))
  self.assertEqual(parse('metadata',actual,ctx(),pin)['candidate_sha'],pin['sourceSha'])
  for family,conditional in [('metadata','provision'),('recovery','recovery')]:
   source=(root/f'.github/workflows/casher-{family}-operator.yml').read_text()
   auth,operation=source.split('  operation:\n    needs: authorize',1)
   self.assertNotIn('secrets.',auth)
   self.assertIn("github.event.issue.number == 114",auth)
   self.assertIn("github.event.comment.author_association == 'OWNER'",auth)
   self.assertIn("github.event.comment.user.login == 'tarek-saad-dev'",auth)
   self.assertIn("github.triggering_actor == 'tarek-saad-dev'",auth)
   self.assertIn("needs.authorize.outputs.operation == 'provision' && secrets.SQL_SERVER_PASSWORD" if family=='metadata' else "(needs.authorize.outputs.operation == 'recovery' || needs.authorize.outputs.operation == 'diagnose' || needs.authorize.outputs.operation == 'storage' || needs.authorize.outputs.operation == 'existing' || needs.authorize.outputs.operation == 'resume') && secrets.SQL_SERVER_PASSWORD",operation)
   self.assertNotIn('github.event.comment.body',operation)
   self.assertNotIn('inputs.',operation)
if __name__=='__main__':unittest.main()
