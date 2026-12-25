#!/usr/bin/env python3
"""Fixed 053 adapter: exact official Casher entrypoint, root-protected receipt."""
import base64, hashlib, json, os, re, shlex, shutil, stat, subprocess, tempfile, urllib.request, urllib.error, sys
from pathlib import Path

OWNER='tarek-saad-dev'
INFRA=OWNER+'/drvo-infrastructure'
REPO=OWNER+'/casher'
URL='https://github.com/'+REPO+'.git'
TARGET='7e9cafc9a722f110390d77b521200c85b7e80e95'
MAIN='2b70224d48dee43362d4ae17ae9a3cf4166934dc'
REGISTRY='039bd9b23e6f9a4d6f666400a1c80a432f7c004d30300087ed51387b410bcbaf'
BUNDLE='518425a64bee20e3286b3d8d405678250c19ac8b9b74c27faffbfec79b0d0831'
PLAN='53750fee69935ae5de8ab442cb6ae79bde81fd990566367b0c7e97d1d23b7f3b'
BACKUP='casher-accounting-7b9953a44b284e28a55fe89ab80a49f3.bak:sha256:66303b48f447626966b785bd9e0f02a6472ceefd4f816cfcb32744c5f893d486'
RESTORE='sha256:1e8eb1763ffaa8d54b645447027d6e2a1089cb6f797c51c99d2658a47e4ceedf'
CHECKSUM='a639cf9c99b987835bbbc17624daac93dec26bbd04f1718c0f464d015735b7cb'
KEY='casher-accounting-additive-v1'
APPROVAL='github-pr-816:'+TARGET
ROOT=Path('/var/lib/drvo-casher-recovery')
PREFIX='drvo casher accounting apply 053 | APPROVE EXACT ACCOUNTING MIGRATION 053 ONLY | '
READ_PREFIX='drvo casher accounting read only 053 | APPROVE READ ONLY ACCOUNTING 053 RECHECK | '
REGISTERED_ROWS='966334b1269f170c6c070755490fa30076a12dbb8f74a8d94f886744deb6fdf1'
STAGES=frozenset(('ROOT_RECEIPT_VERIFIED','EXACT_SOURCE_TREE_VERIFIED','DEPENDENCIES_INSTALLED_NO_LIFECYCLE','EXISTING_LOCAL_MIGRATION_IDENTITY_PROVEN','PR_HEAD_AND_MAIN_RECHECKED','OFFICIAL_APPLY_INVOKED_NO_RETRY','OFFICIAL_REGISTRY_AND_IMMUTABLE_READINESS_VERIFIED','ROOT_WORKSPACE_CLEANED'))
DB_KEYS=('LOCAL_DB_SERVER','DB_SERVER','LOCAL_DB_PORT','DB_PORT','LOCAL_DB_NAME','DB_DATABASE','DB_NAME','LOCAL_DB_USER','DB_USER','LOCAL_DB_PASSWORD','DB_PASSWORD','LOCAL_DB_ENCRYPT','LOCAL_DB_TRUST_CERT','DB_TRUST_SERVER_CERTIFICATE','HAWAI_DB_CLASS','BOOKING_V2_DB_CLASS','BOOKING_V2_FORCE_LOCAL_DB','BOOKING_V2_USE_TRUSTED_CONNECTION','DB_TRUSTED_CONNECTION','LOCAL_DB_TRUSTED_CONNECTION','BOOKING_V2_WRITE_TEST_OK')
def exact_sha(s):return isinstance(s,str) and re.fullmatch('[a-f0-9]{40}',s) is not None
def stage(s):
    if s not in STAGES:raise ValueError()
    print('CASHER_ROOT_053_STAGE='+s,flush=True)

def owner_request(event,c,readonly=False):
    if c.get('repo')!=INFRA or c.get('ref')!='refs/heads/main' or c.get('actor')!=OWNER or c.get('trigger')!=OWNER or c.get('event')!='issue_comment' or c.get('attempt')!='1' or not exact_sha(c.get('sha')):raise ValueError()
    issue=event.get('issue',{});comment=event.get('comment',{})
    if event.get('repository',{}).get('full_name')!=INFRA or event.get('action')!='created' or event.get('sender',{}).get('login')!=OWNER or issue.get('number')!=114 or issue.get('state')!='open' or issue.get('pull_request') is not None or issue.get('user',{}).get('login')!=OWNER or comment.get('author_association')!='OWNER' or comment.get('user',{}).get('login')!=OWNER or type(comment.get('id')) is not int or comment['id']<=0:raise ValueError()
    if comment.get('body')!=(READ_PREFIX if readonly else PREFIX)+c['sha']+' | '+TARGET+' | '+RESTORE:raise ValueError()

def launch_stage(code):
    print('CASHER_ROOT_053_LAUNCH='+code,flush=True)

def api(path,token=None):
    headers={'User-Agent':'drvo-reviewed-casher-053','Accept':'application/vnd.github+json'}
    if token:headers['Authorization']='Bearer '+token
    try:
        with urllib.request.urlopen(urllib.request.Request('https://api.github.com/repos/'+REPO+path,headers=headers),timeout=15) as response:
            return json.loads(response.read(2*1024*1024))
    except urllib.error.HTTPError as error:
        launch_stage('API_HTTP_'+str(error.code) if 400<=error.code<=599 else 'API_HTTP_REFUSED')
        raise ValueError()
    except Exception:
        launch_stage('API_TRANSPORT_OR_RESPONSE_REFUSED');raise ValueError()

def verify_pr(p,m):
    checks={'NUMBER':p.get('number')==816,'OPEN':p.get('state')=='open','HEAD_SHA':p.get('head',{}).get('sha')==TARGET,'HEAD_REPO':p.get('head',{}).get('repo',{}).get('full_name')==REPO,'BASE_REF':p.get('base',{}).get('ref')=='main','BASE_REPO':p.get('base',{}).get('repo',{}).get('full_name')==REPO,'MAIN_SHA':m.get('object',{}).get('sha')==MAIN}
    for key,ok in checks.items():
        if not ok:
            launch_stage('API_METADATA_'+key+'_MISMATCH');raise ValueError()

def verify_live_pr(token=None):
    p=api('/pulls/816',token);launch_stage('PR_API_READ')
    m=api('/git/ref/heads/main',token);launch_stage('MAIN_API_READ')
    verify_pr(p,m);launch_stage('PR_AND_MAIN_VERIFIED')

def clean_env(home):
    return {'PATH':'/usr/local/bin:/usr/bin:/bin','HOME':str(home),'LANG':'C.UTF-8','GIT_CONFIG_NOSYSTEM':'1','GIT_CONFIG_GLOBAL':'/dev/null','GIT_TERMINAL_PROMPT':'0','npm_config_cache':str(home/'npm-cache'),'npm_config_update_notifier':'false','npm_config_ignore_scripts':'true','DOTENV_CONFIG_QUIET':'true'}

def run(args,cwd,env,timeout=120,output=False,stdin=None,check=True):
    # Never print raw command output, error strings or configuration.
    p=subprocess.run(args,cwd=cwd,env=env,timeout=timeout,input=stdin,stdout=subprocess.PIPE if output else subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    if check and p.returncode:raise ValueError()
    return p

def trusted_binary(name,env):
    q=shutil.which(name,path=env['PATH'])
    if not q:raise ValueError()
    p=Path(q).resolve(strict=True)
    for object_path in (p,*p.parents):
        s=object_path.stat()
        if s.st_uid!=0 or s.st_mode&0o022:raise ValueError()
    return str(p)

def source_checkout(work,env,expected_tree=None,production=False):
    g=trusted_binary('git',env) if production else 'git'
    prefix=[g,'-c','core.hooksPath=/dev/null','-c','protocol.file.allow=never','-c','http.sslVerify=true']
    run(prefix+['init','--quiet'],work,env)
    run(prefix+['fetch','--quiet','--depth=1','--no-tags',URL,TARGET],work,env,timeout=300)
    run(prefix+['checkout','--quiet','--detach',TARGET],work,env)
    sha=run(prefix+['rev-parse','HEAD'],work,env,output=True).stdout.decode().strip()
    tree=run(prefix+['rev-parse','HEAD^{tree}'],work,env,output=True).stdout.decode().strip()
    dirty=run(prefix+['status','--porcelain','--untracked-files=all'],work,env,output=True).stdout
    if sha!=TARGET or not exact_sha(tree) or (expected_tree is not None and tree!=expected_tree) or dirty:raise ValueError()
    return tree

def deps(work,env,production=False):
    npm=trusted_binary('npm',env) if production else 'npm'
    node=trusted_binary('node',env) if production else 'node'
    run([npm,'ci','--ignore-scripts','--no-audit','--no-fund'],work,env,timeout=600)
    # No install hooks; no npx fallback or global dependencies.
    tsx=work/'node_modules/tsx/dist/cli.mjs'
    if not tsx.is_file():raise ValueError()
    if production:
        for f in (tsx,work/'node_modules',work):
            s=f.stat()
            if s.st_uid!=0 or s.st_mode&0o022:raise ValueError()
    if run(['git','status','--porcelain','--untracked-files=no'],work,env,output=True).stdout:raise ValueError()
    return node,tsx

def read_regular(path,max_size,root_only=False):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        s=os.fstat(fd)
        if not stat.S_ISREG(s.st_mode) or s.st_size<=0 or s.st_size>max_size or (root_only and (s.st_uid!=0 or stat.S_IMODE(s.st_mode)!=0o600)):raise ValueError()
        with os.fdopen(fd,'rb',closefd=False) as f:raw=f.read(max_size+1)
        if len(raw)!=s.st_size:raise ValueError()
        return raw
    finally:os.close(fd)

def validate_receipt(raw):
    if hashlib.sha256(raw).hexdigest()!=RESTORE.split(':')[1]:raise ValueError()
    d=json.loads(raw)
    if d.get('sourceDatabase')!='last132' or d.get('pendingMigrationId')!=53 or d.get('pendingMigrationKey')!=KEY or d.get('accountingSourceSha')!=TARGET or d.get('accountingManifestDigest')!=BUNDLE or d.get('accountingPlanDigest')!=PLAN or d.get('registryManifestDigest')!=REGISTRY or d.get('backupId')!=BACKUP.split(':')[0] or d.get('backupSha256')!=BACKUP.split(':')[2] or d.get('restoreVerified') is not True or d.get('integrityVerified') is not True or d.get('runnerCleanupVerified') is not True:raise ValueError()

def verify_receipt():
    s=ROOT.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid!=0 or stat.S_IMODE(s.st_mode)!=0o700:raise ValueError()
    p=ROOT/(BACKUP.split(':')[0][:-4]+'.receipt.json')
    validate_receipt(read_regular(p,16384,True))

def existing_db_env(work,node,env):
    raw=[]
    for p in (Path('/home/casher/app/.env'),Path('/home/casher/app/.env.local')):
        try:raw.append(base64.b64encode(read_regular(p,1024*1024)).decode())
        except FileNotFoundError:pass
    if not raw:raise ValueError()
    # Parse with the exact candidate's dotenv parser, preserving .env.local
    # overrides. Only the existing local DB config reaches the migration process.
    js="const fs=require('fs');const dotenv=require('dotenv');const input=JSON.parse(fs.readFileSync(0));const all=Object.assign({},...input.map(s=>dotenv.parse(Buffer.from(s,'base64'))));const keys="+json.dumps(DB_KEYS)+";process.stdout.write(JSON.stringify(Object.fromEntries(keys.filter(k=>Object.hasOwn(all,k)).map(k=>[k,all[k]]))));"
    result=run([node,'-e',js],work,env,output=True,stdin=json.dumps(raw).encode())
    cfg=json.loads(result.stdout)
    if not isinstance(cfg,dict) or any(k not in DB_KEYS or not isinstance(v,str) for k,v in cfg.items()):raise ValueError()
    db=cfg.get('LOCAL_DB_NAME') or cfg.get('DB_DATABASE') or cfg.get('DB_NAME') or 'HawaiDB'
    host=cfg.get('LOCAL_DB_SERVER') or cfg.get('DB_SERVER') or 'localhost'
    user=cfg.get('LOCAL_DB_USER') or cfg.get('DB_USER') or ''
    password=cfg.get('LOCAL_DB_PASSWORD') or cfg.get('DB_PASSWORD') or ''
    flag=lambda name:cfg.get(name,'').strip().lower() in ('1','true','yes','on')
    local=(cfg.get('HAWAI_DB_CLASS') or cfg.get('BOOKING_V2_DB_CLASS') or '').strip().lower() in ('local','isolated','test','dev') or flag('BOOKING_V2_FORCE_LOCAL_DB')
    if db!='last132' or host not in ('localhost','127.0.0.1','::1') or not user or not password or not local or any(flag(k) for k in ('BOOKING_V2_USE_TRUSTED_CONNECTION','DB_TRUSTED_CONNECTION','LOCAL_DB_TRUSTED_CONNECTION')):raise ValueError()
    return cfg

def official_args():
    return ['--mode=apply','--approved-sha='+TARGET,'--approved-manifest-digest='+REGISTRY,'--approved-migrations='+KEY,'--approval-ref='+APPROVAL,'--accounting-manifest-digest='+BUNDLE,'--accounting-plan-digest='+PLAN,'--restore-verified-reference='+RESTORE,'--backup-reference='+BACKUP]

def validate_report(report):
    if not isinstance(report,dict) or report.get('mode')!='apply' or report.get('approvedSha')!=TARGET or report.get('database')!='last132' or report.get('approvalRef')!=APPROVAL or report.get('backupReference')!=BACKUP or report.get('ok') is not True:raise ValueError()
    before=report.get('before',{}); after=report.get('after',{}); run_report=report.get('runReport',{})
    if before.get('manifestDigest')!=REGISTRY or before.get('ok') is not True or after.get('manifestDigest')!=REGISTRY or after.get('ok') is not True or after.get('pending')!=[]:raise ValueError()
    pending=before.get('pending',[])
    if len(pending)!=1 or pending[0].get('migrationId')!=53 or pending[0].get('migrationKey')!=KEY or pending[0].get('checksum')!=CHECKSUM:raise ValueError()
    if run_report.get('database')!='last132' or run_report.get('applied')!=[KEY] or run_report.get('baselined')!=[] or run_report.get('failures')!=[] or run_report.get('ok') is not True:raise ValueError()

def parse_report(raw):
    # dotenv and DB status logging can precede JSON; require one complete final
    # recognized report. Never send raw output beyond the root VPS.
    text=raw.decode()
    for match in re.finditer(r'(?m)^\{',text):
        try:
            obj,end=json.JSONDecoder().raw_decode(text[match.start():])
            if text[match.start()+end:].strip() not in ('','[db] All pools closed'):continue
            validate_report(obj);return obj
        except (ValueError,TypeError,AttributeError):continue
    raise ValueError()

def readonly_remote(registry_encoded):
    if os.geteuid()!=0:raise ValueError()
    verify_receipt()
    # Exact previously reviewed read-only PLAN helper, but never invoke its
    # plan() function or overwrite any original protected PLAN receipt.
    import casher_metadata_operator as meta
    meta.protected(meta.ROOT,0o700,True)
    meta.protected(meta.ACTIVE,0o600)
    password=meta.ACTIVE.read_text().strip()
    meta.reader(password)
    state=json.loads(meta.query(meta.LOGIN,password,meta.DB,meta.STATE_SQL,True))
    if meta.plan_digest(state,TARGET,BUNDLE)!=PLAN:raise ValueError()
    doc=json.loads(base64.b64decode(registry_encoded,validate=True))
    rows=json.loads(meta.query(meta.LOGIN,password,meta.DB,'DECLARE @rows nvarchar(max)=(SELECT MigrationId,MigrationKey,Checksum FROM dbo.DrvoSchemaMigration ORDER BY MigrationId FOR JSON PATH,INCLUDE_NULL_VALUES); SELECT @rows AS result;',True))
    proof=meta.registry_evidence(doc,TARGET,REGISTRY,rows)
    if proof.get('registeredRowsDigest')!=REGISTERED_ROWS:raise ValueError()
    print(json.dumps(dict(status='CASHER_053_READ_ONLY_UNCHANGED',rootRecoveryReceiptVerified=True,accountingPlanDigest=PLAN,**proof),sort_keys=True),flush=True)

def remote(expected_tree,infra_sha):
    if os.geteuid()!=0 or not exact_sha(expected_tree) or not exact_sha(infra_sha):raise ValueError()
    os.umask(0o077)
    verify_receipt();stage('ROOT_RECEIPT_VERIFIED')
    verify_live_pr()
    with tempfile.TemporaryDirectory(prefix='apply053-',dir=ROOT) as d:
        work=Path(d)/'source';work.mkdir(mode=0o700);home=Path(d)/'home';home.mkdir(mode=0o700)
        env=clean_env(home)
        tree=source_checkout(work,env,expected_tree,True);stage('EXACT_SOURCE_TREE_VERIFIED')
        node,tsx=deps(work,env,True);stage('DEPENDENCIES_INSTALLED_NO_LIFECYCLE')
        db_env=existing_db_env(work,node,env);stage('EXISTING_LOCAL_MIGRATION_IDENTITY_PROVEN')
        verify_receipt();verify_live_pr();stage('PR_HEAD_AND_MAIN_RECHECKED')
        # All DDL/registry operations run the unchanged official candidate entrypoint.
        # No raw SQL, no privilege grants, no new backups, no direct registry writes.
        stage('OFFICIAL_APPLY_INVOKED_NO_RETRY')
        out=run([node,str(tsx),'scripts/drvo/production-migration-control.ts',*official_args()],work,{**env,**db_env,'SOURCE_COMMIT_SHA':TARGET},timeout=1200,output=True,check=False)
        if out.returncode:
            print('CASHER_ROOT_053_OFFICIAL_GATE_FAILED',flush=True);raise ValueError()
        parse_report(out.stdout);stage('OFFICIAL_REGISTRY_AND_IMMUTABLE_READINESS_VERIFIED')
    stage('ROOT_WORKSPACE_CLEANED')
    print(json.dumps(dict(status='CASHER_053_OFFICIAL_APPLY_VERIFIED',sourceSha=TARGET,sourceTree=tree,registryManifestDigest=REGISTRY,accountingManifestDigest=BUNDLE,accountingPlanDigest=PLAN,migrationId=53,migrationKey=KEY,checksum=CHECKSUM,applied=[KEY],pending=[],immutableReadinessVerified=True,backupReference=BACKUP,restoreVerifiedReference=RESTORE,infraSha=infra_sha),sort_keys=True),flush=True)

def launch(readonly=False):
    c={k:os.environ[v] for k,v in dict(repo='GITHUB_REPOSITORY',ref='GITHUB_REF',actor='GITHUB_ACTOR',trigger='GITHUB_TRIGGERING_ACTOR',event='GITHUB_EVENT_NAME',attempt='GITHUB_RUN_ATTEMPT',sha='GITHUB_SHA').items()}
    launch_stage('ENTRY')
    try:owner_request(json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text()),c,readonly)
    except Exception:launch_stage('OWNER_REQUEST_REFUSED');raise
    launch_stage('OWNER_REQUEST_VERIFIED')
    if not readonly:verify_live_pr(os.environ.pop('GH_TOKEN',None))
    else:os.environ.pop('GH_TOKEN',None)
    host=os.environ.pop('VPS_HOST');private=os.environ.pop('VPS_SSH_KEY');known=os.environ.pop('VPS_KNOWN_HOSTS')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.-]*',host) or not private or not known:raise ValueError()
    launch_stage('PINNED_TRANSPORT_INPUT_PRESENT')
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as d:
        folder=Path(d);work=folder/'source';work.mkdir();home=folder/'home';home.mkdir()
        tree=None
        if not readonly:
            tree=source_checkout(work,clean_env(home));launch_stage('RUNNER_EXACT_SOURCE_VERIFIED')
        key=folder/'key';kh=folder/'known_hosts';key.write_text(private+'\n');kh.write_text(known+'\n');key.chmod(0o600);kh.chmod(0o600)
        code=base64.b64encode(Path(__file__).read_bytes()).decode()
        remote_code='import base64;exec(compile(base64.b64decode("'+code+'"),"approved-root-053","exec"))'
        if readonly:
            tool_dir=Path(__file__).parent
            helper=(tool_dir/'casher_metadata_provision_operator.py').read_text().replace('GUARD_SQL=None','GUARD_SQL='+repr((tool_dir/'casher_plan_metadata_guard.sql').read_text())).replace('STATE_SQL=None','STATE_SQL='+repr((tool_dir/'casher_plan_metadata_state.sql').read_text()))
            encoded=base64.b64encode(helper.encode()).decode()
            registry=base64.b64encode((tool_dir.parent/'docs/casher-registry-manifest.json').read_bytes()).decode()
            remote_code='import base64,types,sys;m=types.ModuleType("casher_metadata_operator");sys.modules[m.__name__]=m;exec(compile(base64.b64decode("'+encoded+'"),"fixed-metadata-operator","exec"),m.__dict__);'+remote_code
            command='admin python3 -B -c '+shlex.quote(remote_code)+' --remote-readonly '+registry
        else:command='admin python3 -B -c '+shlex.quote(remote_code)+' --remote '+tree+' '+c['sha']
        ssh=['ssh','-T','-F','/dev/null','-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(kh),'-o','ConnectTimeout=15','-i',str(key),'drvo-automation@'+host,command]
        # No automatic retry: even a lost result can follow an actual APPLY.
        launch_stage('SSH_ENTERING_READONLY' if readonly else 'SSH_ENTERING_OFFICIAL_ADAPTER_NO_RETRY')
        p=subprocess.run(ssh,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=2200)
        if p.returncode:launch_stage('SSH_EXIT_'+str(p.returncode) if 0<p.returncode<=255 else 'SSH_EXIT_REFUSED')
        proof=None
        for line in p.stdout.decode(errors='replace').splitlines():
            if re.fullmatch(r'CASHER_ROOT_053_LAUNCH=(PR_API_READ|MAIN_API_READ|PR_AND_MAIN_VERIFIED|API_HTTP_[45][0-9]{2}|API_TRANSPORT_OR_RESPONSE_REFUSED|API_METADATA_[A-Z_]+_MISMATCH)',line):print(line,flush=True)
            elif line.startswith('CASHER_ROOT_053_STAGE=') and line.split('=',1)[1] in STAGES:print(line,flush=True)
            elif line in ('CASHER_ROOT_053_OFFICIAL_GATE_FAILED','CASHER_ROOT_053_REFUSED'):print(line,flush=True)
            elif line.startswith('{'):
                try:
                    obj=json.loads(line)
                    expected=dict(status='CASHER_053_OFFICIAL_APPLY_VERIFIED',sourceSha=TARGET,sourceTree=tree,registryManifestDigest=REGISTRY,accountingManifestDigest=BUNDLE,accountingPlanDigest=PLAN,migrationId=53,migrationKey=KEY,checksum=CHECKSUM,applied=[KEY],pending=[],immutableReadinessVerified=True,backupReference=BACKUP,restoreVerifiedReference=RESTORE,infraSha=c['sha'])
                    if readonly:expected=dict(status='CASHER_053_READ_ONLY_UNCHANGED',rootRecoveryReceiptVerified=True,accountingPlanDigest=PLAN,registryManifestDigest=REGISTRY,pendingMigrationId=53,pendingMigrationKey=KEY,registeredRowsDigest=REGISTERED_ROWS)
                    if obj==expected:proof=obj
                except Exception:pass
        if p.returncode or proof is None:raise ValueError()
        print(json.dumps(proof,sort_keys=True),flush=True)

def fixture():
    sha='a'*40
    c=dict(repo=INFRA,ref='refs/heads/main',actor=OWNER,trigger=OWNER,event='issue_comment',attempt='1',sha=sha)
    e=dict(repository=dict(full_name=INFRA),action='created',sender=dict(login=OWNER),issue=dict(number=114,state='open',user=dict(login=OWNER)),comment=dict(id=1,author_association='OWNER',user=dict(login=OWNER),body=PREFIX+sha+' | '+TARGET+' | '+RESTORE))
    owner_request(e,c)
    readonly={**e,'comment':{**e['comment'],'body':READ_PREFIX+sha+' | '+TARGET+' | '+RESTORE}}
    owner_request(readonly,c,True)
    try:owner_request(readonly,c);raise AssertionError()
    except ValueError:pass
    try:owner_request(e,c,True);raise AssertionError()
    except ValueError:pass
    for key,value in [('actor','other'),('attempt','2'),('sha','b'*40)]:
        try:owner_request(e,{**c,key:value});raise AssertionError()
        except ValueError:pass
    p=dict(number=816,state='open',head=dict(sha=TARGET,repo=dict(full_name=REPO)),base=dict(ref='main',repo=dict(full_name=REPO)))
    verify_pr(p,dict(object=dict(sha=MAIN)))
    try:verify_pr({**p,'state':'closed'},dict(object=dict(sha=MAIN)));raise AssertionError()
    except ValueError:pass
    report=dict(mode='apply',approvedSha=TARGET,database='last132',approvalRef=APPROVAL,backupReference=BACKUP,ok=True,before=dict(manifestDigest=REGISTRY,ok=True,pending=[dict(migrationId=53,migrationKey=KEY,checksum=CHECKSUM)]),after=dict(manifestDigest=REGISTRY,ok=True,pending=[]),runReport=dict(database='last132',applied=[KEY],baselined=[],failures=[],ok=True))
    validate_report(report);parse_report(('safe prelude\n'+json.dumps(report)+'\n[db] All pools closed\n').encode())
    for variant in ({**report,'ok':False},{**report,'runReport':{**report['runReport'],'applied':[KEY,'other']}},{**report,'after':{**report['after'],'pending':[dict(migrationId=54)]}}):
        try:validate_report(variant);raise AssertionError()
        except ValueError:pass
    try:validate_receipt(b'{}');raise AssertionError()
    except ValueError:pass
    assert '--approved-migrations='+KEY in official_args() and '--mode=apply' in official_args()
    print('ROOT_053_SCOPE_AND_REPORT_NEGATIVE_FIXTURE=PASS')
    # Actual anonymous exact-candidate checkout and no-lifecycle dependency
    # installation, followed by the *non-operational* argument rejection path.
    with tempfile.TemporaryDirectory() as d:
        folder=Path(d);work=folder/'source';work.mkdir();home=folder/'home';home.mkdir()
        env=clean_env(home);tree=source_checkout(work,env);print('ROOT_053_FIXTURE_CHECKOUT=PASS',flush=True)
        node,tsx=deps(work,env);print('ROOT_053_FIXTURE_DEPS=PASS',flush=True)
        result=subprocess.run([node,str(tsx),'scripts/drvo/production-migration-control.ts','--mode=fixture-never-apply'],cwd=work,env=env,capture_output=True,timeout=120)
        if result.returncode==0 or b'--mode must be plan or apply.' not in result.stderr or not exact_sha(tree):raise ValueError()
        # Prove dotenv actual installed parser, without any real configuration.
        run([node,'-e','if(require("dotenv").parse(Buffer.from("DB_NAME=fixture")).DB_NAME!=="fixture")process.exit(1)'],work,env)
    print('ROOT_053_EXACT_SOURCE_AND_NO_LIFECYCLE_FIXTURE=PASS')

if __name__=='__main__':
    try:
        if sys.argv[1:]==['--fixture']:fixture()
        elif sys.argv[1:]==['--fixture-api']:
            verify_live_pr(os.environ.get('GH_TOKEN'));print('ROOT_053_AUTHENTICATED_PR_API_FIXTURE=PASS')
            verify_live_pr();print('ROOT_053_PUBLIC_PR_API_FIXTURE=PASS')
        elif sys.argv[1:]==['--launch']:launch()
        elif sys.argv[1:]==['--launch-readonly']:launch(True)
        elif len(sys.argv)==3 and sys.argv[1]=='--remote-readonly':readonly_remote(sys.argv[2])
        elif len(sys.argv)==4 and sys.argv[1]=='--remote':remote(*sys.argv[2:])
        else:raise ValueError()
    except Exception:
        print('CASHER_ROOT_053_REFUSED',flush=True)
        raise SystemExit(1)
