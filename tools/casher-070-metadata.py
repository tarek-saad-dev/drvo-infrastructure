#!/usr/bin/env python3
"""Fixed owner-gated migration 070 catalog-only diagnostic; no migration, data or grants."""
import fcntl,hashlib,json,os,re,shlex,subprocess,sys,tempfile,types
from pathlib import Path
OWNER='tarek-saad-dev'
REPO=OWNER+'/drvo-infrastructure'
CANDIDATE='af3bf3ebae67271303cf4a5c0c57603074d9e705'
RELEASE='b6a57613887cf1f68711a426343c36dcf75b7a1b'
CHECKSUM='875ba25942c5f954566db3dd0146205a2502f1297a2706bd2b53356173c8ef64'
CATALOG='126f0d15fe04274448d69e730a1f4959fec078e9a6aa2cc9d818f29c945d4c59'
DDL_PATH='db/drvo-migrations/070-unified-employee-expense-evidence/schema.sql'
PREFIX='drvo casher 070 metadata | APPROVE READ ONLY 070 METADATA | '
NAMES=frozenset(["CK_EmployeeExpenseAllocationEvent_Amount","CK_EmployeeExpenseAllocationEvent_Balance","CK_EmployeeExpenseAllocationEvent_Cash","CK_EmployeeExpenseAllocationEvent_CreditDebt","CK_EmployeeExpenseAllocationEvent_IDs","CK_EmployeeExpenseAllocationEvent_Kind","CK_EmployeeExpenseAllocationEvent_Month","CK_EmployeeExpenseAllocationEvent_Reversal","CK_EmployeeExpenseAllocationEvent_Status","CK_EmployeeExpenseAllocationEvent_Transfer","CK_EmployeeExpenseAllocationLine_Amount","CK_EmployeeExpenseAllocationLine_Kind","CK_EmployeeExpenseAllocationLine_Original","CK_EmployeeExpenseAllocationSource_Actor","CK_EmployeeExpenseAllocationSource_Amount","CK_EmployeeExpenseAllocationSource_Center","CK_EmployeeExpenseAllocationSource_Direct","CK_EmployeeExpenseAllocationSource_IDs","CK_EmployeeExpenseAllocationSource_InitialDebt","CK_EmployeeExpenseAllocationSource_Kind","CK_EmployeeExpenseAllocationSource_Month","CK_EmployeeExpenseAllocationSource_Origin","CK_EmployeeExpenseCreditRevisionLine_Amount","CK_EmployeeExpenseCreditRevision_Actor","CK_EmployeeExpenseCreditRevision_Amount","CK_EmployeeExpenseCreditRevision_Scope","CK_EmployeeExpenseCreditRevision_Type","CK_EmployeeExpenseCreditRevision_Version","CK_EmployeeExpenseDeductionLine_Amount","CK_EmployeeExpenseDeductionLine_Kind","CK_EmployeeExpenseDeductionRevision_Actor","CK_EmployeeExpenseDeductionRevision_Amount","CK_EmployeeExpenseDeductionRevision_Scope","CK_EmployeeExpenseDeductionRevision_Version","CK_EmployeeExpenseManualTarget_Amounts","CK_EmployeeExpenseManualTarget_Scope","CK_EmployeeExpenseNotice_Scope","CK_EmployeeExpenseNotice_State","DF_EmployeeExpenseAllocationEvent_CreatedAt","DF_EmployeeExpenseAllocationEvent_CreditDebt","DF_EmployeeExpenseAllocationSource_ActorKind","DF_EmployeeExpenseAllocationSource_CreatedAt","DF_EmployeeExpenseAllocationSource_InitialDebt","DF_EmployeeExpenseCreditRevision_CreatedAt","DF_EmployeeExpenseDeductionRevision_CreatedAt","DF_EmployeeExpenseManualTarget_Created","DF_EmployeeExpenseNotice_Created","DF_EmployeeExpenseNotice_State","EmployeeExpenseAllocationEvent","EmployeeExpenseAllocationEvent_Immutable","EmployeeExpenseAllocationLine","EmployeeExpenseAllocationLine_Immutable","EmployeeExpenseAllocationSource","EmployeeExpenseAllocationSource_Immutable","EmployeeExpenseAttendanceNotice","EmployeeExpenseAttendanceNotice_Immutable","EmployeeExpenseManualTargetRequest","EmployeeExpenseManualTargetRequest_Immutable","EmployeeExpenseOrdinaryCreditRevision","EmployeeExpenseOrdinaryCreditRevisionLine","EmployeeExpenseOrdinaryCreditRevisionLine_Immutable","EmployeeExpenseOrdinaryCreditRevision_Immutable","EmployeeExpensePayrollDeductionLine","EmployeeExpensePayrollDeductionLine_Immutable","EmployeeExpensePayrollDeductionRevision","EmployeeExpensePayrollDeductionRevision_Immutable","FK_EmployeeExpenseAllocationEvent_Original","FK_EmployeeExpenseAllocationLine_Event","FK_EmployeeExpenseAllocationLine_Original","FK_EmployeeExpenseAllocationLine_Source","FK_EmployeeExpenseAllocationSource_Parent","FK_EmployeeExpenseCreditRevisionLine_Revision","FK_EmployeeExpenseCreditRevisionLine_Source","FK_EmployeeExpenseCreditRevision_Previous","FK_EmployeeExpenseDeductionLine_Original","FK_EmployeeExpenseDeductionLine_Revision","FK_EmployeeExpenseDeductionLine_Source","FK_EmployeeExpenseDeductionRevision_Previous","FK_EmployeeExpenseManualTarget_Source","FK_EmployeeExpenseNotice_Revision","PK_EmployeeExpenseAllocationEvent","PK_EmployeeExpenseAllocationLine","PK_EmployeeExpenseAllocationSource","PK_EmployeeExpenseManualTargetRequest","UQ_EmployeeExpenseAllocationEvent_LedgerKind","UQ_EmployeeExpenseAllocationEvent_Request","UQ_EmployeeExpenseAllocationEvent_Scope","UQ_EmployeeExpenseAllocationLine_Ordinal","UQ_EmployeeExpenseAllocationLine_ParentScope","UQ_EmployeeExpenseAllocationLine_Scope","UQ_EmployeeExpenseAllocationSource_Ordinal","UQ_EmployeeExpenseAllocationSource_Scope","UQ_EmployeeExpenseCreditRevisionLine_Ordinal","UQ_EmployeeExpenseCreditRevision_Scope","UQ_EmployeeExpenseCreditRevision_Version","UQ_EmployeeExpenseDeductionLine_Ordinal","UQ_EmployeeExpenseDeductionLine_Scope","UQ_EmployeeExpenseDeductionRevision_Scope","UQ_EmployeeExpenseDeductionRevision_Version","UQ_EmployeeExpenseManualTarget_Source","UQ_EmployeeExpenseNotice_Key"])
SQL=None
OP_SOURCE=None
STAGE_SOURCE=None
FLAGS=('databaseIdentityMatches','completeVisibility','collisionFree','tenantShape','cashLedgerShape','treasuryRegistryShape','employeePolicyShape','productShape','registryShape')
def module(name,source):
 m=types.ModuleType(name);exec(compile(source,name,'exec'),m.__dict__);return m
def require(x):
 if not x:raise ValueError()
def authorize(event,ctx):
 i=event.get('issue',{});c=event.get('comment',{});s=ctx.get('sha','')
 require(ctx.get('repo')==REPO and ctx.get('ref')=='refs/heads/main' and ctx.get('actor')==OWNER and ctx.get('trigger')==OWNER and ctx.get('event')=='issue_comment' and ctx.get('attempt')=='1' and re.fullmatch('[0-9a-f]{40}',s))
 require(event.get('repository',{}).get('full_name')==REPO and event.get('sender',{}).get('login')==OWNER and event.get('action')=='created' and i.get('number')==114 and i.get('state')=='open' and i.get('pull_request') is None and i.get('user',{}).get('login')==OWNER and c.get('author_association')=='OWNER' and c.get('user',{}).get('login')==OWNER and type(c.get('id')) is int and c['id']>0)
 require(c.get('body')==PREFIX+s+' | '+CANDIDATE+' | '+RELEASE+' | '+CHECKSUM)
def verify_ddl(raw,sql):
 require(hashlib.sha256(raw.replace(b'\r\n',b'\n').replace(b'\r',b'\n')).hexdigest()==CHECKSUM)
 ddl=raw.decode('utf-8')
 declared=set(re.findall(r'CREATE TABLE dbo\.(\w+)\s*\(',ddl)+re.findall(r'CONSTRAINT\s+(\w+)\s+(?:PRIMARY KEY|UNIQUE|CHECK|FOREIGN KEY|DEFAULT)',ddl,re.I)+re.findall(r'CREATE OR ALTER TRIGGER dbo\.(\w+)',ddl))
 require(len(declared)==101 and declared==NAMES)
 collision=sql.split('DECLARE @collisions int=',1)[1].split(';WITH required',1)[0]
 require(set(re.findall(r"N'([^']+)'",collision))==NAMES|{'dbo'})
def verify_artifact(sql):
 # Only fixed blob bytes are read. Candidate source is not checked out/executed.
 with tempfile.TemporaryDirectory() as d:
  def git(*args):return subprocess.check_output(['git','-C',d,*args],stderr=subprocess.DEVNULL,timeout=30)
  git('init','-q');git('fetch','--no-tags','--depth=1','https://github.com/tarek-saad-dev/casher.git',CANDIDATE)
  require(git('rev-parse','FETCH_HEAD').decode().strip()==CANDIDATE)
  verify_ddl(git('show',CANDIDATE+':'+DDL_PATH),sql)
def validate(raw):
 require(isinstance(raw,str) and len(raw)<2048)
 r=json.loads(raw)
 require(isinstance(r,dict) and set(r)==set(FLAGS)|{'collisionCount'} and all(type(r[k]) is bool for k in FLAGS))
 require(type(r['collisionCount']) is int and 0<=r['collisionCount']<=101 and r['collisionFree']==(r['collisionCount']==0))
 require(r['databaseIdentityMatches'] and r['completeVisibility'])
 return r
def probe(stage,op,sql):
 require(os.geteuid()==0 and isinstance(sql,str))
 with stage.shared_deployment_lock() as locked:
  locked();runtime=stage.runtime({'releaseSha':RELEASE},'activate')
  op.protected(op.ROOT,0o700,True);op.protected(op.LOCK,0o600);op.protected(op.ACTIVE,0o600)
  fd=os.open(op.LOCK,os.O_RDONLY|os.O_NOFOLLOW)
  try:
   op.protected(op.LOCK,0o600);fcntl.flock(fd,fcntl.LOCK_SH|fcntl.LOCK_NB);op.protected(op.ACTIVE,0o600)
   password=op.ACTIVE.read_text().strip()
   require(bool(password) and '\n' not in password and '\r' not in password)
   result=validate(op.query(op.LOGIN,password,op.DB,sql,True))
  finally:os.close(fd)
  require(stage.runtime({'releaseSha':RELEASE},'activate')==runtime);locked()
 return result
def remote():
 result=probe(module('fixed_stage',STAGE_SOURCE),module('fixed_metadata_operator',OP_SOURCE),SQL)
 print(json.dumps(result,sort_keys=True),flush=True)
def live():
 ctx={k:os.environ[v] for k,v in dict(repo='GITHUB_REPOSITORY',ref='GITHUB_REF',actor='GITHUB_ACTOR',trigger='GITHUB_TRIGGERING_ACTOR',event='GITHUB_EVENT_NAME',attempt='GITHUB_RUN_ATTEMPT',sha='GITHUB_SHA').items()}
 authorize(json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text()),ctx)
 sql=Path('docs/casher-070-metadata/fixed-070-metadata.sql').read_text()
 verify_artifact(sql)
 source=Path(__file__).read_text().replace('SQL=None','SQL='+repr(sql),1).replace('OP_SOURCE=None','OP_SOURCE='+repr(Path('tools/casher_metadata_provision_operator.py').read_text()),1).replace('STAGE_SOURCE=None','STAGE_SOURCE='+repr(Path('tools/casher-member-cancellation-config-stage.py').read_text()),1)
 compile(source,'fixed_070_metadata','exec')
 host=os.environ.pop('VPS_HOST');private=os.environ.pop('VPS_SSH_KEY');pinned=os.environ.pop('VPS_KNOWN_HOSTS')
 require(re.fullmatch('[A-Za-z0-9][A-Za-z0-9.-]*',host) and private and pinned)
 os.umask(0o077)
 with tempfile.TemporaryDirectory() as d:
  key=Path(d)/'key';pins=Path(d)/'pins';key.write_text(private+'\n');pins.write_text(pinned+'\n');key.chmod(0o600);pins.chmod(0o600)
  r=subprocess.run(['ssh','-T','-F','/dev/null','-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(pins),'-o','ConnectTimeout=12','-i',str(key),'drvo-automation@'+host,'admin python3 -B -c '+shlex.quote(source)+' --remote'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,timeout=120)
  require(r.returncode==0)
  result=validate(r.stdout)
  print(json.dumps(result,sort_keys=True),flush=True)
  require(all(result[k] for k in FLAGS))
if __name__=='__main__':
 try:
  if sys.argv[1:]==['--remote']:remote()
  elif sys.argv[1:]==['--live']:live()
  else:raise ValueError()
 except Exception:
  print('CASHER_070_METADATA_REFUSED',file=sys.stderr,flush=True);raise SystemExit(1)
