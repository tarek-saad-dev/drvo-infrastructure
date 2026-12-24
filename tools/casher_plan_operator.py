#!/usr/bin/env python3
"""Fixed PLAN launcher. Install only following separate operator approval.
No privileged credentials, provisioning, APPLY, backup or restore here."""
import hashlib,json,os,re,stat,subprocess,sys
from pathlib import Path
ROOT=Path('/var/lib/casher-plan/candidate')
PASSWORD=Path('/var/lib/casher-plan/reader.password')
LOGIN='drvo_casher_metadata_reader'
FILES=[('db/migrations/proposed-invoice-correction-event.sql','ddl'),('db/migrations/proposed-invoice-correction-replacement.sql','ddl'),('docs/product-target-draft/apply-product-target-earning.sql','ddl'),('db/migrations/proposed-product-target-ledger.sql','ddl'),('db/migrations/proposed-product-target-correction-link.sql','ddl'),('db/migrations/proposed-product-target-claim-rollover.sql','ddl'),('db/migrations/check-invoice-correction-readiness.sql','verify'),('db/migrations/check-product-target-readiness.sql','verify')]
def hexof(s,n): return isinstance(s,str) and re.fullmatch('[0-9a-f]{'+str(n)+'}',s) is not None
def hashbytes(b): return hashlib.sha256(b).hexdigest()
def manifest(root,sha):
 if not hexof(sha,40): raise ValueError('invalid SHA')
 rows=[]
 for path,kind in FILES:
  f=root/path
  if not f.is_file() or f.is_symlink(): raise ValueError('invalid bundle file')
  b=f.read_bytes(); b.decode('utf-8')
  rows.append(dict(path=path,kind=kind,sha256=hashbytes(b)))
 return hashbytes(json.dumps(dict(key='casher-accounting-additive-v1',sourceSha=sha,files=rows),separators=(',',':')).encode())
def git(root,*args):
 return subprocess.check_output(['/usr/bin/git','-C',str(root),*args],env={'PATH':'/usr/bin:/bin','GIT_CONFIG_NOSYSTEM':'1','GIT_CONFIG_GLOBAL':'/dev/null'},stderr=subprocess.DEVNULL,text=True).strip()
def verify_candidate(root,sha,digest):
 if not hexof(sha,40) or not hexof(digest,64) or git(root,'rev-parse','HEAD')!=sha or git(root,'status','--porcelain','--untracked-files=all'): raise ValueError('candidate identity or tree mismatch')
 if any((root/f).exists() or (root/f).is_symlink() for f in ['.env','.env.local']): raise ValueError('local app environment forbidden')
 actual=manifest(root,sha)
 if actual!=digest: raise ValueError('manifest digest mismatch')
 return actual
def receipt(raw,sha,digest):
 value=json.loads(raw); plan=value['plan']
 if value['mode']!='plan' or plan['status'] not in ('ready-to-apply','already-applied') or plan['database']!='last132' or plan['sourceSha']!=sha or plan['manifestDigest']!=digest or not hexof(plan['planDigest'],64): raise ValueError('invalid or blocked PLAN receipt')
 return {k:plan[k] for k in ['status','database','sourceSha','manifestDigest','planDigest']}
def run(sha,digest):
 if os.geteuid()==0: raise ValueError('root operator forbidden')
 verify_candidate(ROOT,sha,digest)
 st=PASSWORD.lstat()
 if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)!=0o600: raise ValueError('unprotected reader credential')
 secret=PASSWORD.read_text().rstrip('\n')
 if not secret or '\n' in secret or '\r' in secret: raise ValueError('invalid reader credential')
 env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','SQLCMDPASSWORD':secret}
 guard=Path(__file__).with_name('casher_plan_metadata_guard.sql').read_text()
 r=subprocess.run(['/opt/mssql-tools18/bin/sqlcmd','-S','127.0.0.1,1433','-U',LOGIN,'-d','last132','-C','-b','-l','5','-t','20','-h','-1','-W','-x'],input=guard+'\nGO\n',env=env,text=True,capture_output=True,timeout=30)
 if r.returncode or r.stdout.strip()!='CASHER_METADATA_READER_VERIFIED': raise ValueError('metadata grant verification failed')
 env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','SOURCE_COMMIT_SHA':sha,'BOOKING_V2_FORCE_LOCAL_DB':'1','LOCAL_DB_SERVER':'127.0.0.1','LOCAL_DB_PORT':'1433','LOCAL_DB_NAME':'last132','LOCAL_DB_USER':LOGIN,'LOCAL_DB_PASSWORD':secret}
 # Fixed entry point only; separately vetted and installed dependencies in the isolated checkout.
 r=subprocess.run(['/usr/bin/node',str(ROOT/'node_modules/tsx/dist/cli.mjs'),'scripts/drvo/casher-accounting-bundle.ts','--mode=plan','--approved-sha='+sha],cwd=ROOT,env=env,capture_output=True,text=True,timeout=120)
 if r.returncode: raise ValueError('PLAN failed or blocked')
 print(json.dumps(receipt(r.stdout,sha,digest)))
if __name__=='__main__':
 try:
  if len(sys.argv)!=3: raise ValueError('exact approved SHA and independently approved manifest required')
  run(*sys.argv[1:])
 except Exception:
  print('CASHER_PLAN_REFUSED',file=sys.stderr);sys.exit(1)
