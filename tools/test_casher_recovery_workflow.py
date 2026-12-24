"""Offline validation of private fixed workflow. No real SSH or credentials."""
import os,subprocess,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent
W=ROOT/'.github/workflows/casher-recovery-operator.yml'
SHA='a'*40
class WorkflowGate(unittest.TestCase):
 def setUp(self):
  self.text=W.read_text()
  self.shell='\n'.join(line[10:] for line in self.text.split('        run: |\n',1)[1].splitlines())+'\n'
 def test_trigger_scope(self):
  self.assertIn('workflow_dispatch:',self.text)
  self.assertIn('github.event.issue.number == 114',self.text)
  self.assertIn('"drvo-automation@$VPS_HOST" "admin export DRVO_OPERATION=$OPERATION; $remote"',self.text)
  self.assertNotIn('root@"$VPS_HOST"',self.text)
  self.assertIn('ssh -T -F /dev/null',self.text)
  for forbidden in ['pull_request:','pull_request_target:','  push:']:
   self.assertNotIn(forbidden,self.text)
  for gate in ["github.ref == 'refs/heads/main'","github.actor == 'tarek-saad-dev'","github.triggering_actor == 'tarek-saad-dev'","github.repository == 'tarek-saad-dev/drvo-infrastructure'","(needs.authorize.outputs.operation == 'recovery' || needs.authorize.outputs.operation == 'diagnose' || needs.authorize.outputs.operation == 'storage' || needs.authorize.outputs.operation == 'existing' || needs.authorize.outputs.operation == 'resume') && secrets.SQL_SERVER_USER","(needs.authorize.outputs.operation == 'recovery' || needs.authorize.outputs.operation == 'diagnose' || needs.authorize.outputs.operation == 'storage' || needs.authorize.outputs.operation == 'existing' || needs.authorize.outputs.operation == 'resume') && secrets.SQL_SERVER_PASSWORD","StrictHostKeyChecking=yes","base64 -w0 tools/casher_recovery_operator.py"]:
   self.assertIn(gate,self.text)
  subprocess.run(['bash','-n'],input=self.shell,text=True,check=True)
 def exercise(self,changes,success):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d);marker=p/'called';bin=p/'bin';bin.mkdir()
   git=bin/'git';git.write_text('#!/bin/sh\ncase "$1" in rev-parse) printf "%s\\n" '+SHA+';; status) :;; *) exit 1;; esac\n');git.chmod(0o755)
   ssh=bin/'ssh';ssh.write_text('#!/bin/sh\n'+"printf 'called' > \"$MARKER\"\n"+'IFS= read -r login; IFS= read -r pw; case "$EXPECT_OPERATION" in prepare) test -z "$login" && test -z "$pw";; recovery) test "$login" = fixture_reader && test "$pw" = Fixture-only-not-a-real-secret;; *) exit 1;; esac || exit 1\n'+'case "$*" in *StrictHostKeyChecking=yes*drvo-automation@fixture.invalid*admin\\ export\\ DRVO_OPERATION=*approved-casher-recovery*) :;; *) exit 1;; esac\n');ssh.chmod(0o755)
   env=dict(os.environ,PATH=str(bin)+':/usr/bin:/bin',OPERATION='prepare',APPROVED_SHA=SHA,GITHUB_SHA=SHA,APPROVAL='APPROVE CASHER RECOVERY PREPARE',APPROVAL_REF='fixture-approval',VPS_HOST='fixture.invalid',VPS_SSH_KEY='fixture',VPS_KNOWN_HOSTS='fixture',DBA_LOGIN='',DBA_PASSWORD='',MARKER=str(marker),EXPECT_OPERATION='prepare',CANDIDATE_SHA='',ACCOUNTING_MANIFEST_DIGEST='',ACCOUNTING_PLAN_DIGEST='',PLAN_APPROVAL_REF='',REGISTRY_MANIFEST_DIGEST='',PRIOR_PLAN_INFRA_SHA='')
   env.update(changes)
   r=subprocess.run(['bash','-s'],input=self.shell,text=True,cwd=ROOT,env=env,capture_output=True)
   self.assertEqual(r.returncode==0,success)
   self.assertEqual(marker.exists(),success)
 def test_preparation_and_recovery_fixed_approved_actions(self):
  self.exercise({},True)
  self.exercise(dict(OPERATION='recovery',EXPECT_OPERATION='recovery',APPROVAL='APPROVE CASHER LAST132 BACKUP AND ISOLATED RESTORE',DBA_LOGIN='fixture_reader',DBA_PASSWORD='Fixture-only-not-a-real-secret',CANDIDATE_SHA='b'*40,ACCOUNTING_MANIFEST_DIGEST='c'*64,ACCOUNTING_PLAN_DIGEST='d'*64,PLAN_APPROVAL_REF='fixture-plan-approval',REGISTRY_MANIFEST_DIGEST='e'*64),True)
 def test_rejects_wrong_sha_ref_phrase_or_mode_and_unexpected_prep_credential(self):
  for x in [dict(APPROVED_SHA='b'*40),dict(APPROVAL_REF='bad;command'),dict(APPROVAL='wrong'),dict(OPERATION='apply'),dict(DBA_LOGIN='unexpected'),dict(VPS_HOST='other;host'),dict(CANDIDATE_SHA='b'*40)]:
   self.exercise(x,False)
if __name__=='__main__':unittest.main()
