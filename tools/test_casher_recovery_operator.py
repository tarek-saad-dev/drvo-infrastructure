import tempfile, unittest
from pathlib import Path
import casher_recovery_operator as r
class RecoveryContract(unittest.TestCase):
 def test_fixed_source(self):
  self.assertIn('BACKUP DATABASE [last132]',r.fixed_backup_sql(Path('/secure/casher-accounting-'+'a'*32+'.bak')))
  for p in ['/other.bak','/secure/../casher-accounting-'+'a'*32+'.bak',"/bad';DROP/casher-accounting-"+'a'*32+'.bak']:
   with self.assertRaises(ValueError):r.fixed_backup_sql(Path(p))
 def test_restore_multiple_files_and_reject(self):
  src='data|/x|D|PRIMARY|32768|0|1\nlog|/x|L|NULL|32768|0|2\ndata2|/x|D|PRIMARY|32768|0|3'
  rows,total=r.parse_filelist(src);self.assertEqual(total,98304)
  sql=r.restore_sql(rows);self.assertIn('RESTORE DATABASE [casher_accounting_recovery]',sql);self.assertEqual(sql.count('MOVE '),3)
  for bad in [src.replace('data2','data'),src.replace('data2','data;DROP'),src.replace('|D|','|S|'),src.replace('32768','999999999999')]:
   with self.assertRaises(ValueError):r.parse_filelist(bad)
 def test_exact_plan_binding(self):
  r.check_binding('a'*40,'b'*40,'c'*64,'d'*64,'fixture-plan-ref')
  for args in [('a'*39,'b'*40,'c'*64,'d'*64,'fixture-plan-ref'),('a'*40,'b'*40,'c'*64,'bad','fixture-plan-ref'),('a'*40,'b'*40,'c'*64,'d'*64,'bad;command')]:
   with self.assertRaises(ValueError):r.check_binding(*args)
 def test_digest(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'test';p.write_bytes(b'abc');self.assertEqual(r.digest(p),'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad')
if __name__=='__main__':unittest.main()
