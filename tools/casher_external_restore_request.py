#!/usr/bin/env python3
"""Credential-free dedicated owner issue request parser. No arbitrary SQL."""
import json,os,re
from pathlib import Path
OWNER='tarek-saad-dev';REPO='tarek-saad-dev/drvo-infrastructure';ISSUE=114
PREFIX='drvo casher external restore'
PHRASE='APPROVE CASHER RETAINED BACKUP TRANSFER TO EPHEMERAL GITHUB RUNNER AND RESTORE'
PRIOR='3f464a0813960cf81b303394da4087e12a4cdcd8'
ORIGINAL='casher-20261225-owner-approved-one-new-backup'
FIELDS=('approval','infra','approval_ref','source','manifest','plan','plan_ref','registry','prior','original')
def sha(s,n):return isinstance(s,str) and re.fullmatch('[0-9a-f]{'+str(n)+'}',s) is not None
def ref(s):return isinstance(s,str) and re.fullmatch(r'[A-Za-z0-9_.:/-]{8,180}',s) is not None
def parse(event,context,pin):
 issue=event.get('issue',{});comment=event.get('comment',{})
 if context.get('repository')!=REPO or context.get('ref')!='refs/heads/main' or context.get('actor')!=OWNER or context.get('trigger')!=OWNER or context.get('attempt')!='1' or context.get('event')!='issue_comment' or not sha(context.get('sha'),40):raise ValueError()
 if event.get('repository',{}).get('full_name')!=REPO or event.get('sender',{}).get('login')!=OWNER or event.get('action')!='created' or issue.get('number')!=ISSUE or issue.get('state')!='open' or issue.get('pull_request') is not None or issue.get('user',{}).get('login')!=OWNER or comment.get('author_association')!='OWNER' or comment.get('user',{}).get('login')!=OWNER or type(comment.get('id')) is not int or comment['id']<=0:raise ValueError()
 body=comment.get('body')
 if not isinstance(body,str) or len(body)>1200 or '\n' in body or '\r' in body:raise ValueError()
 p=body.split(' | ')
 if len(p)!=11 or p[0]!=PREFIX:raise ValueError()
 v=dict(zip(FIELDS,p[1:]))
 if v['approval']!=PHRASE or v['infra']!=context['sha'] or not ref(v['approval_ref']) or not ref(v['plan_ref']) or not sha(v['plan'],64) or v['prior']!=PRIOR or v['original']!=ORIGINAL:raise ValueError()
 if (v['source'],v['manifest'],v['registry'])!=(pin.get('sourceSha'),pin.get('bundleManifestDigest'),pin.get('registryManifestDigest')):raise ValueError()
 if not sha(v['source'],40) or not sha(v['manifest'],64) or not sha(v['registry'],64):raise ValueError()
 return v
if __name__=='__main__':
 try:
  c=dict(repository=os.environ['GITHUB_REPOSITORY'],ref=os.environ['GITHUB_REF'],actor=os.environ['GITHUB_ACTOR'],trigger=os.environ['GITHUB_TRIGGERING_ACTOR'],attempt=os.environ['GITHUB_RUN_ATTEMPT'],event=os.environ['GITHUB_EVENT_NAME'],sha=os.environ['GITHUB_SHA'])
  result=parse(json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text()),c,json.loads(Path('docs/casher-registry-manifest.json').read_text()))
  with open(os.environ['GITHUB_OUTPUT'],'a') as f:
   for k,v in result.items():f.write(k+'='+v+'\n')
  print('CASHER_EXTERNAL_RESTORE_OWNER_REQUEST_VERIFIED')
 except Exception:
  print('CASHER_EXTERNAL_RESTORE_OWNER_REQUEST_REFUSED');raise SystemExit(1)
