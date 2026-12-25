import json, unittest
import casher_product_scope_preflight as p
class TestPolicy(unittest.TestCase):
 def setUp(self):
  self.valid={k:True for k in p.BOOLEAN_KEYS}|{'mode':'off','readersRetained':False}
  self.tenant='a'*8+'-aaaa-aaaa-aaaa-'+'a'*12
 def test_scope_exact_only(self):
  actual=p.planned_changes(self.valid,self.tenant,'activate')
  self.assertEqual(json.loads(actual['PRODUCT_TARGET_RELEASE_SCOPES_JSON']),[{'tenantId':self.tenant,'branchId':i} for i in (1,3)])
  self.assertEqual(set(actual),set(p.PRODUCT_FLAGS+('CASHER_PRODUCT_TARGET_LEDGER_READ','PRODUCT_TARGET_RELEASE_SCOPES_JSON','PRODUCT_TARGET_RELEASE_MODE')))
 def test_other_tenant_blocks_activation(self):
  for key in ('canonicalScope','exclusiveScope','configScope','noConflicts','modeConsistent','exactRegistry','productSchema','prereqs'):
   with self.subTest(key=key),self.assertRaises(ValueError):p.planned_changes(self.valid|{key:False},self.tenant,'activate')
 def test_global_prereqs_never_written(self):
  actual=p.planned_changes(self.valid,self.tenant,'activate')
  self.assertNotIn('POS_SALE_IDEMPOTENCY_ENABLED',actual)
  self.assertNotIn('NEXT_PUBLIC_POS_SALE_IDEMPOTENCY_ENABLED',actual)
  self.assertNotIn('EMP_LEDGER_DUAL_WRITE_ENABLED',actual)
  self.assertNotIn('HISTORICAL_PRODUCT_PAYOUT_PREVIEW_ENABLED',actual)
 def test_pause_preserves_every_reader(self):
  before=self.valid|{'mode':'approved','readersRetained':True}
  self.assertEqual(p.planned_changes(before,self.tenant,'pause'),{'PRODUCT_TARGET_RELEASE_MODE':'paused'})
  for key in ('readersRetained','modeConsistent'):
   with self.assertRaises(ValueError):p.planned_changes(before|{key:False},self.tenant,'pause')
  with self.assertRaises(ValueError):p.planned_changes(self.valid,self.tenant,'pause')
 def test_reactivate_only_if_readers_retained(self):
  with self.assertRaises(ValueError):p.planned_changes(self.valid|{'mode':'paused'},self.tenant,'activate')
  self.assertEqual(p.planned_changes(self.valid|{'mode':'paused','readersRetained':True},self.tenant,'activate')['PRODUCT_TARGET_RELEASE_MODE'],'approved')
 def test_no_scope_or_secret_disclosure(self):
  result=p.policy(self.valid)
  self.assertNotIn(self.tenant,json.dumps(result))
  with self.assertRaises(ValueError):p.policy(self.valid|{'private':self.tenant})
 def test_approval_exact(self):
  sha='a'*40
  c=dict(repo=p.REPO,ref='refs/heads/main',actor=p.OWNER,trigger=p.OWNER,event='issue_comment',attempt='1',sha=sha)
  e=dict(repository=dict(full_name=p.REPO),sender=dict(login=p.OWNER),action='created',issue=dict(number=114,state='open',user=dict(login=p.OWNER)),comment=dict(id=1,author_association='OWNER',user=dict(login=p.OWNER),body=p.PREFIX+sha))
  p.approve(e,c)
  for key,value in [('actor','other'),('trigger','other'),('attempt','2'),('sha','b'*40),('event','pull_request')]:
   with self.assertRaises(ValueError):p.approve(e,c|{key:value})
  for body in (p.PREFIX+sha+' extra',p.PREFIX+'b'*40):
   with self.assertRaises(ValueError):p.approve(e|{'comment':e['comment']|{'body':body}},c)
if __name__=='__main__':unittest.main()
