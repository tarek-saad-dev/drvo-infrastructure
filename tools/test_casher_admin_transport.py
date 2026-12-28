"""Run actual metadata/recovery remote shell gates with a fake SSH binary only."""
import os,subprocess,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent
SHA='a'*40
class AdminTransport(unittest.TestCase):
 def exercise(self,family,op,dbasecret):
  source=(ROOT/f'.github/workflows/casher-{family}-operator.yml').read_text()
  section=source.split('        run: |\n')[-1]
  shell='\n'.join(line[10:] for line in section.splitlines())+'\n'
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);bin=root/'bin';bin.mkdir();marker=root/'called'
   git=bin/'git';git.write_text('#!/bin/sh\ncase "$1" in rev-parse) printf "%s\\n" '+SHA+';; status) :;; *) exit 1;; esac\n');git.chmod(0o755)
   ssh=bin/'ssh';ssh.write_text("""#!/bin/sh
set -eu
all="$*"
case "$all" in *'-F /dev/null'*'StrictHostKeyChecking=yes'*'drvo-automation@fixture.invalid'*) :;; *) exit 61;; esac
case "$all" in *root@fixture.invalid*|*FixturePasswordOnly*) exit 62;; esac
for item in "$@"; do last="$item"; done
case "$last" in "admin export DRVO_OPERATION=$EXPECT_OPERATION; python3 -B -c "*) :;; *) exit 63;; esac
IFS= read -r login; IFS= read -r pw
if [ "$EXPECT_DBA" = yes ]; then
  [ "$login" = FixtureLoginOnly ] && [ "$pw" = FixturePasswordOnly ] || exit 64
else
  [ -z "$login" ] && [ -z "$pw" ] || exit 65
fi
printf called > "$MARKER"
""");ssh.chmod(0o755)
   env=dict(os.environ,PATH=str(bin)+':/usr/bin:/bin',OPERATION=op,APPROVED_SHA=SHA,GITHUB_SHA=SHA,APPROVAL_REF='owner-test-ref',VPS_HOST='fixture.invalid',VPS_SSH_KEY='fixture-key',VPS_KNOWN_HOSTS='fixture-known-hosts',DBA_LOGIN='FixtureLoginOnly' if dbasecret else '',DBA_PASSWORD='FixturePasswordOnly' if dbasecret else '',MARKER=str(marker),EXPECT_OPERATION=op,EXPECT_DBA='yes' if dbasecret else 'no',CANDIDATE_SHA='',MANIFEST='',REGISTRY_MANIFEST='',ACCOUNTING_MANIFEST_DIGEST='',ACCOUNTING_PLAN_DIGEST='',PLAN_APPROVAL_REF='',REGISTRY_MANIFEST_DIGEST='',PRIOR_PLAN_INFRA_SHA='')
   if op=='plan':env.update(CANDIDATE_SHA='b'*40,MANIFEST='c'*64,REGISTRY_MANIFEST='d'*64)
   if op=='prepare':env.update(APPROVAL='APPROVE CASHER RECOVERY PREPARE')
   if op=='recovery':env.update(APPROVAL='APPROVE CASHER LAST132 BACKUP AND ISOLATED RESTORE',CANDIDATE_SHA='b'*40,ACCOUNTING_MANIFEST_DIGEST='c'*64,ACCOUNTING_PLAN_DIGEST='e'*64,PLAN_APPROVAL_REF='owner-plan-test-ref',REGISTRY_MANIFEST_DIGEST='d'*64)
   r=subprocess.run(['bash','-s'],input=shell,text=True,cwd=ROOT,env=env,capture_output=True)
   self.assertEqual(r.returncode,0,r.stderr)
   self.assertTrue(marker.exists())
   self.assertNotIn('FixturePasswordOnly',r.stdout+r.stderr)
 def test_metadata_provision_reconcile_plan(self):
  for op,dbasecret in [('provision',True),('reconcile',False),('plan',False)]:self.exercise('metadata',op,dbasecret)
 def test_metadata_booking_catalog_no_dba(self):self.exercise('metadata','booking-cancel-check',False)
 def test_metadata_reschedule_catalog_no_dba(self):self.exercise('metadata','booking-reschedule-check',False)
 def test_metadata_reschedule_v2_catalog_no_dba(self):self.exercise('metadata','booking-reschedule-v2-check',False)
 def test_recovery_prepare_backup(self):
  for op,dbasecret in [('prepare',False),('recovery',True)]:self.exercise('recovery',op,dbasecret)
if __name__=='__main__':unittest.main()
