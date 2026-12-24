import unittest,tempfile,subprocess
from pathlib import Path
import casher_plan_operator as p
class Contract(unittest.TestCase):
 def test_manifest_sha_and_drift(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d)
   for path,_ in p.FILES:
    f=root/path; f.parent.mkdir(parents=True,exist_ok=True); f.write_text(path)
   subprocess.run(['git','init','-q',d],check=True)
   subprocess.run(['git','-C',d,'add','.'],check=True)
   subprocess.run(['git','-C',d,'-c','user.name=fixture','-c','user.email=fixture@example.invalid','commit','-qm','fixture'],check=True)
   sha=subprocess.check_output(['git','-C',d,'rev-parse','HEAD'],text=True).strip()
   digest=p.manifest(root,sha)
   self.assertEqual(p.verify_candidate(root,sha,digest),digest)
   with self.assertRaises(ValueError): p.verify_candidate(root,sha,'0'*64)
   (root/p.FILES[0][0]).write_text('changed')
   with self.assertRaises(ValueError): p.verify_candidate(root,sha,digest)
 def test_receipt_refuses_wrong_target_or_digest(self):
  import json
  plan={'status':'ready-to-apply','database':'last132','sourceSha':'a'*40,'manifestDigest':'b'*64,'planDigest':'c'*64}
  raw=json.dumps({'mode':'plan','plan':plan})
  self.assertEqual(p.receipt(raw,'a'*40,'b'*64)['planDigest'],'c'*64)
  for key,value in [('database','other'),('manifestDigest','d'*64),('status','blocked')]:
   with self.assertRaises(ValueError): p.receipt(json.dumps({'mode':'plan','plan':dict(plan,**{key:value})}),'a'*40,'b'*64)
if __name__=='__main__':unittest.main()
