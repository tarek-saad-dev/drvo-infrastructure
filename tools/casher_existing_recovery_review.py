#!/usr/bin/env python3
"""Fixed read-only existing backup review. Never backs up or restores anything."""
import hashlib,json,os,re,subprocess,sys
SOURCE='last132'
HISTORY_SQL="""
SELECT TOP(201)
 CONVERT(varchar(20),b.backup_set_id),
 b.type,
 CONVERT(varchar(20),DATEDIFF_BIG(second,b.backup_finish_date,GETDATE())),
 COALESCE(CONVERT(varchar(30),b.first_lsn),'NULL'),
 COALESCE(CONVERT(varchar(30),b.last_lsn),'NULL'),
 COALESCE(CONVERT(varchar(36),b.database_guid),'NULL'),
 COALESCE(CONVERT(varchar(36),b.first_recovery_fork_guid),'NULL'),
 COALESCE(CONVERT(varchar(36),b.last_recovery_fork_guid),'NULL'),
 CONVERT(int,b.has_backup_checksums),CONVERT(int,b.is_damaged),
 CONVERT(int,b.is_copy_only),
 CONVERT(int,(SELECT COUNT(*) FROM msdb.dbo.backupmediafamily m WHERE m.media_set_id=b.media_set_id AND m.device_type=2)),
 CONVERT(int,(SELECT COUNT(*) FROM msdb.dbo.backupmediafamily m WHERE m.media_set_id=b.media_set_id))
FROM msdb.dbo.backupset b
WHERE b.database_name=N'last132' AND b.backup_finish_date>=DATEADD(day,-7,GETDATE()) AND b.type IN('D','L')
ORDER BY b.backup_finish_date DESC,b.backup_set_id DESC;
"""
IDENTITY_SQL="SELECT CASE WHEN DB_NAME()=N'master' AND DB_ID(N'last132') IS NOT NULL AND CONVERT(int,SERVERPROPERTY('ProductMajorVersion'))=17 THEN 1 ELSE 0 END;"
MODEL_SQL="SELECT recovery_model_desc FROM sys.databases WHERE name=N'last132' AND state_desc=N'ONLINE';"
GUID=re.compile(r'[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}')
STAGE='ENTRY'
def stage(s):
 global STAGE
 STAGE=s
 print('CASHER_EXISTING_REVIEW_STAGE='+s,flush=True)
def fail():raise ValueError('review blocked')
def number(s):
 if not re.fullmatch(r'[0-9]{1,30}',s):fail()
 return int(s)
def parse_rows(raw):
 if not raw.strip():return []
 rows=[]
 for line in raw.splitlines():
  cols=line.split('|')
  if len(cols)!=13:fail()
  cols=[s.strip() for s in cols]
  bid,kind,age,first,last,db,fork1,fork2,checks,damaged,copy,disk,total=cols
  if kind not in ('D','L') or any(x not in ('0','1') for x in (checks,damaged,copy)):fail()
  if any(v!='NULL' and not GUID.fullmatch(v) for v in (db,fork1,fork2)):fail()
  first=number(first) if first!='NULL' else None
  last=number(last) if last!='NULL' else None
  rows.append(dict(id=number(bid),kind=kind,age=number(age),first=first,last=last,db=db.lower(),fork1=fork1.lower(),fork2=fork2.lower(),checks=checks=='1',damaged=damaged=='1',copy=copy=='1',disk=number(disk),media=number(total)))
 if len(rows)>200 or len({row['id'] for row in rows})!=len(rows):fail()
 return rows
def eligible(r):
 return r['checks'] and not r['damaged'] and r['disk']==r['media']==1 and r['first'] is not None and r['last'] is not None and 0<r['first']<r['last'] and 'null' not in (r['db'],r['fork1'],r['fork2']) and r['fork1']==r['fork2']
def review(rows,model):
 if model not in ('FULL','SIMPLE','BULK_LOGGED'):fail()
 fulls=[r for r in rows if r['kind']=='D' and eligible(r)]
 logs=[r for r in rows if r['kind']=='L' and eligible(r)]
 best=None
 for full in fulls:
  chain=[full];end=full['last'];age=full['age']
  # Conservative continuous same database/fork log coverage only. Existing
  # backup history cannot prove files or actual restoration.
  while True:
   choices=[r for r in logs if r['db']==full['db'] and r['fork1']==r['fork2']==full['fork2'] and r['first']<=end<r['last'] and r['age']<=age]
   if not choices:break
   nxt=max(choices,key=lambda r:(r['last'],-r['age']))
   chain.append(nxt);end=nxt['last'];age=nxt['age']
  if best is None or age<best[0]:best=(age,chain)
 result=dict(scope='existing-backup-metadata-only',database=SOURCE,recoveryModel=model,historyRecords=len(rows),eligibleFullCount=len(fulls),eligibleLogCount=len(logs),backupCreated=False,restoreVerified=False)
 if best:
  age,chain=best;age_min=(age+59)//60
  result.update(fullBackupAgeMinutesCeil=(chain[0]['age']+59)//60,coverageAgeMinutesCeil=age_min,continuousLogCount=len(chain)-1,coverageCandidateWithin30Minutes=age_min<=30,evidenceDigest=hashlib.sha256(json.dumps(chain,sort_keys=True,separators=(',',':')).encode()).hexdigest(),status='METADATA_CANDIDATE_ONLY' if age_min<=30 else 'STALE_RECOVERY_POINT')
 else:result.update(status='NO_ELIGIBLE_EXISTING_FULL_BACKUP',coverageCandidateWithin30Minutes=False)
 return result
def sql(login,password,query):
 cmd=['/opt/mssql-tools18/bin/sqlcmd','-S','127.0.0.1,1433','-U',login,'-d','master','-C','-b','-l','5','-t','25','-h','-1','-W','-s','|','-x','-r','1']
 p=subprocess.run(cmd,input='SET NOCOUNT ON;\n'+query+'\nGO\n',text=True,capture_output=True,timeout=35,env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','SQLCMDPASSWORD':password})
 if p.returncode:fail()
 return p.stdout.strip()
def execute(q):
 stage('SQL_IDENTITY')
 if q(IDENTITY_SQL)!='1':fail()
 stage('RECOVERY_MODEL');model=q(MODEL_SQL)
 stage('BOUNDED_HISTORY');rows=parse_rows(q(HISTORY_SQL))
 stage('METADATA_COVERAGE');return review(rows,model)
if __name__=='__main__':
 try:
  if len(sys.argv)!=3 or sys.argv[1]!='existing' or not re.fullmatch(r'[A-Za-z0-9_.:/-]{8,180}',sys.argv[2]) or os.geteuid()!=0:fail()
  stage('DBA_INPUT')
  login=sys.stdin.readline().rstrip('\n');password=sys.stdin.readline().rstrip('\n')
  if not re.fullmatch(r'[A-Za-z0-9_.-]{1,128}',login) or not password or '\n' in password or '\r' in password:fail()
  print(json.dumps(execute(lambda query:sql(login,password,query)),sort_keys=True))
 except Exception:print('CASHER_EXISTING_REVIEW_BLOCKED_STAGE='+STAGE,file=sys.stderr);sys.exit(1)
