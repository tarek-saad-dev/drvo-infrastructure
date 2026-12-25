#!/usr/bin/env python3
"""Read-only product-release scope and prerequisite preflight. Never edits environment,
restarts services, changes DB, or emits scope/credentials. Live operation needs owner
issue #114, exact committed SHA and the existing pinned infrastructure transport."""
import json, os, re, shlex, subprocess, tempfile, sys
from pathlib import Path
OWNER='tarek-saad-dev'
REPO=OWNER+'/drvo-infrastructure'
PREFIX='drvo casher product preflight | APPROVE READ ONLY PRODUCT RELEASE PREFLIGHT | '
APP='/home/casher/app'
SQL=r"""
SET NOCOUNT ON;
IF DB_NAME() <> N'last132' THROW 51100, 'Unexpected database', 1;
SELECT
 CASE WHEN (SELECT COUNT_BIG(*) FROM dbo.Location l JOIN dbo.Tenant t ON t.TenantId=l.TenantId JOIN dbo.TblBranch b ON b.BranchID=l.LegacyBranchId
  WHERE t.Status=N'active' AND l.Status=N'active' AND b.IsActive=1 AND t.TenantId=@cut AND
  ((b.BranchID=1 AND b.BranchCode=N'GLEEM') OR (b.BranchID=3 AND b.BranchCode=N'CAMP_CAESAR')))=2
  AND (SELECT COUNT_BIG(DISTINCT l.LegacyBranchId) FROM dbo.Location l JOIN dbo.Tenant t ON t.TenantId=l.TenantId
   WHERE t.Status=N'active' AND l.Status=N'active' AND t.TenantId=@cut AND l.LegacyBranchId IN (1,3))=2
  THEN 1 ELSE 0 END canonicalScope,
 CASE WHEN NOT EXISTS(SELECT 1 FROM dbo.TblBranch WHERE IsActive=1 AND BranchID NOT IN (1,3))
  AND NOT EXISTS(SELECT 1 FROM dbo.Location l JOIN dbo.Tenant t ON t.TenantId=l.TenantId
   WHERE t.Status=N'active' AND l.Status=N'active' AND (l.TenantId<>@cut OR l.LegacyBranchId IS NULL OR l.LegacyBranchId NOT IN (1,3)))
  AND (SELECT COUNT_BIG(*) FROM dbo.Tenant WHERE Status=N'active')=1 THEN 1 ELSE 0 END exclusiveScope,
 CASE WHEN (SELECT COUNT_BIG(*) FROM dbo.DrvoSchemaMigration WHERE MigrationId=53 AND MigrationKey=N'casher-accounting-additive-v1'
 AND Checksum=N'a639cf9c99b987835bbbc17624daac93dec26bbd04f1718c0f464d015735b7cb')=1 THEN 1 ELSE 0 END exactRegistry,
 CASE WHEN OBJECT_ID(N'dbo.ProductTargetEarning',N'U') IS NOT NULL
 AND OBJECT_ID(N'dbo.ProductTargetLedgerPosting',N'U') IS NOT NULL
 AND OBJECT_ID(N'dbo.ProductTargetPayoutAllocation',N'U') IS NOT NULL
 AND OBJECT_ID(N'dbo.ProductTargetEarningReversalProof',N'U') IS NOT NULL
 AND OBJECT_ID(N'dbo.ProductTargetCorrectionLink',N'U') IS NOT NULL
 AND OBJECT_ID(N'dbo.ProductTargetClaimRollover',N'U') IS NOT NULL THEN 1 ELSE 0 END productSchema;
"""
# Node runs strictly as the existing application OS user. Only the resulting
# Boolean evidence leaves the process; existing credentials remain VPS-local.
NODE=r"""
'use strict';
const fs=require('node:fs'), dotenv=require('dotenv'), sql=require('mssql');
const query=JSON.parse(fs.readFileSync(0,'utf8'));
const flags=['PRODUCT_TARGET_LEDGER_ENABLED','PRODUCT_TARGET_PAYOUT_ALLOCATION_ENABLED','PRODUCT_TARGET_CLAIM_ROLLOVER_ENABLED',
'PRODUCT_TARGET_DASHBOARD_READ_ENABLED','PRODUCT_TARGET_DASHBOARD_ALLOCATIONS_ENABLED','PRODUCT_TARGET_CLAIM_DASHBOARD_READ_ENABLED','PRODUCT_TARGET_PARTNER_EXCLUSION_ENABLED'];
const relevant=[...flags,'CUT_CLUB_AUTH_TENANT_ID','CUT_CLUB_REWARD_PURCHASE_PRODUCTION_SCOPES','POS_SALE_IDEMPOTENCY_ENABLED','NEXT_PUBLIC_POS_SALE_IDEMPOTENCY_ENABLED','EMP_LEDGER_DUAL_WRITE_ENABLED','CASHER_PRODUCT_TARGET_LEDGER_READ','PRODUCT_TARGET_RELEASE_MODE','PRODUCT_TARGET_RELEASE_SCOPES_JSON'];
function config(name){try{return dotenv.parse(fs.readFileSync(name));}catch(e){if(e.code==='ENOENT')return {};throw e;}}
const base=Object.assign({}, config('.env'),config('.env.local'));
const pub=config('.env.production'),local=config('.env.production.local');
const conflict=[pub,local].some(x=>relevant.some(k=>Object.hasOwn(x,k)&&x[k]!==base[k]));
const id=String(base.CUT_CLUB_AUTH_TENANT_ID||'').toLowerCase(),uuid=/^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$/;
const approveScopes=new Set([id+':1',id+':3']);
const stored=String(base.CUT_CLUB_REWARD_PURCHASE_PRODUCTION_SCOPES||'').toLowerCase().split(',').map(x=>x.trim()).filter(Boolean);
const configScope=uuid.test(id)&&stored.length===2&&new Set(stored).size===2&&stored.every(x=>approveScopes.has(x));
const yes=v=>['1','true','yes'].includes(String(v||'').trim().toLowerCase());
const prereqs=base.POS_SALE_IDEMPOTENCY_ENABLED==='true'&&base.NEXT_PUBLIC_POS_SALE_IDEMPOTENCY_ENABLED==='true'&&yes(base.EMP_LEDGER_DUAL_WRITE_ENABLED);
let currentScope=false;
try{
 const values=JSON.parse(base.PRODUCT_TARGET_RELEASE_SCOPES_JSON||'[]');
 const keys=values.map(x=>typeof x.tenantId==='string'&&typeof x.branchId==='number'?x.tenantId.toLowerCase()+':'+x.branchId:'');
 currentScope=Array.isArray(values)&&((keys.length===0&&(!base.PRODUCT_TARGET_RELEASE_MODE||base.PRODUCT_TARGET_RELEASE_MODE==='off'))||(keys.length===2&&new Set(keys).size===2&&keys.every(x=>approveScopes.has(x))));
}catch{}
const mode=base.PRODUCT_TARGET_RELEASE_MODE||'off';
const modeConsistent=['off','paused','approved'].includes(mode)&&currentScope;
const readersRetained=flags.every(k=>base[k]==='true')&&base.CASHER_PRODUCT_TARGET_LEDGER_READ==='1';
const db=base.LOCAL_DB_NAME||base.DB_DATABASE||base.DB_NAME||'';
const server=base.LOCAL_DB_SERVER||base.DB_SERVER||'';
const port=Number(base.LOCAL_DB_PORT||base.DB_PORT||1433);
const user=base.LOCAL_DB_USER||base.DB_USER||'',password=base.LOCAL_DB_PASSWORD||base.DB_PASSWORD||'';
const localDb=['local','isolated','test','dev'].includes(String(base.HAWAI_DB_CLASS||base.BOOKING_V2_DB_CLASS||'').trim().toLowerCase())||yes(base.BOOKING_V2_FORCE_LOCAL_DB);
if(!configScope||!localDb||db!=='last132'||!['localhost','127.0.0.1','::1'].includes(server)||port!==1433||!user||!password||['BOOKING_V2_USE_TRUSTED_CONNECTION','DB_TRUSTED_CONNECTION','LOCAL_DB_TRUSTED_CONNECTION'].some(k=>yes(base[k])))process.exit(2);
(async()=>{
 const pool=await new sql.ConnectionPool({server,port,database:db,user,password,options:{encrypt:yes(base.LOCAL_DB_ENCRYPT),trustServerCertificate:true},connectionTimeout:6000,requestTimeout:15000}).connect();
 try{
 const r=await pool.request().input('cut',sql.UniqueIdentifier,id).query(query);
 if(r.recordset.length!==1)throw Error();
 const a=r.recordset[0];
 const result={canonicalScope:a.canonicalScope===1,exclusiveScope:a.exclusiveScope===1,exactRegistry:a.exactRegistry===1,productSchema:a.productSchema===1,
 configScope,prereqs,noConflicts:!conflict,modeConsistent,readersRetained,mode};
 process.stdout.write(JSON.stringify(result));
 }finally{await pool.close();}
})().catch(()=>process.exit(3));
"""
BOOLEAN_KEYS=['canonicalScope','exclusiveScope','exactRegistry','productSchema','configScope','prereqs','noConflicts','modeConsistent','readersRetained']
PRODUCT_FLAGS=('PRODUCT_TARGET_LEDGER_ENABLED','PRODUCT_TARGET_PAYOUT_ALLOCATION_ENABLED','PRODUCT_TARGET_CLAIM_ROLLOVER_ENABLED','PRODUCT_TARGET_DASHBOARD_READ_ENABLED','PRODUCT_TARGET_DASHBOARD_ALLOCATIONS_ENABLED','PRODUCT_TARGET_CLAIM_DASHBOARD_READ_ENABLED','PRODUCT_TARGET_PARTNER_EXCLUSION_ENABLED')
def policy(e):
    if set(e)!=set(BOOLEAN_KEYS+['mode']) or any(type(e[k]) is not bool for k in BOOLEAN_KEYS) or e['mode'] not in ('off','paused','approved'):raise ValueError()
    return dict(status='CASHER_PRODUCT_READ_ONLY_PREFLIGHT',**e,eligibleForReviewedActivation=all(e[k] for k in BOOLEAN_KEYS if k!='readersRetained') and e['mode'] in ('off','paused') and (e['mode']!='paused' or e['readersRetained']),eligibleForPause=e['mode'] in ('approved','paused') and e['modeConsistent'] and e['readersRetained'])
def planned_changes(e, tenant, operation):
    """Pure config plan only; caller must separately prove deployed exact release, role
    health, migration and signed acceptance. Never generate unrelated flag writes."""
    p=policy(e)
    if not re.fullmatch('[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}',tenant):raise ValueError()
    if operation=='pause' and p['eligibleForPause']:
        return {'PRODUCT_TARGET_RELEASE_MODE':'paused'}
    if operation!='activate' or not p['eligibleForReviewedActivation']:raise ValueError()
    return {**{k:'true' for k in PRODUCT_FLAGS},'CASHER_PRODUCT_TARGET_LEDGER_READ':'1',
            'PRODUCT_TARGET_RELEASE_SCOPES_JSON':json.dumps([{'tenantId':tenant,'branchId':i} for i in (1,3)],separators=(',',':')),
            'PRODUCT_TARGET_RELEASE_MODE':'approved'}
def approve(event,ctx):
    issue=event.get('issue',{});comment=event.get('comment',{});sha=ctx.get('sha','')
    if ctx.get('repo')!=REPO or ctx.get('ref')!='refs/heads/main' or ctx.get('actor')!=OWNER or ctx.get('trigger')!=OWNER or ctx.get('event')!='issue_comment' or ctx.get('attempt')!='1' or not re.fullmatch('[a-f0-9]{40}',sha):raise ValueError()
    if event.get('repository',{}).get('full_name')!=REPO or event.get('sender',{}).get('login')!=OWNER or event.get('action')!='created' or issue.get('number')!=114 or issue.get('state')!='open' or issue.get('pull_request') is not None or issue.get('user',{}).get('login')!=OWNER or comment.get('author_association')!='OWNER' or comment.get('user',{}).get('login')!=OWNER or type(comment.get('id')) is not int or comment['id']<=0 or comment.get('body')!=PREFIX+sha:raise ValueError()
def remote():
    if os.geteuid()!=0:raise ValueError()
    if not subprocess.run(['/usr/bin/systemctl','is-active','--quiet','casher'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=6).returncode==0:raise ValueError()
    service=subprocess.run(['/usr/bin/systemctl','show','casher','-p','User','--value'],capture_output=True,text=True,timeout=6)
    if service.returncode or service.stdout.strip()!='casher':raise ValueError()
    r=subprocess.run(['/usr/sbin/runuser','-u','casher','--','/usr/bin/env','-i','PATH=/usr/bin:/bin','LANG=C.UTF-8','HOME=/home/casher','/usr/bin/node','-e',NODE],cwd=APP,input=json.dumps(SQL),text=True,capture_output=True,timeout=35)
    if r.returncode:raise ValueError()
    print(json.dumps(policy(json.loads(r.stdout)),sort_keys=True),flush=True)
def live():
    ctx={k:os.environ[v] for k,v in dict(repo='GITHUB_REPOSITORY',ref='GITHUB_REF',actor='GITHUB_ACTOR',trigger='GITHUB_TRIGGERING_ACTOR',event='GITHUB_EVENT_NAME',attempt='GITHUB_RUN_ATTEMPT',sha='GITHUB_SHA').items()}
    approve(json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text()),ctx)
    host=os.environ.pop('VPS_HOST');private=os.environ.pop('VPS_SSH_KEY');pinned=os.environ.pop('VPS_KNOWN_HOSTS')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.-]*',host) or not private or not pinned:raise ValueError()
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as d:
        key=Path(d)/'key';pins=Path(d)/'pins'
        key.write_text(private+'\n');pins.write_text(pinned+'\n');key.chmod(0o600);pins.chmod(0o600)
        source=Path(__file__).read_text()
        cmd='admin python3 -B -c '+shlex.quote(source)+' --remote'
        r=subprocess.run(['ssh','-T','-F','/dev/null','-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(pins),'-o','ConnectTimeout=12','-i',str(key),'drvo-automation@'+host,cmd],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,timeout=58)
        if r.returncode:raise ValueError()
        data=json.loads(r.stdout)
        checked=policy({k:data[k] for k in BOOLEAN_KEYS+['mode']})
        if data!=checked:raise ValueError()
        print(json.dumps(checked,sort_keys=True),flush=True)
if __name__=='__main__':
    try:
        if sys.argv[1:]==['--remote']:remote()
        elif sys.argv[1:]==['--live']:live()
        else:raise ValueError()
    except Exception:
        print('CASHER_PRODUCT_PREFLIGHT_REFUSED',file=sys.stderr)
        raise SystemExit(1)
