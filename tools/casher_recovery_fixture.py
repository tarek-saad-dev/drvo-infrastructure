"""Hosted disposable harness: restore the fixture backup via actual adapter."""
import json,os,sys
from pathlib import Path
import casher_recovery_operator as r
if os.environ.get('GITHUB_ACTIONS')!='true' or os.environ.get('RUNNER_ENVIRONMENT')!='github-hosted' or len(sys.argv)!=4:raise SystemExit(1)
path=Path(sys.argv[1]);major=int(sys.argv[2])
r.startup_probe(live=False)
proof=r.restore_isolated(path,major,r.digest(path))
assert proof['restoreVerified'] and proof['integrityVerified']
assert proof['restoreEngineImage']==r.IMAGE, 'expected exact alternate image proof'
assert tuple(map(int,proof['restoreEngineVersion'].split('.'))) >= tuple(map(int,sys.argv[3].split('.'))), 'alternate engine build older than source'
print(json.dumps(dict(scope='fixture-only',sourceDatabase='last132',backupSha256=r.digest(path),**proof)))
