import os, pathlib, tempfile, unittest, sys, subprocess
from unittest.mock import patch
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
 def test_reviewed_release_proof_requires_real_matching_metadata(self):
  h='c'*40;release='b'*40;qa='d'*40;tree='e'*40
  pin=dict(releaseSha=release,hardeningPr=824,hardeningHead=h,hardeningMergeSha=release,qaHead=qa,qaRun=1234,qaWorkflow='.github/workflows/qa.yml',qaJob='signed',qaFiles=['qa.sh'])
  self.assertEqual(r.validate_pin(pin,release,1234),pin)
  responses={
    '/git/ref/heads/main':{'object':{'sha':release}},
    '/pulls/824':{'merged':True,'merge_commit_sha':release,'head':{'sha':h,'repo':{'full_name':r.CASHER}},'base':{'ref':'main'}},
    '/actions/runs/1234':{'id':1234,'head_repository':{'full_name':r.CASHER},'head_sha':qa,'path':pin['qaWorkflow'],'status':'completed','conclusion':'success','event':'push','run_attempt':1},
    '/actions/runs/1234/jobs?per_page=100':{'jobs':[{'name':'signed','conclusion':'success'}]},
    '/compare/'+h+'...'+qa:{'status':'ahead','behind_by':0,'files':[{'filename':'qa.sh'}]},
    '/git/commits/'+h:{'tree':{'sha':tree}},'/git/commits/'+release:{'tree':{'sha':tree}},
    '/actions/workflows/deploy-vps.yml/runs?branch=main&per_page=30':{'workflow_runs':[{'head_branch':'main','head_sha':release,'status':'completed','conclusion':'success','path':'.github/workflows/deploy-vps.yml'}]}}
  def query(path,token=None):return responses[path]
  with patch.object(r,'api',side_effect=query):
   r.verify_release(pin,'fixture-token')
   for path,bad in [('/git/ref/heads/main',{'object':{'sha':'f'*40}}),('/git/commits/'+release,{'tree':{'sha':'f'*40}}),('/actions/runs/1234',responses['/actions/runs/1234']|{'conclusion':'failure'}),('/compare/'+h+'...'+qa,{'status':'ahead','behind_by':0,'files':[{'filename':'src/production.ts'}]}),('/actions/workflows/deploy-vps.yml/runs?branch=main&per_page=30',{'workflow_runs':[{'head_branch':'main','head_sha':release,'status':'in_progress'}]})]:
    old=responses[path];responses[path]=bad
    with self.subTest(path=path),self.assertRaises(ValueError):r.verify_release(pin,'fixture-token')
    responses[path]=old
   # A failed doc-receipt deploy still allows safe pause, never fresh activation.
   receipt='f'*40;failed={'head_branch':'main','head_sha':receipt,'status':'completed','conclusion':'failure','path':'.github/workflows/deploy-vps.yml'}
   responses['/git/ref/heads/main']={'object':{'sha':receipt}}
   docpath='docs/accounting/product-release-rollout-receipt.md'
   responses['/compare/'+release+'...'+receipt]={'status':'ahead','behind_by':0,'files':[{'filename':docpath,'status':'added'}]}
   dep='/actions/workflows/deploy-vps.yml/runs?branch=main&per_page=30'
   responses[dep]['workflow_runs'].insert(0,failed)
   receipt_pin=pin|{'releaseSha':receipt}
   r.verify_release(receipt_pin,'fixture-token','pause')
   with self.assertRaises(ValueError):r.verify_release(receipt_pin,'fixture-token','activate')
   responses['/compare/'+release+'...'+receipt]['files'].append({'filename':'src/runtime.ts','status':'modified'})
   with self.assertRaises(ValueError):r.verify_release(receipt_pin,'fixture-token','pause')
 def test_hash_bound_pause_only(self):
  p=dict(hardeningMergeSha='c'*40,qaRun=1234,releaseSha='b'*40)
  raw=b'KEEP=1\n'+b''.join(k.encode()+b'='+v.encode()+b'\n' for k,v in r.changes(self.e,self.tenant,'activate',True).items())
  receipt=r.stage_receipt(p,raw,'approved',1234)
  paused=r.fallback_pause_bytes(raw,receipt,p)
  self.assertEqual(paused,raw.replace(b'MODE=approved',b'MODE=paused'))
  with self.assertRaises(ValueError):r.fallback_pause_bytes(raw+b'OTHER=2\n',receipt,p)
  with self.assertRaises(ValueError):r.fallback_pause_bytes(raw,receipt,p|{'qaRun':1235})
  raw2=raw+b'PRODUCT_TARGET_RELEASE_MODE=approved\n'
  with self.assertRaises(ValueError):r.stage_receipt(p,raw2,'approved',1234)
  self.assertEqual(r.product_digest(raw),r.product_digest(raw+b'UNRELATED=changed\n'))
  self.assertNotEqual(r.product_digest(raw),r.product_digest(paused))
 def test_verify_requires_current_exact_head_build_and_health(self):
  from types import SimpleNamespace
  release='b'*40;old='c'*40
  with tempfile.TemporaryDirectory() as td:
   app=pathlib.Path(td);(app/'.git').mkdir();(app/'.next').mkdir();(app/'.next/BUILD_ID').write_text('fixture')
   calls=[]
   def shell(args,input=None,timeout=45):
    return ((release+'\n').encode() if args[1:] == ['rev-parse','HEAD'] else b'')
   def process(args,**kwargs):
    calls.append(args)
    return SimpleNamespace(returncode=0,stdout='200' if args[0].endswith('curl') else 'casher' if 'User' in args else '')
   with patch.object(r,'APP',app),patch.object(r.os,'geteuid',return_value=0),patch.object(r,'as_app',side_effect=shell),patch.object(r.subprocess,'run',side_effect=process):
    r.runtime_ready(release,'verify',old)
    self.assertTrue(any('is-active' in a for a in calls))
    self.assertTrue(any('http://127.0.0.1:3000/api/health/ready' in a for a in calls))
    def down(args,**kwargs):
     if 'http://127.0.0.1:3000/api/health/ready' in args:return SimpleNamespace(returncode=0,stdout='503')
     return process(args,**kwargs)
    with patch.object(r.subprocess,'run',side_effect=down),self.assertRaises(ValueError):r.runtime_ready(release,'verify',old)
    with patch.object(r,'as_app',return_value=(old+'\n').encode()),self.assertRaises(ValueError):r.runtime_ready(release,'verify',old)
    (app/'.next/BUILD_ID').unlink()
    with self.assertRaises(ValueError):r.runtime_ready(release,'verify',old)
 def test_transport_timeout_before_marker_is_only_retryable_failure(self):
  fake=[sys.executable,'-c',"import sys;sys.stderr.write('ssh: connect to host private.invalid port 22: Connection timed out\\n');sys.exit(255)"]
  with self.assertRaises(r.PreflightConnectTimeout):r.transport(fake)
  bad=[sys.executable,'-c',"import sys;sys.stderr.write('Permission denied\\n');sys.exit(255)"]
  with self.assertRaises(ValueError) as e:r.transport(bad)
  self.assertNotIsInstance(e.exception,r.PreflightConnectTimeout)
  # Remote marker, then ACK, then failure: never retry even if stderr claims timeout.
  after=[sys.executable,'-c',"import sys;print('CASHER_PRODUCT_CONFIG_REMOTE_READY_NO_MUTATION',flush=True);assert sys.stdin.readline()=='CASHER_PRODUCT_CONFIG_ACK_FIXED_OPERATION\\n';sys.stderr.write('ssh: connect to host private.invalid port 22: Connection timed out\\n');sys.exit(255)"]
  out=r.transport(after);self.assertEqual(out.returncode,255)
  with patch.object(r,'transport',return_value=out) as p:r.run_session(after);self.assertEqual(p.call_count,1)
  with patch.object(r,'transport',side_effect=[r.PreflightConnectTimeout(),out]) as p:r.run_session(fake);self.assertEqual(p.call_count,2)
  with patch.object(r,'transport',side_effect=r.PreflightConnectTimeout()) as p:
   with self.assertRaises(r.PreflightConnectTimeout):r.run_session(fake)
   self.assertEqual(p.call_count,2)
 def test_same_session_handshake_ack_and_fixed_output(self):
  peer=[sys.executable,'-c',"import sys;print('CASHER_PRODUCT_CONFIG_REMOTE_READY_NO_MUTATION',flush=True);assert sys.stdin.readline()=='CASHER_PRODUCT_CONFIG_ACK_FIXED_OPERATION\\n';print('private forbidden line');print('CASHER_PRODUCT_CONFIG_STAGE=VPS-RUNTIME_CHECKOUT_VERIFIED');print('{}')"]
  out=r.transport(peer);self.assertEqual(out.returncode,0)
  self.assertEqual(out.stdout,'CASHER_PRODUCT_CONFIG_STAGE=VPS-RUNTIME_CHECKOUT_VERIFIED\n{}')
if __name__=='__main__': unittest.main()




