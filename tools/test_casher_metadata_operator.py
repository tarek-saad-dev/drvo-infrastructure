import tempfile,unittest,os,stat,subprocess
from pathlib import Path
from unittest.mock import patch
import casher_metadata_provision_operator as p
class Contract(unittest.TestCase):
 def test_plan_partial_or_bad_baseline_refuses(self):
  state=dict(objects=[],ledgerColumns=[],ledgerChecks=[],ledgerIndexes=[],receiptPresent=False)
  with self.assertRaises(ValueError):p.plan_digest(state,'a'*40,'b'*64)
  state['objects']=[dict(name='partial')]
  with self.assertRaises(ValueError):p.plan_digest(state,'a'*40,'b'*64)
 def test_provision_pending_promote_replay_and_reconcile(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);pending=root/'pending';active=root/'active'
   def protected(path,mode,*_):
    self.assertEqual(stat.S_IMODE(path.stat().st_mode),mode)
   with patch.multiple(p,ROOT=root,PENDING=pending,ACTIVE=active,protected=protected),patch.object(p,'reader'),patch.object(p,'query',side_effect=['1','CASHER_METADATA_PROVISIONED']):
    p.provision('fixture','fixture-only')
    self.assertFalse(pending.exists());self.assertTrue(active.exists());self.assertEqual(stat.S_IMODE(active.stat().st_mode),0o600)
    with self.assertRaises(ValueError):p.provision('fixture','fixture-only')
    os.link(active,pending);p.promote()
    self.assertFalse(pending.exists());self.assertTrue(active.exists())
    pending.write_text('unrelated');pending.chmod(0o600)
    with self.assertRaises(ValueError):p.promote()
 def test_workflow_only_fixed_main_owner_and_no_candidate_execution(self):
  root=Path(__file__).parent.parent; text=(root/'.github/workflows/casher-metadata-operator.yml').read_text()
  for required in ["github.ref == 'refs/heads/main'","github.actor == 'tarek-saad-dev'","github.triggering_actor == 'tarek-saad-dev'","needs.authorize.outputs.operation == 'provision' && secrets.SQL_SERVER_USER","needs.authorize.outputs.operation == 'provision' && secrets.SQL_SERVER_PASSWORD","StrictHostKeyChecking=yes",'dac0c9d5195bc7d57ef2a5caee8609aac74932e1','git -C "$temp" fetch --no-tags --depth=1 https://github.com/tarek-saad-dev/casher.git "$CANDIDATE_SHA"']:
   self.assertIn(required,text)
  self.assertIn('github.event.issue.number == 114',text)
  self.assertIn('"drvo-automation@$VPS_HOST" "admin export DRVO_OPERATION=$OPERATION; $remote"',text)
  self.assertNotIn('root@"$VPS_HOST"',text)
  self.assertIn('ssh -T -F /dev/null',text)
  for forbidden in ['pull_request:','pull_request_target:','  push:','npm install','git checkout']:
   self.assertNotIn(forbidden,text)
  for section in text.split('        run: |\n')[1:]:
   lines=[]
   for line in section.splitlines():
    if line and not line.startswith(' '*10):break
    lines.append(line[10:])
   subprocess.run(['bash','-n'],input='\n'.join(lines)+'\n',text=True,check=True)
  source=(root/'tools/casher_metadata_provision_operator.py').read_text().replace('GUARD_SQL=None','GUARD_SQL='+repr((root/'tools/casher_plan_metadata_guard.sql').read_text())).replace('STATE_SQL=None','STATE_SQL='+repr((root/'tools/casher_plan_metadata_state.sql').read_text()))
  compile(source,'fixture_metadata_operator','exec')
 def test_exact_candidate_registry_manifest_pin(self):
  import hashlib,json
  d=json.loads((Path(__file__).parent.parent/'docs/casher-registry-manifest.json').read_text())
  self.assertEqual(d['sourceSha'],'7e9cafc9a722f110390d77b521200c85b7e80e95')
  self.assertEqual(hashlib.sha256(json.dumps(d['manifest'],ensure_ascii=False,separators=(',',':')).encode()).hexdigest(),'039bd9b23e6f9a4d6f666400a1c80a432f7c004d30300087ed51387b410bcbaf')
  self.assertEqual(len(d['manifest']),45)
 def test_registry_exact_pending_and_aliases(self):
  import hashlib,json
  entries=[dict(migrationId=1,migrationKey='old',checksum='a'*64),dict(migrationId=53,migrationKey='casher-accounting-additive-v1',checksum='b'*64)]
  digest=hashlib.sha256(json.dumps(entries,separators=(',',':')).encode()).hexdigest()
  doc=dict(sourceSha='c'*40,manifest=entries,legacyChecksums={'old':['d'*64]})
  rows=[dict(MigrationId=1,MigrationKey='old',Checksum='d'*64)]
  proof=p.registry_evidence(doc,'c'*40,digest,rows)
  self.assertEqual(proof['pendingMigrationId'],53)
  for bad in [[],[dict(MigrationId=2,MigrationKey='old',Checksum='d'*64)],[dict(MigrationId=1,MigrationKey='old',Checksum='f'*64)]]:
   with self.assertRaises(ValueError):p.registry_evidence(doc,'c'*40,digest,bad)
 def test_generated_provision_sql_fixed_principal(self):
  sql=p.provisioning_sql('Casher!Aa9'+'a'*48)
  self.assertIn('GRANT VIEW DEFINITION TO [drvo_casher_metadata_reader]',sql)
  self.assertIn('GRANT SELECT ON OBJECT::[dbo].[DrvoSchemaMigration] ([MigrationId],[MigrationKey],[Checksum])',sql)
  self.assertEqual(sql.count('GRANT SELECT'),1)
  with self.assertRaises(ValueError):p.provisioning_sql("bad';DROP")
if __name__=='__main__':unittest.main()
