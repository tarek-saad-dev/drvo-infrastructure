#!/usr/bin/env python3
"""Fixed owner-approved VERIFYONLY of retained Casher backup. No new backup or restore."""
import hashlib,os,re,sys
from pathlib import Path
import casher_recovery_operator as recovery
PRIOR='3f464a0813960cf81b303394da4087e12a4cdcd8'
ORIGINAL='casher-20261225-owner-approved-one-new-backup'
def media_sql(path):
 if not re.fullmatch(r'/[A-Za-z0-9_./-]+/drvo-casher-private/casher-accounting-[0-9a-f]{32}\.bak',str(path)) or '..' in Path(path).parts:raise ValueError('invalid protected media identity')
 return 'RESTORE VERIFYONLY FROM DISK='+recovery.literal(str(path))+' WITH CHECKSUM;'
def verify(approval,infra,source,manifest,plan,plan_ref,registry,prior,original):
 if os.geteuid()!=0 or not recovery.exact_hex(infra,40) or prior!=PRIOR or original!=ORIGINAL or not re.fullmatch(r'[A-Za-z0-9_.:/-]{8,180}',approval):raise ValueError('invalid verified owner scope')
 recovery.check_binding(prior,source,manifest,plan,plan_ref,registry)
 recovery.protected(recovery.ROOT,0o700,True)
 recovery.verify_plan_receipt(prior,source,manifest,plan,plan_ref,registry)
 login=sys.stdin.readline().rstrip('\n');password=sys.stdin.readline().rstrip('\n')
 if not re.fullmatch(r'[A-Za-z0-9_.-]{1,128}',login) or not password or '\n' in password or '\r' in password:raise ValueError('invalid protected DBA input')
 q=lambda sql:recovery.sql_local(login,password,'master',sql)
 major,folder,size=recovery.source_metadata(q)
 if not folder.is_absolute() or folder.resolve()!=folder or not folder.is_dir():raise ValueError('invalid native folder')
 uid,gid=recovery.sql_service_identity(q,folder)
 child=recovery.private_storage(folder,uid,gid)
 recovery.verify_private_sql(q,child)
 path,out,age=recovery.retained_identity(child,source,plan,original,uid,gid)
 if q(recovery.retained_history_sql(path,age))!='1':raise ValueError('retained backup history unverified')
 original_hash=recovery.digest(path)
 # Native SQL verifies the existing backup media, without LOADHISTORY,
 # database restore, write to source, or issuing any BACKUP command.
 q(media_sql(path))
 if recovery.digest(path)!=original_hash:raise ValueError('retained backup changed')
 # Full isolated restore is still required. No recovery receipt is written.
 print('CASHER_RETAINED_MEDIA_VERIFYONLY_WITH_CHECKSUM=PASS')
 print('CASHER_FULL_ISOLATED_RESTORE_STILL_REQUIRED=YES')
if __name__=='__main__':
 try:
  if len(sys.argv)!=10:raise ValueError('fixed approved operation required')
  verify(*sys.argv[1:])
 except Exception:
  print('CASHER_RETAINED_MEDIA_NOT_VERIFIED',file=sys.stderr);sys.exit(1)
