#!/usr/bin/env python3
"""Owner-authenticated fixed Casher operator request parser; no credentials."""
import json,os,re,sys
from pathlib import Path

REPO='tarek-saad-dev/drvo-infrastructure'
OWNER='tarek-saad-dev'
ISSUE=114
FIELDS=('operation','approved_infra_sha','approval','approval_ref','candidate_sha','approved_manifest_digest','approved_registry_manifest_digest','accounting_manifest_digest','accounting_plan_digest','plan_approval_ref','registry_manifest_digest','prior_plan_infra_sha','original_recovery_approval_ref')
PHRASES={
 'provision':'APPROVE CASHER METADATA PRINCIPAL',
 'reconcile':'APPROVE CASHER METADATA RECONCILIATION',
 'plan':'APPROVE CASHER READ ONLY PLAN',
 'booking-cancel-check':'APPROVE CASHER READ ONLY BOOKING CANCELLATION SCHEMA',
 'booking-reschedule-check':'APPROVE CASHER READ ONLY BOOKING RESCHEDULE SCHEMA',
 'booking-reschedule-v2-check':'APPROVE CASHER READ ONLY BOOKING RESCHEDULE V2 SCHEMA',
 'prepare':'APPROVE CASHER RECOVERY PREPARE',
 'recovery':'APPROVE CASHER LAST132 BACKUP AND ISOLATED RESTORE',
 'diagnose':'APPROVE CASHER READ ONLY RECOVERY DIAGNOSTIC',
 'storage':'APPROVE CASHER PRIVATE BACKUP STORAGE',
 'existing':'APPROVE CASHER EXISTING BACKUP READ ONLY REVIEW',
 'resume':'APPROVE CASHER RESTORE EXISTING INTENT ONLY',
 'startup':'APPROVE CASHER ISOLATED ENGINE STARTUP DIAGNOSTIC',
}
OPS={'metadata':('provision','reconcile','plan','booking-cancel-check','booking-reschedule-check','booking-reschedule-v2-check'),'recovery':('prepare','recovery','diagnose','storage','existing','resume','startup')}
PREFIX={
 ('metadata','provision'):'drvo casher metadata provision',
 ('metadata','reconcile'):'drvo casher metadata reconcile',
 ('metadata','plan'):'drvo casher metadata plan',
 ('metadata','booking-cancel-check'):'drvo casher metadata booking-cancel-check',
 ('metadata','booking-reschedule-check'):'drvo casher metadata booking-reschedule-check',
 ('metadata','booking-reschedule-v2-check'):'drvo casher metadata booking-reschedule-v2-check',
 ('recovery','prepare'):'drvo casher recovery prepare',
 ('recovery','recovery'):'drvo casher recovery backup',
 ('recovery','diagnose'):'drvo casher recovery diagnose',
 ('recovery','storage'):'drvo casher recovery storage',
 ('recovery','existing'):'drvo casher recovery existing',
 ('recovery','resume'):'drvo casher recovery resume',
 ('recovery','startup'):'drvo casher recovery startup',
}
def deny():raise ValueError('CASHER_OPERATOR_REQUEST_REFUSED')
def hexof(value,n):return isinstance(value,str) and re.fullmatch('[0-9a-f]{'+str(n)+'}',value) is not None
def valid_ref(value):return isinstance(value,str) and re.fullmatch(r'[A-Za-z0-9_.:/-]{8,180}',value) is not None

def parse(family,event,context,pin):
 if family not in OPS or context.get('repository')!=REPO or context.get('ref')!='refs/heads/main' or context.get('actor')!=OWNER or context.get('triggering_actor')!=OWNER or not hexof(context.get('sha'),40):deny()
 if event.get('repository',{}).get('full_name')!=REPO or event.get('sender',{}).get('login')!=OWNER:deny()
 result={key:'' for key in FIELDS}
 if context.get('event_name')=='issue_comment':
  issue=event.get('issue',{});comment=event.get('comment',{})
  if context.get('run_attempt')!='1' or event.get('action')!='created' or issue.get('number')!=ISSUE or issue.get('state')!='open' or issue.get('pull_request') is not None or issue.get('user',{}).get('login')!=OWNER or comment.get('user',{}).get('login')!=OWNER or comment.get('author_association')!='OWNER' or type(comment.get('id')) is not int or comment['id']<=0:deny()
  body=comment.get('body')
  if not isinstance(body,str) or len(body)>1200 or '\r' in body or '\n' in body:deny()
  parts=body.split(' | ')
  op=next((o for o in OPS[family] if parts[0]==PREFIX[(family,o)]),None)
  if not op:deny()
  extra={'plan':('candidate_sha','approved_manifest_digest','approved_registry_manifest_digest'),
         'diagnose':('candidate_sha','accounting_manifest_digest','accounting_plan_digest','plan_approval_ref','registry_manifest_digest','prior_plan_infra_sha'),'storage':('candidate_sha','accounting_manifest_digest','accounting_plan_digest','plan_approval_ref','registry_manifest_digest','prior_plan_infra_sha'),'resume':('candidate_sha','accounting_manifest_digest','accounting_plan_digest','plan_approval_ref','registry_manifest_digest','prior_plan_infra_sha','original_recovery_approval_ref'),'recovery':('candidate_sha','accounting_manifest_digest','accounting_plan_digest','plan_approval_ref','registry_manifest_digest')}.get(op,())
  keys=('approval','approved_infra_sha','approval_ref')+extra
  if len(parts)!=1+len(keys):deny()
  result.update(zip(keys,parts[1:]));result['operation']=op
 elif context.get('event_name')=='workflow_dispatch':
  inputs=event.get('inputs')
  if not isinstance(inputs,dict) or any(k not in FIELDS or not isinstance(v,str) for k,v in inputs.items()):deny()
  result.update(inputs)
 else:deny()
 op=result['operation']
 if op not in OPS[family] or result['approval']!=PHRASES[op] or result['approved_infra_sha']!=context['sha'] or not valid_ref(result['approval_ref']):deny()
 extra={'plan':('candidate_sha','approved_manifest_digest','approved_registry_manifest_digest'),
        'diagnose':('candidate_sha','accounting_manifest_digest','accounting_plan_digest','plan_approval_ref','registry_manifest_digest','prior_plan_infra_sha'),'storage':('candidate_sha','accounting_manifest_digest','accounting_plan_digest','plan_approval_ref','registry_manifest_digest','prior_plan_infra_sha'),'resume':('candidate_sha','accounting_manifest_digest','accounting_plan_digest','plan_approval_ref','registry_manifest_digest','prior_plan_infra_sha','original_recovery_approval_ref'),'recovery':('candidate_sha','accounting_manifest_digest','accounting_plan_digest','plan_approval_ref','registry_manifest_digest')}.get(op,())
 if any(result[k] for k in FIELDS if k not in ('operation','approved_infra_sha','approval','approval_ref',*extra)):deny()
 if op=='plan':
  if not hexof(result['candidate_sha'],40) or not hexof(result['approved_manifest_digest'],64) or not hexof(result['approved_registry_manifest_digest'],64):deny()
  if (result['candidate_sha'],result['approved_manifest_digest'],result['approved_registry_manifest_digest'])!=(pin.get('sourceSha'),pin.get('bundleManifestDigest'),pin.get('registryManifestDigest')):deny()
 elif op in ('recovery','diagnose','storage','resume'):
  if op=='resume' and (result['prior_plan_infra_sha']!='3f464a0813960cf81b303394da4087e12a4cdcd8' or result['original_recovery_approval_ref']!='casher-20261225-owner-approved-one-new-backup'):deny()
  if op in ('diagnose','storage') and not hexof(result['prior_plan_infra_sha'],40):deny()
  if not hexof(result['candidate_sha'],40) or not hexof(result['accounting_manifest_digest'],64) or not hexof(result['accounting_plan_digest'],64) or not hexof(result['registry_manifest_digest'],64) or not valid_ref(result['plan_approval_ref']):deny()
  if (result['candidate_sha'],result['accounting_manifest_digest'],result['registry_manifest_digest'])!=(pin.get('sourceSha'),pin.get('bundleManifestDigest'),pin.get('registryManifestDigest')):deny()
 return result

def main():
 if len(sys.argv)!=2:deny()
 context={
  'repository':os.environ.get('GITHUB_REPOSITORY'),'ref':os.environ.get('GITHUB_REF'),
  'actor':os.environ.get('GITHUB_ACTOR'),'triggering_actor':os.environ.get('GITHUB_TRIGGERING_ACTOR'),
  'sha':os.environ.get('GITHUB_SHA'),'event_name':os.environ.get('GITHUB_EVENT_NAME'),
  'run_attempt':os.environ.get('GITHUB_RUN_ATTEMPT')
 }
 event=json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())
 pin=json.loads(Path('docs/casher-registry-manifest.json').read_text())
 result=parse(sys.argv[1],event,context,pin)
 with open(os.environ['GITHUB_OUTPUT'],'a',encoding='utf-8') as f:
  for key in FIELDS:f.write(key+'='+result[key]+'\n')
 print('CASHER_OPERATOR_REQUEST_AUTHORIZED')
if __name__=='__main__':
 try:main()
 except Exception:
  print('CASHER_OPERATOR_REQUEST_REFUSED',file=sys.stderr);sys.exit(1)
