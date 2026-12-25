import json,sys,unittest
from pathlib import Path
from unittest.mock import patch
import casher_retained_media_request as owner
import casher_retained_media_verify as media

class FixedMedia(unittest.TestCase):
 def test_exact_sql(self):
  p=Path('/var/opt/mssql/backup/drvo-casher-private/casher-accounting-'+'a'*32+'.bak')
  self.assertEqual(media.media_sql(p),"RESTORE VERIFYONLY FROM DISK=N'"+str(p)+"' WITH CHECKSUM;")
  for p in [Path('/tmp/other.bak'),Path('/tmp/drvo-casher-private/casher-accounting-'+'a'*32+".bak';DROP")]:
   with self.assertRaises(ValueError):media.media_sql(p)
 def test_owner_gate(self):
  source='a'*40;manifest='b'*64;registry='c'*64;infra='d'*40;plan='e'*64
  context=dict(repository=owner.REPO,ref='refs/heads/main',actor=owner.OWNER,trigger=owner.OWNER,attempt='1',event='issue_comment',sha=infra)
  pin=dict(sourceSha=source,bundleManifestDigest=manifest,registryManifestDigest=registry)
  event=dict(repository=dict(full_name=owner.REPO),sender=dict(login=owner.OWNER),action='created',issue=dict(number=114,state='open',user=dict(login=owner.OWNER)),comment=dict(user=dict(login=owner.OWNER),author_association='OWNER',id=42,body=' | '.join([owner.PREFIX,owner.PHRASE,infra,'fixture-approval',source,manifest,plan,'fixture-plan-ref',registry,owner.PRIOR,owner.ORIGINAL])))
  self.assertEqual(owner.parse(event,context,pin)['source'],source)
  for change in [dict(actor='other'),dict(attempt='2'),dict(ref='refs/heads/other'),dict(sha='f'*40)]:
   with self.assertRaises(ValueError):owner.parse(event,dict(context,**change),pin)
  for body in [event['comment']['body']+'\n',event['comment']['body'].replace(owner.PHRASE,'BACKUP'),event['comment']['body'].replace(owner.ORIGINAL,'other-ref')]:
   ev=json.loads(json.dumps(event));ev['comment']['body']=body
   with self.assertRaises(ValueError):owner.parse(ev,context,pin)
 def test_no_backup_restore_or_receipt_call(self):
  p=Path('/var/opt/mssql/backup/drvo-casher-private/casher-accounting-'+'a'*32+'.bak')
  calls=[]
  def sql(login,pw,db,statement):
   calls.append(statement);return '1'
  with patch.object(media.os,'geteuid',return_value=0),patch.object(media.sys,'stdin',__import__('io').StringIO('fixture\npassword\n')),patch.object(media.recovery,'check_binding'),patch.object(media.recovery,'protected'),patch.object(media.recovery,'verify_plan_receipt'),patch.object(media.recovery,'source_metadata',return_value=(17,Path('/tmp'),10)),patch.object(Path,'resolve',lambda self:self),patch.object(Path,'is_dir',return_value=True),patch.object(media.recovery,'sql_service_identity',return_value=(1001,0)),patch.object(media.recovery,'private_storage',return_value=p.parent),patch.object(media.recovery,'verify_private_sql'),patch.object(media.recovery,'retained_identity',return_value=(p,Path('/unused-receipt'),1)),patch.object(media.recovery,'retained_history_sql',return_value='SELECT COUNT(*) FROM fixture'),patch.object(media.recovery,'digest',return_value='a'*64),patch.object(media.recovery,'sql_local',side_effect=sql),patch.object(media.recovery,'fixed_backup_sql',side_effect=AssertionError('backup forbidden')),patch.object(media.recovery,'restore_isolated',side_effect=AssertionError('restore forbidden')):
   media.verify('fixture-approval','a'*40,'b'*40,'c'*64,'d'*64,'fixture-plan','e'*64,media.PRIOR,media.ORIGINAL)
  self.assertEqual(calls,['SELECT COUNT(*) FROM fixture',media.media_sql(p)])
if __name__=='__main__':unittest.main()
