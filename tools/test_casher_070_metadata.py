import importlib.util,json,pathlib,unittest
from unittest.mock import Mock,patch
ROOT=pathlib.Path(__file__).resolve().parent.parent
spec=importlib.util.spec_from_file_location('meta',ROOT/'tools/casher-070-metadata.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
SQL=(ROOT/'docs/casher-070-metadata/fixed-070-metadata.sql').read_text()
class Check(unittest.TestCase):
 def test_scope(self):
  ctx=dict(repo=m.REPO,ref='refs/heads/main',actor=m.OWNER,trigger=m.OWNER,event='issue_comment',attempt='1',sha='b'*40)
  event={'repository':{'full_name':m.REPO},'sender':{'login':m.OWNER},'action':'created','issue':{'number':114,'state':'open','user':{'login':m.OWNER}},'comment':{'author_association':'OWNER','user':{'login':m.OWNER},'id':1,'body':m.PREFIX+'b'*40+' | '+m.CANDIDATE+' | '+m.RELEASE+' | '+m.CHECKSUM}}
  m.authorize(event,ctx)
  for key,value in [('actor','other'),('trigger','other'),('attempt','2'),('ref','refs/heads/other')]:
   with self.assertRaises(ValueError):m.authorize(event,dict(ctx,**{key:value}))
  event['comment']['body']+=' | more'
  with self.assertRaises(ValueError):m.authorize(event,ctx)
 def test_fixed_catalog_sql(self):
  import re
  self.assertEqual(len(m.NAMES),101)
  guard=SQL.split('DECLARE @collisions int=',1)[1].split(';WITH required',1)[0]
  self.assertEqual(set(re.findall(r"N'([^']+)'",guard)),m.NAMES|{'dbo'})
  self.assertNotRegex(SQL,r'(?i)\b(?:FROM|JOIN)\s+dbo\.')
  self.assertNotRegex(SQL,r'(?im)^\s*(?:CREATE|ALTER|DROP|INSERT|UPDATE|DELETE|GRANT|REVOKE|EXEC)\b')
  self.assertIn("p.state=N'D'",SQL)
  self.assertIn("ISNULL(HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','VIEW DEFINITION'),0)<>1",SQL)
  self.assertIn("HAS_PERMS_BY_NAME(N'sys.objects',N'OBJECT',N'SELECT')",SQL)
  with self.assertRaises(ValueError):m.verify_ddl(b'fake',SQL)
 def test_projection(self):
  a={k:True for k in m.FLAGS};a['collisionCount']=0
  self.assertEqual(m.validate(json.dumps(a)),a)
  for bad in [dict(a,collisionCount=1),dict(a,collisionCount=True),dict(a,dependency='secret'),dict(a,completeVisibility=False),dict(a,databaseIdentityMatches=False)]:
   with self.assertRaises(ValueError):m.validate(json.dumps(bad))
  self.assertFalse(m.validate(json.dumps(dict(a,collisionCount=1,collisionFree=False)))['collisionFree'])
if __name__=='__main__':unittest.main()
