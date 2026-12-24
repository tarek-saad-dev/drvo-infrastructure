import tempfile,unittest,os,stat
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
 def test_generated_provision_sql_fixed_principal(self):
  sql=p.provisioning_sql('Casher!Aa9'+'a'*48)
  self.assertIn('GRANT VIEW DEFINITION TO [drvo_casher_metadata_reader]',sql)
  self.assertNotIn('GRANT SELECT',sql)
  with self.assertRaises(ValueError):p.provisioning_sql("bad';DROP")
if __name__=='__main__':unittest.main()
