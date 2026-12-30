import unittest
from datetime import datetime, timezone, timedelta
import casher_historical_47302_config as m

class HistoricalConfig(unittest.TestCase):
 def setUp(self):
  self.expiry=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(timespec='milliseconds').replace('+00:00','Z')
  self.args={'op':'activate','release':'a'*40,'deploy':42,'preview':'b'*64,'review':'c'*64,'expiry':self.expiry,'approval':'Sentinel_review'}
 def test_exact_edit_preserves_unrelated(self):
  raw=b'DB_PASSWORD=fixture-only\r\nOTHER=1\r\n'
  out=m.edit_config(raw,self.args)
  self.assertTrue(out.startswith(raw))
  self.assertIn(b'HISTORICAL_DEDUCTION_47302_APPLY_ENABLED=true\r\n',out)
  self.assertIn(('HISTORICAL_DEDUCTION_47302_APPROVED_PREVIEW_SHA256='+'b'*64).encode(),out)
  paused=m.edit_config(out,{**self.args,'op':'pause'})
  self.assertEqual(paused,raw+b'HISTORICAL_DEDUCTION_47302_APPLY_ENABLED=false\r\n')
 def test_duplicate_malformed_and_unapproved_prior_are_rejected(self):
  key=b'HISTORICAL_DEDUCTION_47302_APPLY_ENABLED'
  for raw in (key+b'=false\n'+key+b'=false\n',key+b'=true\n',b'export '+key+b'=false\n',key+b'="false"\n'):
   with self.assertRaises(ValueError):m.edit_config(raw,self.args)
  with self.assertRaises(ValueError):m.edit_config(b'OTHER=1\n',{**self.args,'op':'pause'})
 def test_expiry_and_identity_validation(self):
  self.assertEqual(m.validate(self.args),self.args)
  for changes in ({'preview':'x'*64},{'expiry':'2020-01-01T00:00:00.000Z'},{'release':'HEAD'},{'approval':'fake;command'},{'extra':True}):
   with self.assertRaises(ValueError):m.validate({**self.args,**changes})
 def test_owner_exact_command(self):
  ctx=dict(repo=m.REPO,ref='refs/heads/main',actor=m.OWNER,trigger=m.OWNER,event='issue_comment',attempt='1',sha='d'*40)
  a=self.args
  body=m.PREFIX+' | '.join(['ACTIVATE APPROVED 47302',ctx['sha'],a['release'],str(a['deploy']),a['preview'],a['review'],a['expiry'],a['approval']])
  event=dict(repository={'full_name':m.REPO},sender={'login':m.OWNER},action='created',issue={'number':114,'state':'open','user':{'login':m.OWNER}},
   comment={'body':body,'id':1,'author_association':'OWNER','user':{'login':m.OWNER}})
  self.assertEqual(m.authorize(event,ctx),a)
  with self.assertRaises(ValueError):m.authorize(event,{**ctx,'actor':'someone-else'})
  with self.assertRaises(ValueError):m.authorize({**event,'comment':{**event['comment'],'body':body+' | unexpected'}},ctx)
 def test_release_requires_exact_merge_and_green_deploy(self):
  a=self.args;root='/repos/'+m.CASHER
  responses={root+'/commits/main':{'sha':a['release']},root+'/pulls/967':{'merged':True,'merge_commit_sha':a['release'],'head':{'sha':m.CORRECTION_HEAD,'repo':{'full_name':m.CASHER}},'base':{'ref':'main'}},
   root+'/actions/runs/42':{'head_sha':a['release'],'head_branch':'main','name':'Deploy Casher to VPS','status':'completed','conclusion':'success'},
   root+'/actions/runs/42/jobs':{'jobs':[{'name':'Deploy Production','conclusion':'success','steps':[{'name':k,'conclusion':'success'} for k in ('Deploy to VPS','Verify Production')]}]},
   root+'/actions/workflows/deploy-vps.yml/runs?branch=main&per_page=10':{'workflow_runs':[{'head_sha':a['release'],'status':'completed','conclusion':'success'}]}}
  m.verify_release(a,responses.__getitem__)
  responses[root+'/pulls/967']['head']['sha']='e'*40
  with self.assertRaises(ValueError):m.verify_release(a,responses.__getitem__)
