#!/usr/bin/env python3
"""Fixed historical 47302 approval-window config only; no SQL, restart, backups or arbitrary input."""
import base64, hashlib, json, os, re, shlex, subprocess, sys, tempfile, types, urllib.request
from datetime import datetime, timezone
from pathlib import Path

OWNER='tarek-saad-dev'
REPO=OWNER+'/drvo-infrastructure'
CASHER=OWNER+'/casher'
CORRECTION_PR=967
CORRECTION_HEAD='8f888109ebb4bca19df98d11233cb93a381d7773'
PREFIX='drvo casher historical-47302 | '
KEYS=('HISTORICAL_DEDUCTION_47302_APPLY_ENABLED','HISTORICAL_DEDUCTION_47302_APPROVED_PREVIEW_SHA256',
      'HISTORICAL_DEDUCTION_47302_PARTNER_REVIEW_SHA256','HISTORICAL_DEDUCTION_47302_APPROVAL_EXPIRES_AT')
HELPER=None
PARAMS=None
MARKER='HISTORICAL_47302_CONFIG_ATOMIC_WRITE_ENTERING_NO_RETRY'

def valid_sha(s,n):
 return isinstance(s,str) and re.fullmatch('[a-f0-9]{'+str(n)+'}',s) is not None

def validate(a):
 if not isinstance(a,dict) or set(a)!={'op','release','deploy','preview','review','expiry','approval'} or a['op'] not in ('activate','pause'):raise ValueError()
 if not valid_sha(a['release'],40) or not valid_sha(a['preview'],64) or not valid_sha(a['review'],64) or type(a['deploy']) is not int or a['deploy']<=0:raise ValueError()
 if not isinstance(a['approval'],str) or not re.fullmatch('[A-Za-z0-9_-]{8,100}',a['approval']):raise ValueError()
 if not isinstance(a['expiry'],str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z',a['expiry']):raise ValueError()
 dt=datetime.fromisoformat(a['expiry'].replace('Z','+00:00'))
 remain=(dt-datetime.now(timezone.utc)).total_seconds()
 if a['op']=='activate' and not 60<remain<=3600:raise ValueError()
 return a

def values(a):
 return dict(zip(KEYS,('true',a['preview'],a['review'],a['expiry'])))

def edit_config(raw,a):
 validate(a)
 if not isinstance(raw,bytes) or b'\0' in raw or b'\r' in raw.replace(b'\r\n',b''):raise ValueError()
 raw.decode('utf8')
 vals=values(a);seen=set();out=[];ending=b'\r\n' if b'\r\n' in raw else b'\n'
 for row in raw.splitlines(keepends=True):
  logical=row.rstrip(b'\r\n')
  m=re.match(rb'^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)(?![A-Za-z0-9_])',logical)
  key=m.group(1).decode() if m else None
  if key not in KEYS:out.append(row);continue
  if key in seen:raise ValueError()
  seen.add(key)
  if a['op']=='activate':
   if key!=KEYS[0] or logical!=key.encode()+b'=false':raise ValueError()
   out.append(key.encode()+b'=true'+row[len(logical):])
  else:
   if logical!=(key+'='+vals[key]).encode():raise ValueError()
   if key==KEYS[0]:out.append(key.encode()+b'=false'+row[len(logical):])
 if a['op']=='pause':
  if seen!=set(KEYS):raise ValueError()
  return b''.join(out)
 if raw and not raw.endswith(b'\n'):out.append(ending)
 out.extend((k+'='+v).encode()+ending for k,v in vals.items() if k not in seen)
 return b''.join(out)

def authorize(event,ctx):
 issue=event.get('issue',{});c=event.get('comment',{})
 if ctx.get('repo')!=REPO or ctx.get('ref')!='refs/heads/main' or ctx.get('actor')!=OWNER or ctx.get('trigger')!=OWNER or ctx.get('event')!='issue_comment' or ctx.get('attempt')!='1' or not valid_sha(ctx.get('sha'),40):raise ValueError()
 if event.get('repository',{}).get('full_name')!=REPO or event.get('sender',{}).get('login')!=OWNER or event.get('action')!='created' or issue.get('number')!=114 or issue.get('state')!='open' or issue.get('pull_request') is not None or issue.get('user',{}).get('login')!=OWNER or c.get('author_association')!='OWNER' or c.get('user',{}).get('login')!=OWNER or type(c.get('id')) is not int:raise ValueError()
 body=c.get('body','')
 if not isinstance(body,str) or not body.startswith(PREFIX):raise ValueError()
 parts=body[len(PREFIX):].split(' | ')
 if len(parts)!=8 or parts[0] not in ('ACTIVATE APPROVED 47302','PAUSE APPROVED 47302') or parts[1]!=ctx['sha'] or not re.fullmatch('[1-9][0-9]{0,15}',parts[3]):raise ValueError()
 op='activate' if parts[0]=='ACTIVATE APPROVED 47302' else 'pause'
 return validate(dict(op=op,release=parts[2],deploy=int(parts[3]),preview=parts[4],review=parts[5],expiry=parts[6],approval=parts[7]))

def api(path):
 if not re.fullmatch(r'/repos/tarek-saad-dev/casher/(?:commits/main|pulls/967|actions/runs/[0-9]+(?:/jobs)?|actions/workflows/deploy-vps\.yml/runs\?branch=main&per_page=10)',path):raise ValueError()
 with urllib.request.urlopen(urllib.request.Request('https://api.github.com'+path,headers={'Accept':'application/vnd.github+json','User-Agent':'DRVO exact historical correction stage'}),timeout=12) as r:
  data=r.read(5*1024*1024+1)
  if r.status!=200 or len(data)>5*1024*1024:raise ValueError()
  return json.loads(data)

def verify_release(a,read=api):
 validate(a);root='/repos/'+CASHER
 if read(root+'/commits/main').get('sha')!=a['release']:raise ValueError()
 pr=read(root+'/pulls/967')
 if pr.get('merged') is not True or pr.get('merge_commit_sha')!=a['release'] or pr.get('head',{}).get('sha')!=CORRECTION_HEAD or pr.get('head',{}).get('repo',{}).get('full_name')!=CASHER or pr.get('base',{}).get('ref')!='main':raise ValueError()
 run=read(root+'/actions/runs/'+str(a['deploy']))
 if run.get('head_sha')!=a['release'] or run.get('head_branch')!='main' or run.get('name')!='Deploy Casher to VPS' or run.get('status')!='completed' or run.get('conclusion')!='success':raise ValueError()
 jobs=read(root+'/actions/runs/'+str(a['deploy'])+'/jobs').get('jobs',[])
 job=[j for j in jobs if j.get('name')=='Deploy Production' and j.get('conclusion')=='success']
 if len(job)!=1 or not all(any(s.get('name')==k and s.get('conclusion')=='success' for s in job[0].get('steps',[])) for k in ('Deploy to VPS','Verify Production')):raise ValueError()
 latest=read(root+'/actions/workflows/deploy-vps.yml/runs?branch=main&per_page=10').get('workflow_runs',[])
 if not latest or any(x.get('status')!='completed' for x in latest) or latest[0].get('head_sha')!=a['release'] or latest[0].get('conclusion')!='success':raise ValueError()
 if read(root+'/commits/main').get('sha')!=a['release']:raise ValueError()

SEMANTIC=r"""
const fs=require('fs'),dotenv=require('dotenv'),x=JSON.parse(fs.readFileSync(0,'utf8'));
const before=dotenv.parse(Buffer.from(x.before,'base64')),after=dotenv.parse(Buffer.from(x.after,'base64'));
const target=new Set(x.keys);
for(const key of new Set([...Object.keys(before),...Object.keys(after)])){
 if(target.has(key)){
   if(Object.hasOwn(x.changed,key)){if(after[key]!==x.changed[key])process.exit(2);}
   else if(Object.hasOwn(after,key))process.exit(2);
 }else if(before[key]!==after[key])process.exit(2);
}
for(const key of Object.keys(x.changed))if(after[key]!==x.changed[key])process.exit(2);
for(const file of ['.env.production','.env.production.local']){
 let z={};try{z=dotenv.parse(fs.readFileSync(file));}catch(e){if(e.code!=='ENOENT')throw e;}
 for(const key of target)if(Object.hasOwn(z,key))process.exit(3);
}
const pid=x.pid;if(!Number.isSafeInteger(pid)||pid<1)process.exit(3);
const proc=fs.readFileSync('/proc/'+pid+'/environ');if(proc.length>1048576)process.exit(3);
for(const entry of proc.toString('utf8').split('\0'))if(target.has(entry.split('=')[0]))process.exit(3);
process.stdout.write('OK');
"""

def remote():
 a=validate(PARAMS);helper=HELPER
 if helper is None:raise ValueError()
 with helper.shared_deployment_lock() as check:
  pin={'releaseSha':a['release']}
  # Verify exact healthy runtime also for pause. Expiry remains a fail-safe.
  uid,pid=helper.runtime(pin,'activate')
  snaps=helper.snapshots(uid);before=snaps['.env.local'];new=edit_config(before[0],a)
  changed=values(a) if a['op']=='activate' else {KEYS[0]:'false'}
  req=dict(before=base64.b64encode(before[0]).decode(),after=base64.b64encode(new).decode(),keys=list(KEYS),changed=changed,pid=pid)
  if helper.as_app(['/usr/bin/node','-e',SEMANTIC],json.dumps(req))!='OK':raise ValueError()
  if helper.runtime(pin,'activate')!=(uid,pid) or helper.snapshots(uid)!=snaps:raise ValueError()
  check();validate(a)
  print(MARKER,flush=True)
  helper.atomic_flag(helper.APP/'.env.local',before,new,uid)
  check()
  print(json.dumps({'status':'HISTORICAL_47302_CONFIG_STAGED','operation':a['op'],'releaseSha':a['release'],'needsSanctionedDeploy':True,'unrelatedConfigPreserved':True}),flush=True)

def live():
 ctx={k:os.environ[v] for k,v in dict(repo='GITHUB_REPOSITORY',ref='GITHUB_REF',actor='GITHUB_ACTOR',trigger='GITHUB_TRIGGERING_ACTOR',event='GITHUB_EVENT_NAME',attempt='GITHUB_RUN_ATTEMPT',sha='GITHUB_SHA').items()}
 a=authorize(json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text()),ctx)
 verify_release(a)
 host=os.environ.pop('VPS_HOST');private=os.environ.pop('VPS_SSH_KEY');pinned=os.environ.pop('VPS_KNOWN_HOSTS')
 if not re.fullmatch('[A-Za-z0-9][A-Za-z0-9.-]*',host) or not private or not pinned:raise ValueError()
 os.umask(0o077)
 with tempfile.TemporaryDirectory() as d:
  key=Path(d)/'key';pins=Path(d)/'pins';key.write_text(private+'\n');pins.write_text(pinned+'\n');key.chmod(0o600);pins.chmod(0o600)
  helper=Path('tools/casher-member-cancellation-config-stage.py').read_text()
  source=Path(__file__).read_text().replace('HELPER=None',"HELPER=types.ModuleType('fixed_config_helpers')\nexec("+repr(helper)+",HELPER.__dict__)",1).replace('PARAMS=None','PARAMS='+repr(a),1)
  compile(source,'fixed_historical_correction_config','exec')
  cmd='admin python3 -B -c '+shlex.quote(source)+' --remote'
  verify_release(a)
  try:r=subprocess.run(['ssh','-T','-F','/dev/null','-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(pins),'-o','ConnectTimeout=12','-i',str(key),'drvo-automation@'+host,cmd],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,timeout=120)
  except (subprocess.TimeoutExpired,OSError):raise RuntimeError('unknown-no-retry') from None
  expected={'status':'HISTORICAL_47302_CONFIG_STAGED','operation':a['op'],'releaseSha':a['release'],'needsSanctionedDeploy':True,'unrelatedConfigPreserved':True}
  try:
   lines=r.stdout.splitlines()
   if r.returncode or len(lines)!=2 or lines[0]!=MARKER or json.loads(lines[1])!=expected:raise ValueError()
  except Exception:raise RuntimeError('unknown-no-retry') from None
  print(MARKER,flush=True);print(json.dumps(expected,sort_keys=True),flush=True)

if __name__=='__main__':
 try:
  if sys.argv[1:]==['--remote']:remote()
  elif sys.argv[1:]==['--live']:live()
  else:raise ValueError()
 except RuntimeError:
  print('HISTORICAL_47302_CONFIG_UNKNOWN_NO_RETRY',file=sys.stderr);raise SystemExit(1)
 except Exception:
  print('HISTORICAL_47302_CONFIG_REFUSED',file=sys.stderr);raise SystemExit(1)
