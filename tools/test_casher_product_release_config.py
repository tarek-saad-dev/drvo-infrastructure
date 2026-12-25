import os, pathlib, tempfile, unittest
import casher_product_release_config as r
import casher_product_scope_preflight as p
class TestRelease(unittest.TestCase):
 def setUp(self):
  self.tenant='aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
  self.e={k:True for k in p.BOOLEAN_KEYS}|{'mode':'off','exclusiveScope':False,'readersRetained':False}
 def test_unreviewed_scope_refuses(self):
  with self.assertRaises(ValueError):r.changes(self.e,self.tenant,'activate',False)
 def test_scoped_activation_and_pause(self):
  a=r.changes(self.e,self.tenant,'activate',True)
  self.assertEqual(set(a),set(p.PRODUCT_FLAGS+('CASHER_PRODUCT_TARGET_LEDGER_READ','PRODUCT_TARGET_RELEASE_MODE','PRODUCT_TARGET_RELEASE_SCOPES_JSON')))
  self.assertEqual(a['PRODUCT_TARGET_RELEASE_MODE'],'approved')
  self.assertNotIn('POS_SALE_IDEMPOTENCY_ENABLED',a)
  self.assertEqual(r.changes(self.e|{'mode':'approved','readersRetained':True},self.tenant,'pause',True),{'PRODUCT_TARGET_RELEASE_MODE':'paused'})
 def test_prereq_and_reader_refuse(self):
  for key in ('canonicalScope','exactRegistry','productSchema','configScope','prereqs','noConflicts','modeConsistent'):
   with self.subTest(key=key),self.assertRaises(ValueError):r.changes(self.e|{key:False},self.tenant,'activate',True)
  with self.assertRaises(ValueError):r.changes(self.e|{'mode':'approved'},self.tenant,'pause',True)
 def test_preserve_bytes_and_idempotence(self):
  old=b'# note\r\nUNRELATED="a=b # still secret"\r\nPRODUCT_TARGET_RELEASE_MODE=off\r\n# keep comment\r\nLAST=unchanged'
  d={'PRODUCT_TARGET_RELEASE_MODE':'paused'}
  new=r.edit_config(old,d)
  self.assertEqual(new,old.replace(b'PRODUCT_TARGET_RELEASE_MODE=off',b'PRODUCT_TARGET_RELEASE_MODE=paused'))
  self.assertEqual(new,r.edit_config(new,d))
  self.assertTrue(r.edit_config(old,{'CASHER_PRODUCT_TARGET_LEDGER_READ':'1'}).endswith(b'\r\nCASHER_PRODUCT_TARGET_LEDGER_READ=1\r\n'))
 def test_duplicate_target_rejects(self):
  with self.assertRaises(ValueError):r.edit_config(b'PRODUCT_TARGET_RELEASE_MODE=off\nexport PRODUCT_TARGET_RELEASE_MODE=off\n',{'PRODUCT_TARGET_RELEASE_MODE':'paused'})
 def test_unknown_key_rejects(self):
  with self.assertRaises(ValueError):r.edit_config(b'KEEP=1\n',{'KEEP':'2'})
 def test_atomic_owner_and_symlink_guard(self):
  with tempfile.TemporaryDirectory() as td:
   app=pathlib.Path(td); f=app/'.env.local'; f.write_bytes(b'KEEP=1\nPRODUCT_TARGET_RELEASE_MODE=off\n');f.chmod(0o600)
   before=r.read_protected(f,os.getuid(),True)
   new=r.edit_config(before.bytes,{'PRODUCT_TARGET_RELEASE_MODE':'paused'})
   r.atomic_change(f,before,new,os.getuid())
   self.assertEqual(f.read_bytes(),new);self.assertEqual(f.stat().st_mode&0o777,0o600)
   self.assertEqual(f.stat().st_uid,os.getuid())
   self.assertEqual(list(app.iterdir()),[f])
   f.unlink(); target=app/'target';target.write_bytes(b'secret');target.chmod(0o600);f.symlink_to(target)
   with self.assertRaises((ValueError,OSError)):r.read_protected(f,os.getuid(),True)
 def test_atomic_change_stale_refuses(self):
  with tempfile.TemporaryDirectory() as td:
   f=pathlib.Path(td)/'.env.local'; f.write_bytes(b'KEEP=1\n');f.chmod(0o600)
   before=r.read_protected(f,os.getuid(),True); f.write_bytes(b'KEEP=2\n')
   with self.assertRaises(ValueError):r.atomic_change(f,before,b'KEEP=3\n',os.getuid())
   self.assertEqual(f.read_bytes(),b'KEEP=2\n')
 def test_exact_owner_comment(self):
  sha='a'*40; release='b'*40; qa='1234'
  c=dict(repo=p.REPO,ref='refs/heads/main',actor=p.OWNER,trigger=p.OWNER,event='issue_comment',attempt='1',sha=sha)
  cmd=r.PREFIX+'ACTIVATE CUT PRODUCTS | '+sha+' | '+release+' | '+qa
  e=dict(repository=dict(full_name=p.REPO),sender=dict(login=p.OWNER),action='created',issue=dict(number=114,state='open',user=dict(login=p.OWNER)),comment=dict(id=1,author_association='OWNER',user=dict(login=p.OWNER),body=cmd))
  self.assertEqual(r.request(e,c),('activate',release,1234))
  for field,val in [('actor','other'),('trigger','other'),('attempt','2'),('sha','c'*40)]:
   with self.assertRaises(ValueError):r.request(e,c|{field:val})
  with self.assertRaises(ValueError):r.request(e|{'comment':e['comment']|{'body':cmd+' extra'}},c)
 def test_release_pins_fail_closed(self):
  with self.assertRaises(ValueError):r.validate_pin({},'b'*40,1234)
if __name__=='__main__': unittest.main()
