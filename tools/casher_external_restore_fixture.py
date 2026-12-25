"""Synthetic-only loopback framed peer + real isolated SQL restore."""
import hashlib,os,sys,tempfile
from pathlib import Path
import casher_external_restore as x
from casher_external_restore_request import PRIOR,ORIGINAL
ARGS=('approved-fixture','a'*40,'b'*40,'c'*64,'d'*64,'fixture-plan','e'*64,PRIOR,ORIGINAL)
if os.environ.get('GITHUB_ACTIONS')!='true' or os.environ.get('RUNNER_ENVIRONMENT')!='github-hosted':raise SystemExit(1)
if len(sys.argv)!=3:raise SystemExit(1)
path=Path(sys.argv[2])
if sys.argv[1]=='peer':
 inp=sys.stdin.buffer;out=sys.stdout.buffer
 x.send(out,x.PREFLIGHT)
 assert x.line(inp)==b'fixture_login' and x.line(inp)==b'fixture_password'
 h=dict(**x.validate_binding(ARGS),nonce='f'*64,backupId='casher-accounting-'+'1'*32+'.bak',backupSha256=x.r.digest(path),backupBytes=path.stat().st_size,allocation=1024**3,sourceEngineMajor=17,registeredRowsDigest='2'*64)
 x.send(out,h);assert x.receive(inp)=={'nonce':h['nonce'],'receiveApproved':True}
 with path.open('rb') as f:
  for chunk in iter(lambda:f.read(1024*1024),b''):out.write(chunk)
 out.flush()
 proof=x.receive(inp);receipt=x.make_receipt(h,proof,x.validate_binding(ARGS))
 assert receipt['restoreVerified'] and receipt['integrityVerified'] and receipt['runnerCleanupVerified']
 x.send(out,dict(backupReference=h['backupId']+':sha256:'+h['backupSha256'],restoreVerifiedReference='sha256:'+hashlib.sha256(b'fixture-only').hexdigest()))
elif sys.argv[1]=='fixture':
 with tempfile.TemporaryDirectory() as d:
  root=Path(d);res=x.local(ARGS,[sys.executable,'-B',__file__,'peer',str(path)],'fixture_login','fixture_password',root)
  assert not (root/'retained.bak').exists() and res['restoreVerifiedReference'].startswith('sha256:')
 print('EXTERNAL_RESTORE_SYNTHETIC_STREAM_CHECKSUM_DBCC_CLEANUP=PASS')
else:raise SystemExit(1)
