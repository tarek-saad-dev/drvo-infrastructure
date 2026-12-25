import io,json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import casher_external_restore as x
import casher_external_restore_request as a
ARGS=('approved-fixture','a'*40,'b'*40,'c'*64,'d'*64,'fixture-plan','e'*64,a.PRIOR,a.ORIGINAL)
def header():
 import hashlib
 return dict(**x.validate_binding(ARGS),nonce='f'*64,backupId='casher-accounting-'+'1'*32+'.bak',backupSha256=hashlib.sha256(b'abc').hexdigest(),backupBytes=3,allocation=1024**3,sourceEngineMajor=17,registeredRowsDigest='2'*64)
class ExternalRestore(unittest.TestCase):
 def test_framing_hash_and_truncation(self):
  h=header();x.header_ok(h,x.validate_binding(ARGS))
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp)/'backup';x.stream_to_file(io.BytesIO(b'abc'),p,3,h['backupSha256']);self.assertEqual(p.read_bytes(),b'abc')
   with self.assertRaises(ValueError):x.stream_to_file(io.BytesIO(b'ab'),Path(tmp)/'short',3,h['backupSha256'])
   with self.assertRaises(ValueError):x.stream_to_file(io.BytesIO(b'bad'),Path(tmp)/'wrong',3,h['backupSha256'])
  with self.assertRaises(ValueError):x.receive(io.BytesIO(b'x'*9000+b'\n'))
 def test_retained_fd_rejects_symlink_replacement_and_mutation(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'protected';p.write_bytes(b'abc');p.chmod(0o600)
   prior=p.lstat()
   with x.open_retained(p,prior,os.getuid(),os.getgid()) as fd:
    self.assertEqual(fd.read(),b'abc')
    p.write_bytes(b'bad')
    with self.assertRaises(ValueError):x.verify_media_identity(p,fd.fileno(),prior,os.getuid(),os.getgid())
   p.unlink();q=Path(d)/'other';q.write_bytes(b'different');q.chmod(0o600);p.symlink_to(q)
   with self.assertRaises(OSError):
    with x.open_retained(p,prior,os.getuid(),os.getgid()):pass
   p.unlink();p.write_bytes(b'abc');p.chmod(0o600)
   with self.assertRaises(ValueError):
    with x.open_retained(p,prior,os.getuid(),os.getgid()):pass
 def test_proof_binding_and_cleanup(self):
  h=header();proof=dict(nonce=h['nonce'],backupSha256=h['backupSha256'],restoreDatabase=x.r.RECOVERY_DB,restoreEngineMajor=17,restoreEngineImage=x.r.IMAGE,restoreEngineVersion='17.0.5075.4',copyOnly=True,checksumVerified=True,restoreVerified=True,integrityVerified=True,runnerCleanupVerified=True)
  receipt=x.make_receipt(h,proof,x.validate_binding(ARGS))
  self.assertEqual(receipt['approvalRef'],a.ORIGINAL);self.assertEqual(receipt['infraSha'],a.PRIOR)
  self.assertEqual(receipt['restoreExecutionEnvironment'],'github-hosted-ephemeral')
  for key,value in [('nonce','bad'),('backupSha256','bad'),('runnerCleanupVerified',False),('integrityVerified',False),('restoreEngineMajor',16)]:
   with self.assertRaises(ValueError):x.proof_ok(dict(proof,**{key:value}),h)
  with self.assertRaises(ValueError):x.header_ok(dict(h,allocation=x.r.MAX_BYTES+1),x.validate_binding(ARGS))
 def test_owner_gate_requires_explicit_transfer_phrase(self):
  pin=dict(sourceSha='b'*40,bundleManifestDigest='c'*64,registryManifestDigest='e'*64)
  event=dict(repository={'full_name':a.REPO},sender={'login':a.OWNER},action='created',issue={'number':a.ISSUE,'state':'open','user':{'login':a.OWNER}},comment={'id':1,'author_association':'OWNER','user':{'login':a.OWNER},'body':' | '.join([a.PREFIX,a.PHRASE,ARGS[1],ARGS[0],*ARGS[2:]])})
  ctx=dict(repository=a.REPO,ref='refs/heads/main',actor=a.OWNER,trigger=a.OWNER,attempt='1',event='issue_comment',sha=ARGS[1])
  self.assertEqual(a.parse(event,ctx,pin)['approval'],a.PHRASE)
  with self.assertRaises(ValueError):a.parse(event,dict(ctx,actor='someone-else'),pin)
  with self.assertRaises(ValueError):a.parse(event,dict(ctx,attempt='2'),pin)
  event['comment']['body']=event['comment']['body'].replace(a.PHRASE,'APPROVE CASHER RETAINED BACKUP VERIFYONLY')
  with self.assertRaises(ValueError):a.parse(event,ctx,pin)
if __name__=='__main__':unittest.main()
