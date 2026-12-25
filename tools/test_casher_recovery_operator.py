import tempfile, unittest,json,datetime
from unittest.mock import patch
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
  r.check_binding('a'*40,'b'*40,'c'*64,'d'*64,'fixture-plan-ref','e'*64)
  for args in [('a'*39,'b'*40,'c'*64,'d'*64,'fixture-plan-ref','e'*64),('a'*40,'b'*40,'c'*64,'bad','fixture-plan-ref','e'*64),('a'*40,'b'*40,'c'*64,'d'*64,'bad;command','e'*64)]:
   with self.assertRaises(ValueError):r.check_binding(*args)
 def test_actual_plan_receipt_binding(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);a,b,c,e='a'*40,'b'*40,'c'*64,'d'*64
   proof=dict(status='ready-to-apply',database='last132',infraSha=a,accountingSourceSha=b,accountingManifestDigest=c,accountingPlanDigest=e,planApprovalRef='fixture-plan-ref',registryManifestDigest='e'*64,registeredRowsDigest='f'*64,pendingMigrationId=53,pendingMigrationKey='casher-accounting-additive-v1',verifiedAtUtc=datetime.datetime.now(datetime.timezone.utc).isoformat())
   receipt=root/('plan-'+b+'-'+c+'-'+e+'.json');receipt.write_text(json.dumps(proof))
   with patch.object(r,'ROOT',root),patch.object(r,'protected'):
    r.verify_plan_receipt(a,b,c,e,'fixture-plan-ref','e'*64)
    with self.assertRaises(ValueError):r.verify_plan_receipt(a,b,c,e,'different-plan-ref','e'*64)
    proof['verifiedAtUtc']='2020-01-01T00:00:00+00:00';receipt.write_text(json.dumps(proof))
    with self.assertRaises(ValueError):r.verify_plan_receipt(a,b,c,e,'fixture-plan-ref','e'*64)
 def test_prior_unverified_backup_and_intent_block(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);folder=root/'backups';folder.mkdir()
   with patch.object(r,'ROOT',root):
    intent=r.check_prior_backup(folder,'a'*40,'b'*64)
    (folder/('casher-accounting-'+'c'*32+'.bak')).write_bytes(b'partial')
    with self.assertRaises(ValueError):r.check_prior_backup(folder,'a'*40,'b'*64)
    (folder/('casher-accounting-'+'c'*32+'.bak')).unlink();intent.write_text('{}')
    with self.assertRaises(ValueError):r.check_prior_backup(folder,'a'*40,'b'*64)
 def test_typed_recovery_metadata_and_fallback(self):
  from unittest.mock import Mock
  q=Mock(side_effect=['17','123456','CASHER_PATH_UNAVAILABLE','1'])
  major,path,size=r.source_metadata(q)
  self.assertEqual((major,str(path),size),(17,'/var/opt/mssql/backup',123456))
  self.assertIn("sys.dm_os_file_exists(N'/var/opt/mssql/backup')",q.call_args.args[0])
  for values in [('17','123','NULL','1'),('17','123','/valid\n/other','1'),('17','123','','1'),('17','123','/a/../b','1'),('17','123','CASHER_PATH_UNAVAILABLE','0'),('17','0','/valid','1'),('17','999999999999999','/valid','1'),('17\n18','123','/valid','1')]:
   with self.assertRaises(ValueError):r.source_metadata(Mock(side_effect=values))
 def test_diagnostic_allocation_bucket_and_cap_unchanged(self):
  from unittest.mock import Mock
  from contextlib import redirect_stdout
  import io
  size=r.MAX_BYTES+1
  with self.assertRaises(ValueError):r.source_metadata(Mock(side_effect=['17',str(size)]))
  out=io.StringIO()
  with redirect_stdout(out):
   result=r.source_metadata(Mock(side_effect=['17',str(size),'/var/opt/mssql/backup','1']),True,Mock(side_effect=['12345','6789']))
  self.assertEqual(result[2],size)
  self.assertIn('CASHER_SOURCE_ALLOCATION_CAP=EXCEEDED',out.getvalue())
  self.assertIn('CASHER_SOURCE_USED_DATA_MIB_CEIL=1',out.getvalue())
  self.assertNotIn('/var/opt/',out.getvalue())
 def test_private_backup_child_and_unsafe_existing_refusal(self):
  import os,stat
  with tempfile.TemporaryDirectory() as d:
   parent=Path(d);parent.chmod(0o755)
   child=r.private_storage(parent,os.getuid(),os.getgid(),create=True)
   self.assertEqual(stat.S_IMODE(parent.stat().st_mode),0o755)
   self.assertEqual(stat.S_IMODE(child.stat().st_mode),0o700)
   self.assertEqual(r.private_storage(parent,os.getuid(),os.getgid()),child)
   child.chmod(0o755)
   with self.assertRaises(ValueError):r.private_storage(parent,os.getuid(),os.getgid(),create=True)
   self.assertEqual(stat.S_IMODE(child.stat().st_mode),0o755)
   parent.chmod(0o777)
   with self.assertRaises(ValueError):r.private_storage(parent,os.getuid(),os.getgid(),create=True)
 def test_staged_capacity_refuses_and_preserves_file(self):
  from unittest.mock import patch
  with tempfile.TemporaryDirectory() as d:
   backup=Path(d)/'retained.bak';backup.write_bytes(b'fixture')
   with patch.object(r.shutil,'disk_usage',return_value=type('Disk',(),{'free':1024})()):
    with self.assertRaises(ValueError):r.capacity(Path(d),2*1024**3)
   self.assertEqual(backup.read_bytes(),b'fixture')
 def test_live_coarse_capacity_stages_without_weakening_restore(self):
  from unittest.mock import patch
  from pathlib import Path
  mib=1024**2;allocation=14864*mib;root=Path('/synthetic')
  with patch.object(r.shutil,'disk_usage',return_value=type('Disk',(),{'free':25546*mib})()):
   r.staged_pre_backup_capacity(root,root,allocation)
   with self.assertRaises(ValueError):r.capacity(root,allocation*2+2*1024**3)
  with patch.object(r.shutil,'disk_usage',return_value=type('Disk',(),{'free':25034*mib})()):
   r.staged_post_backup_capacity(root,512*mib,allocation)
  with patch.object(r.shutil,'disk_usage',return_value=type('Disk',(),{'free':15546*mib})()):
   with self.assertRaises(ValueError):r.staged_post_backup_capacity(root,10000*mib,allocation)
  with patch.object(r.shutil,'disk_usage',return_value=type('Disk',(),{'free':16000*mib})()):
   with self.assertRaises(ValueError):r.staged_pre_backup_capacity(root,root,allocation)
 def test_resume_exact_retained_intent_and_duplicate_refusal(self):
  import os,json
  from unittest.mock import patch
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);child=root/'drvo-casher-private';child.mkdir()
   source='a'*40;plan='b'*64;approval='casher-20261225-owner-approved-one-new-backup'
   intent=root/('recovery-intent-'+source+'-'+plan+'.json')
   backup_id='casher-accounting-'+'c'*32+'.bak'
   intent.write_text(json.dumps(dict(approvalRef=approval,sourceSha=source,planDigest=plan,backupId=backup_id)))
   path=child/backup_id;path.write_bytes(b'retained');path.chmod(0o600)
   with patch.object(r,'ROOT',root),patch.object(r,'protected'):
    actual,out,age=r.retained_identity(child,source,plan,approval,os.getuid(),os.getgid())
    self.assertEqual(actual,path)
    sql=r.retained_history_sql(path,age);self.assertIn('msdb.dbo.backupset',sql);self.assertNotIn('BACKUP DATABASE',sql)
    with self.assertRaises(ValueError):r.retained_identity(child,source,plan,'wrong-approval',os.getuid(),os.getgid())
    out.write_text('{}')
    with self.assertRaises(ValueError):r.retained_identity(child,source,plan,approval,os.getuid(),os.getgid())
    self.assertEqual(path.read_bytes(),b'retained')
 def test_resume_code_never_calls_backup(self):
  import inspect
  source=inspect.getsource(r.resume_existing)
  self.assertNotIn('fixed_backup_sql',source)
  self.assertNotIn('BACKUP DATABASE',source)
  self.assertIn('restore_isolated',source)
 def test_startup_classification_static_no_raw(self):
  raw='private-path secret SQL process failed: Cannot allocate memory; illegal instruction; Permission denied'
  markers=r.classify_startup(raw)
  self.assertIn('MEMORY_LIMIT_OR_OOM',markers);self.assertIn('CPU_OR_ARCHITECTURE',markers);self.assertIn('DISK_OR_PERMISSION',markers)
  self.assertNotIn('private-path',str(markers));self.assertNotIn('secret',str(markers))
  self.assertEqual(r.classify_startup('unrecognized private content'),['UNCLASSIFIED'])
 def test_startup_probe_no_backup_attachment(self):
  import inspect
  source=inspect.getsource(r.startup_probe)
  self.assertNotIn('backup.stat',source);self.assertNotIn('docker cp',source);self.assertNotIn('restore_sql',source);self.assertNotIn('fixed_backup_sql',source)
  self.assertIn('create_engine',source);self.assertIn('wait_engine',source)
 def test_deep_startup_known_tokens_and_strict_fs_parse(self):
  raw="Error: 17113, Severity: 16, State: 1; Operating system error 13; /var/opt/mssql/data/master.mdf Permission denied; /sys/fs/cgroup permission denied; dmesg Operation not permitted; arbitrary private text"
  markers=r.classify_startup(raw)
  self.assertIn('SQL_DATA_DIRECTORY_ACCESS',markers)
  self.assertIn('CGROUP_MOUNT_ACCESS',markers)
  self.assertIn('CRASH_DUMP_SECONDARY_ACCESS',markers)
  self.assertEqual(r.startup_error_numbers(raw),[17113])
  self.assertEqual(r.startup_os_error_numbers(raw),[13])
  raw_fs='UID_GID=10001:0\nSQL_ROOT=10001:0:770:YES\nSQL_DATA=MISSING\nSQL_LOG=MISSING\nSQL_SECRETS=MISSING\nTMP=0:0:1777:YES\nCGROUP=0:0:755:NO\nSeccomp=2\nNoNewPrivs=0'
  self.assertEqual(r.parse_fs_probe(raw_fs)['SQL_ROOT'],'10001:0:770:YES')
  with self.assertRaises(ValueError):r.parse_fs_probe(raw_fs+'\nraw=/private')
  with self.assertRaises(ValueError):r.parse_fs_probe(raw_fs.replace('10001:0:770:YES','private'))
 def test_same_cu_alternate_image_fixed_and_isolated(self):
  self.assertEqual(r.IMAGE,'mcr.microsoft.com/mssql/server@sha256:f37f7e7a69b4a2b009a838d72cc4327a8a54352e241e9cc245db95c85d166e3f')
  with patch.object(r.os,'sched_getaffinity',return_value={5,7,9}),patch.object(r,'run',side_effect=['','5,7']) as command:
   self.assertEqual(r.create_engine('fixture','a'*32,'Fixture!Aa9'),'5,7')
   args=command.call_args_list[0].args[0]
   self.assertEqual(args[-1],r.IMAGE)
   for key,val in [('--network','none'),('--memory','4g'),('--cpus','2'),('--cpuset-cpus','5,7')]:self.assertEqual(args[args.index(key)+1],val)
   for flag in ['--privileged','--cap-add','--security-opt','--mount','-v']:self.assertNotIn(flag,args)
 def test_cpu_pair_scope_and_effective_verification(self):
  with patch.object(r.os,'sched_getaffinity',return_value={4}):
   with self.assertRaises(ValueError):r.cpu_pair()
  self.assertEqual(r.parse_cpu_pair('4-5'),(4,5))
  for raw in ['0-3','0','1,1','2,1','secret']:
   with self.assertRaises(ValueError):r.parse_cpu_pair(raw)
  with patch.object(r,'run',side_effect=['4,5','4-5']):r.verify_cpu_pair('fixture','4,5',True)
  with patch.object(r,'run',side_effect=['4,5','0-1']):
   with self.assertRaises(ValueError):r.verify_cpu_pair('fixture','4,5',True)
 def test_early_fatal_metadata_redaction(self):
  raw='  Reason: 0x00000007\n  Signal: SIGABRT\nAssertion failed processor topology\narbitrary secret'
  self.assertEqual(r.fatal_reason_codes(raw),['0x00000007'])
  self.assertIn('CPU_TOPOLOGY_ASSERT',r.classify_startup(raw))
  self.assertIn('SIGNAL_ABORT',r.classify_startup(raw))
  self.assertNotIn('secret',str(r.classify_startup(raw)))
 def test_digest(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'test';p.write_bytes(b'abc');self.assertEqual(r.digest(p),'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad')
if __name__=='__main__':unittest.main()
