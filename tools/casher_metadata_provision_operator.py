#!/usr/bin/env python3
"""Fixed private metadata principal/PLAN operation. No candidate code, no business SQL."""
import base64,datetime,fcntl,hashlib,json,os,re,secrets,stat,subprocess,sys
from pathlib import Path
ROOT=Path('/etc/drvo-query-reader')
PLAN_ROOT=Path('/var/lib/drvo-casher-recovery')
LOGIN='drvo_casher_metadata_reader'
DB='last132'
ACTIVE=ROOT/'casher-metadata-reader.password'
PENDING=ROOT/'casher-metadata-reader.pending'
LOCK=ROOT/'casher-metadata-reader.lock'
CORE_BLOB='dac0c9d5195bc7d57ef2a5caee8609aac74932e1'
# These two strings are embedded by the reviewed infra workflow; no caller SQL.
GUARD_SQL=None
STATE_SQL=None
BOOKING_SQL=None
RESCHEDULE_SQL=None
RESCHEDULE_V2_SQL=None
RESCHEDULE_V2_SOURCE='bda454f32a9a3911c62d9a6265ff850b3d1ac9a0'
RESCHEDULE_V2_FIELDS=frozenset(["Bookings.BookingID","Bookings.BookingCode","Bookings.BranchID","Bookings.ClientID","Bookings.AssignedEmpID","Bookings.Status","Bookings.BookingDate","Bookings.StartTime","Bookings.EndTime","Bookings.PublicWorkDate","Bookings.PublicDayOffset","Bookings.AbsoluteStartUtc","Bookings.AbsoluteEndUtc","Bookings.Notes","Bookings.Source","Bookings.UpdatedAt","Bookings.QueueTicketID","Bookings.ConvertedInvID","Bookings.ConvertedInvType","Bookings.PublicCancelledAtUtc","BookingServices.BookingServiceID","BookingServices.BookingID","BookingServices.ProID","BookingServices.EmpID","BookingServices.Qty","BookingServices.Price","BookingServices.DurationMinutes","Location.LegacyBranchId","Location.TenantId","Location.Status","TblClient.ClientID","TblClient.TenantId","TblClient.Mobile","TblBranch.BranchID","TblBranch.BranchCode","TblBranch.IsActive","TblBranch.PublicBookingEnabled","TblBranch.LifecycleStatus","TblEmp.EmpID","TblEmp.TenantId","TblEmp.EmpName","TblEmp.Job","TblEmp.isActive","TblEmp.EmploymentType","TblEmp.IsAttendanceExempt","TblEmp.DefaultCheckInTime","TblEmp.DefaultCheckOutTime","TblEmpBranchAssignment.EmpID","TblEmpBranchAssignment.BranchID","TblEmpBranchAssignment.EffectiveFrom","TblEmpBranchAssignment.EffectiveTo","TblEmpBranchAssignment.IsActive","TblEmpBranchAssignment.CanReceiveBookings","TblPro.ProID","TblPro.TenantId","TblPro.ProName","TblPro.ProNameAr","TblPro.SPrice1","TblPro.DurationMinutes","TblPro.isDeleted","TblPro.ProType","TblPro.CatID","TblCat.CatID","TblCat.TenantId","TblCat.CatName","TblCat.CatType","TblEmpBranchWorkSchedule.ScheduleID","TblEmpBranchWorkSchedule.EmpID","TblEmpBranchWorkSchedule.BranchID","TblEmpBranchWorkSchedule.DayOfWeek","TblEmpBranchWorkSchedule.IsWorking","TblEmpBranchWorkSchedule.StartTime","TblEmpBranchWorkSchedule.EndTime","TblEmpBranchWorkSchedule.IsActive","TblEmpBranchWorkSchedule.EffectiveFrom","TblEmpBranchWorkSchedule.EffectiveTo","TblEmpTemporaryBranchTransfer.EmpID","TblEmpTemporaryBranchTransfer.FromBranchID","TblEmpTemporaryBranchTransfer.ToBranchID","TblEmpTemporaryBranchTransfer.WorkDate","TblEmpTemporaryBranchTransfer.IsActive","TblEmpTemporaryBranchTransfer.StartTime","TblEmpTemporaryBranchTransfer.EndTime","TblEmpScheduleOverrides.OverrideID","TblEmpScheduleOverrides.EmpID","TblEmpScheduleOverrides.OverrideDate","TblEmpScheduleOverrides.Type","TblEmpScheduleOverrides.StartTime","TblEmpScheduleOverrides.EndTime","TblEmpScheduleOverrides.Reason","TblEmpScheduleOverrides.IsActive","TblEmpScheduleOverrides.CreatedAt","TblEmpScheduleOverrides.CreatedBy","TblEmpAttendance.EmpID","TblEmpAttendance.WorkDate","TblEmpAttendance.Status","TblEmpAttendance.CheckInTime","TblEmpAttendance.CheckOutTime","TblEmpAttendance.ScheduledStartTime","TblEmpAttendance.ScheduledEndTime","TblEmpDailyAdjustment.AdjustmentID","TblEmpDailyAdjustment.BranchID","TblEmpDailyAdjustment.EmpID","TblEmpDailyAdjustment.BusinessDate","TblEmpDailyAdjustment.AdjustmentType","TblEmpDailyAdjustment.ReasonCode","TblEmpDailyAdjustment.ReasonText","TblEmpDailyAdjustment.Source","TblEmpDailyAdjustment.CreatedBy","TblEmpDailyAdjustment.CreatedAt","TblEmpDailyAdjustment.Version","TblEmpDailyAdjustment.IsActive","TblEmpDailyAdjustment.CancelledAt","TblEmpDailyAdjustmentWindow.AdjustmentWindowID","TblEmpDailyAdjustmentWindow.AdjustmentID","TblEmpDailyAdjustmentWindow.StartTime","TblEmpDailyAdjustmentWindow.EndTime","TblEmpDailyAdjustmentWindow.EndDayOffset","TblEmpDailyAdjustmentWindow.SortOrder","QueueBookingSettings.BranchID","QueueBookingSettings.SalonName","QueueBookingSettings.Timezone","QueueBookingSettings.Currency","QueueBookingSettings.BookingEnabled","QueueBookingSettings.AllowSpecificBarber","QueueBookingSettings.AllowNearestBarber","QueueBookingSettings.DefaultMode","QueueBookingSettings.SlotIntervalMinutes","QueueBookingSettings.MaxBookingDaysAhead","QueueBookingSettings.MinNoticeMinutes","QueueBookingSettings.DefaultServiceDurationMinutes","QueueBookingSettings.DefaultServiceMinutes","QueueTickets.QueueTicketID","QueueTickets.TicketCode","QueueTickets.TicketNumber","QueueTickets.Status","QueueTickets.EmpID","QueueTickets.ServiceStartedAt","QueueTickets.EstimatedStartTime","QueueTickets.QueueDate","QueueTickets.CreatedTime","QueueTickets.DurationMinutes","TblBookingHold.HoldID","TblBookingHold.BranchID","TblBookingHold.EmpID","TblBookingHold.StartAt","TblBookingHold.EndAt","TblBookingHold.Status","TblBookingHold.ExpiresAt","TblBookingHold.HoldKey","TblBookingAddonTransferRequest.BookingID","TblBookingAddonTransferRequest.RequestID","TblBookingAddonTransferRequest.StartAtUtc","TblBookingAddonTransferRequest.EndAtUtc","TblBookingAddonTransferRequest.AssignedEmpID","TblBookingAddonTransferRequest.Status","TblBookingCashierHandoff.BookingID","TblClientInventory.UsedBookingID","BookingOfferRedemption.BookingID","TblinvServHead.ClientID","TblinvServHead.BranchID","TblinvServHead.invType","TblinvServHead.invDate","TblBookingSlotClaim.ClaimID","TblBookingSlotClaim.EmpID","TblBookingSlotClaim.BranchID","TblBookingSlotClaim.AbsoluteSlotStartUtc","TblBookingSlotClaim.ClaimType","TblBookingSlotClaim.HoldToken","TblBookingSlotClaim.BookingID","TblBookingSlotClaim.OwnerKey","TblBookingSlotClaim.ExpiresAtUtc","TblBookingSlotClaim.CreatedAtUtc","TblPublicBookingRescheduleRequest.RescheduleRequestID","TblPublicBookingRescheduleRequest.IdempotencyKey","TblPublicBookingRescheduleRequest.RequestFingerprint","TblPublicBookingRescheduleRequest.BookingCode","TblPublicBookingRescheduleRequest.Status","TblPublicBookingRescheduleRequest.ResponseJson","TblPublicBookingRescheduleRequest.LastErrorCode","TblPublicBookingRescheduleRequest.NotificationSent","TblPublicBookingRescheduleRequest.CreatedAt","TblPublicBookingRescheduleRequest.CompletedAt","PlatformOutbox.Id","PlatformOutbox.TenantId","PlatformOutbox.AggregateType","PlatformOutbox.AggregateId","PlatformOutbox.EventType","PlatformOutbox.Payload","PlatformOutbox.IdempotencyKey","PlatformOutbox.CorrelationId","PlatformOutbox.OccurredAt","PlatformOutbox.Status","PlatformOutbox.Attempts","TenantAppEntitlement.TenantId","TenantAppEntitlement.AppCode","TenantAppEntitlement.Status","TenantAppEntitlement.Source","TenantAppEntitlement.InstalledAt","TenantAppEntitlement.DisabledAt"])
RESCHEDULE_V2_OPTIONAL_FIELDS=frozenset(["TblBranchExceptionalHours.ExceptionID","TblBranchExceptionalHours.BranchID","TblBranchExceptionalHours.BusinessDate","TblBranchExceptionalHours.IsClosed","TblBranchExceptionalHours.OpenTime","TblBranchExceptionalHours.CloseTime","TblBranchExceptionalHours.EndDayOffset","TblBranchExceptionalHours.IsActive","TblBranchExceptionalHours.CancelledAt"])
RESCHEDULE_V2_LEGACY_FIELDS=frozenset(["TblEmpDayOff.EmpID","TblEmpDayOff.OffDate","TblEmpDayOff.IsDeleted"])
RESCHEDULE_SOURCE='f06e7c43064b2441d876e5773997611ca3541a7e'
RESCHEDULE_FIELDS=frozenset(["Bookings.BookingID","Bookings.BookingCode","Bookings.BranchID","Bookings.ClientID","Bookings.AssignedEmpID","Bookings.Status","Bookings.BookingDate","Bookings.StartTime","Bookings.EndTime","Bookings.PublicWorkDate","Bookings.PublicDayOffset","Bookings.AbsoluteStartUtc","Bookings.AbsoluteEndUtc","Bookings.Notes","Bookings.Source","Bookings.UpdatedAt","Bookings.QueueTicketID","Bookings.ConvertedInvID","Bookings.ConvertedInvType","Bookings.PublicCancelledAtUtc","BookingServices.BookingServiceID","BookingServices.BookingID","BookingServices.ProID","BookingServices.EmpID","BookingServices.Qty","BookingServices.Price","BookingServices.DurationMinutes","Location.LegacyBranchId","Location.TenantId","Location.Status","TblClient.ClientID","TblClient.TenantId","TblClient.Mobile","TblBranch.BranchID","TblBranch.BranchCode","TblBranch.IsActive","TblBranch.PublicBookingEnabled","TblBranch.LifecycleStatus","TblEmp.EmpID","TblEmp.TenantId","TblEmp.EmpName","TblEmp.Job","TblEmp.isActive","TblEmp.EmploymentType","TblEmp.IsAttendanceExempt","TblEmp.DefaultCheckInTime","TblEmp.DefaultCheckOutTime","TblEmpBranchAssignment.EmpID","TblEmpBranchAssignment.BranchID","TblEmpBranchAssignment.EffectiveFrom","TblEmpBranchAssignment.EffectiveTo","TblEmpBranchAssignment.IsActive","TblEmpBranchAssignment.CanReceiveBookings","TblPro.ProID","TblPro.TenantId","TblPro.ProName","TblPro.ProNameAr","TblPro.SPrice1","TblPro.DurationMinutes","TblPro.isDeleted","TblPro.ProType","TblPro.CatID","TblCat.CatID","TblCat.TenantId","TblCat.CatName","TblCat.CatType","TblEmpBranchWorkSchedule.ScheduleID","TblEmpBranchWorkSchedule.EmpID","TblEmpBranchWorkSchedule.BranchID","TblEmpBranchWorkSchedule.DayOfWeek","TblEmpBranchWorkSchedule.IsWorking","TblEmpBranchWorkSchedule.StartTime","TblEmpBranchWorkSchedule.EndTime","TblEmpBranchWorkSchedule.IsActive","TblEmpBranchWorkSchedule.EffectiveFrom","TblEmpBranchWorkSchedule.EffectiveTo","TblEmpTemporaryBranchTransfer.EmpID","TblEmpTemporaryBranchTransfer.FromBranchID","TblEmpTemporaryBranchTransfer.ToBranchID","TblEmpTemporaryBranchTransfer.WorkDate","TblEmpTemporaryBranchTransfer.IsActive","TblEmpTemporaryBranchTransfer.StartTime","TblEmpTemporaryBranchTransfer.EndTime","TblEmpScheduleOverrides.OverrideID","TblEmpScheduleOverrides.EmpID","TblEmpScheduleOverrides.OverrideDate","TblEmpScheduleOverrides.Type","TblEmpScheduleOverrides.StartTime","TblEmpScheduleOverrides.EndTime","TblEmpScheduleOverrides.Reason","TblEmpScheduleOverrides.IsActive","TblEmpScheduleOverrides.CreatedAt","TblEmpScheduleOverrides.CreatedBy","TblEmpAttendance.EmpID","TblEmpAttendance.WorkDate","TblEmpAttendance.Status","TblEmpAttendance.CheckInTime","TblEmpAttendance.CheckOutTime","TblEmpAttendance.ScheduledStartTime","TblEmpAttendance.ScheduledEndTime","TblEmpDayOff.EmpID","TblEmpDayOff.OffDate","TblEmpDayOff.IsDeleted","TblEmpDailyAdjustment.AdjustmentID","TblEmpDailyAdjustment.BranchID","TblEmpDailyAdjustment.EmpID","TblEmpDailyAdjustment.BusinessDate","TblEmpDailyAdjustment.AdjustmentType","TblEmpDailyAdjustment.ReasonCode","TblEmpDailyAdjustment.ReasonText","TblEmpDailyAdjustment.Source","TblEmpDailyAdjustment.CreatedBy","TblEmpDailyAdjustment.CreatedAt","TblEmpDailyAdjustment.Version","TblEmpDailyAdjustment.IsActive","TblEmpDailyAdjustment.CancelledAt","TblEmpDailyAdjustmentWindow.AdjustmentWindowID","TblEmpDailyAdjustmentWindow.AdjustmentID","TblEmpDailyAdjustmentWindow.StartTime","TblEmpDailyAdjustmentWindow.EndTime","TblEmpDailyAdjustmentWindow.EndDayOffset","TblEmpDailyAdjustmentWindow.SortOrder","QueueBookingSettings.BranchID","QueueBookingSettings.SalonName","QueueBookingSettings.Timezone","QueueBookingSettings.Currency","QueueBookingSettings.BookingEnabled","QueueBookingSettings.AllowSpecificBarber","QueueBookingSettings.AllowNearestBarber","QueueBookingSettings.DefaultMode","QueueBookingSettings.SlotIntervalMinutes","QueueBookingSettings.MaxBookingDaysAhead","QueueBookingSettings.MinNoticeMinutes","QueueBookingSettings.DefaultServiceDurationMinutes","QueueBookingSettings.DefaultServiceMinutes","QueueTickets.QueueTicketID","QueueTickets.TicketCode","QueueTickets.TicketNumber","QueueTickets.Status","QueueTickets.EmpID","QueueTickets.ServiceStartedAt","QueueTickets.EstimatedStartTime","QueueTickets.QueueDate","QueueTickets.CreatedTime","QueueTicketServices.QueueTicketID","QueueTicketServices.DurationMinutes","TblBookingHold.HoldID","TblBookingHold.BranchID","TblBookingHold.EmpID","TblBookingHold.StartAt","TblBookingHold.EndAt","TblBookingHold.Status","TblBookingHold.ExpiresAt","TblBookingHold.HoldKey","TblBookingAddonTransferRequest.BookingID","TblBookingAddonTransferRequest.RequestID","TblBookingAddonTransferRequest.StartAtUtc","TblBookingAddonTransferRequest.EndAtUtc","TblBookingAddonTransferRequest.AssignedEmpID","TblBookingAddonTransferRequest.Status","TblBookingCashierHandoff.BookingID","TblClientInventory.UsedBookingID","BookingOfferRedemption.BookingID","TblinvServHead.ClientID","TblinvServHead.BranchID","TblinvServHead.invType","TblinvServHead.invDate","TblBookingSlotClaim.ClaimID","TblBookingSlotClaim.EmpID","TblBookingSlotClaim.BranchID","TblBookingSlotClaim.AbsoluteSlotStartUtc","TblBookingSlotClaim.ClaimType","TblBookingSlotClaim.HoldToken","TblBookingSlotClaim.BookingID","TblBookingSlotClaim.OwnerKey","TblBookingSlotClaim.ExpiresAtUtc","TblBookingSlotClaim.CreatedAtUtc","TblPublicBookingRescheduleRequest.RescheduleRequestID","TblPublicBookingRescheduleRequest.IdempotencyKey","TblPublicBookingRescheduleRequest.RequestFingerprint","TblPublicBookingRescheduleRequest.BookingCode","TblPublicBookingRescheduleRequest.Status","TblPublicBookingRescheduleRequest.ResponseJson","TblPublicBookingRescheduleRequest.LastErrorCode","TblPublicBookingRescheduleRequest.NotificationSent","TblPublicBookingRescheduleRequest.CreatedAt","TblPublicBookingRescheduleRequest.CompletedAt","PlatformOutbox.Id","PlatformOutbox.TenantId","PlatformOutbox.AggregateType","PlatformOutbox.AggregateId","PlatformOutbox.EventType","PlatformOutbox.Payload","PlatformOutbox.IdempotencyKey","PlatformOutbox.CorrelationId","PlatformOutbox.OccurredAt","PlatformOutbox.Status","PlatformOutbox.Attempts","TenantAppEntitlement.TenantId","TenantAppEntitlement.AppCode","TenantAppEntitlement.Status","TenantAppEntitlement.Source","TenantAppEntitlement.InstalledAt","TenantAppEntitlement.DisabledAt"])
RESCHEDULE_OPTIONAL_FIELDS=frozenset(["TblBranchExceptionalHours.ExceptionID","TblBranchExceptionalHours.BranchID","TblBranchExceptionalHours.BusinessDate","TblBranchExceptionalHours.IsClosed","TblBranchExceptionalHours.OpenTime","TblBranchExceptionalHours.CloseTime","TblBranchExceptionalHours.EndDayOffset","TblBranchExceptionalHours.IsActive","TblBranchExceptionalHours.CancelledAt"])
BOOKING_SOURCE='4e1ab6d906339e4f19d5535aa6b2f0204d4a3acc'
BOOKING_FIELDS=frozenset(["Bookings.BookingID","Bookings.BookingCode","Bookings.ClientID","Bookings.BranchID","Bookings.AssignedEmpID","Bookings.Status","Bookings.Source","Bookings.Notes","Bookings.BookingDate","Bookings.StartTime","Bookings.EndTime","Bookings.PublicWorkDate","Bookings.PublicDayOffset","Bookings.AbsoluteStartUtc","Bookings.AbsoluteEndUtc","Bookings.CancelledAt","Bookings.ConvertedInvID","Bookings.ConvertedInvType","Bookings.PublicCancelledAtUtc","Bookings.PublicCancellationReasonCode","Bookings.PublicCancellationReasonText","Bookings.PublicCancellationSource","Bookings.PublicCancellationRequestID","Bookings.UpdatedAt","Bookings.CancelReason","TblinvServHead.BranchID","TblinvServHead.ClientID","TblinvServHead.invDate","TblinvServHead.invType","TblClient.ClientID","TblClient.TenantId","TblClient.Mobile","Location.LegacyBranchId","Location.TenantId","Location.Status","BookingServices.BookingID","BookingServices.Price","BookingServices.Qty","TblClientInventory.UsedBookingID","BookingOfferRedemption.BookingID","TblBookingCashierHandoff.BookingID","TblBookingAddonTransferRequest.BookingID","TblBookingSlotClaim.BookingID","TblBookingSlotClaim.ClaimID","TblBookingSlotClaim.EmpID","TblBookingSlotClaim.BranchID","TblBookingSlotClaim.AbsoluteSlotStartUtc","TblBookingSlotClaim.ClaimType","TblBookingSlotClaim.HoldToken","TblBookingSlotClaim.ExpiresAtUtc","TblPublicBookingCancelRequest.CancelRequestID","TblPublicBookingCancelRequest.IdempotencyKey","TblPublicBookingCancelRequest.RequestFingerprint","TblPublicBookingCancelRequest.BookingCode","TblPublicBookingCancelRequest.Status","TblPublicBookingCancelRequest.ResponseJson","TblPublicBookingCancelRequest.LastErrorCode","TblPublicBookingCancelRequest.NotificationSent","TblPublicBookingCancelRequest.CreatedAt","TblPublicBookingCancelRequest.CompletedAt"])
def fail(msg):raise ValueError(msg)
def sha(s,n):return isinstance(s,str) and re.fullmatch('[0-9a-f]{'+str(n)+'}',s) is not None
def ref(s):return isinstance(s,str) and re.fullmatch(r'[A-Za-z0-9_.:/-]{8,180}',s) is not None
def protected(p,mode,directory=False):
 s=p.lstat()
 if s.st_uid!=0 or stat.S_IMODE(s.st_mode)!=mode or not (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode)):fail('unsafe credential path')
def query(login,password,db,statement,jsonmode=False):
 cmd=['/opt/mssql-tools18/bin/sqlcmd','-S','127.0.0.1,1433','-U',login,'-d',db,'-C','-b','-l','5','-t','20','-x','-r','1']
 cmd+=['-y','0','-w','65535'] if jsonmode else ['-h','-1','-W']
 r=subprocess.run(cmd,input='SET NOCOUNT ON;\n'+statement+'\nGO\n',text=True,capture_output=True,timeout=30,env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','SQLCMDPASSWORD':password})
 if r.returncode:fail('fixed metadata SQL failed')
 if not jsonmode:return r.stdout.strip()
 raw=''.join(r.stdout.splitlines()).strip();start=min((i for i in (raw.find('{'),raw.find('[')) if i>=0),default=-1)
 if start<0:fail('metadata JSON absent')
 return raw[start:]
def reader(password):
 if query(LOGIN,password,DB,GUARD_SQL)!='CASHER_METADATA_READER_VERIFIED':fail('effective grant guard failed')
def provisioning_sql(password):
 if not re.fullmatch(r'Casher!Aa9[0-9a-f]{48}',password):fail('invalid generated credential')
 return """SET XACT_ABORT ON;
 IF DB_NAME()<>N'master' THROW 51630,'Wrong instance context',1;
 IF DB_ID(N'last132') IS NULL OR SUSER_ID(N'drvo_casher_metadata_reader') IS NOT NULL THROW 51631,'Existing or absent target',1;
 IF EXISTS(SELECT 1 FROM last132.sys.database_principals WHERE name=N'drvo_casher_metadata_reader') THROW 51631,'Existing user',1;
 BEGIN TRANSACTION;
 CREATE LOGIN [drvo_casher_metadata_reader] WITH PASSWORD='"""+password+"""', DEFAULT_DATABASE=[last132], CHECK_POLICY=ON;
 USE [last132];
 CREATE USER [drvo_casher_metadata_reader] FOR LOGIN [drvo_casher_metadata_reader];
 GRANT CONNECT TO [drvo_casher_metadata_reader];
 GRANT VIEW DEFINITION TO [drvo_casher_metadata_reader];
 GRANT SELECT ON OBJECT::[dbo].[DrvoSchemaMigration] ([MigrationId],[MigrationKey],[Checksum]) TO [drvo_casher_metadata_reader];
 COMMIT TRANSACTION;
 SELECT N'CASHER_METADATA_PROVISIONED';"""
def assert_absent(p):
 if p.exists() or p.is_symlink():fail('existing credential state')
def promote():
 protected(PENDING,0o600);password=PENDING.read_text().strip();reader(password)
 if ACTIVE.exists() or ACTIVE.is_symlink():
  protected(ACTIVE,0o600)
  if not os.path.samefile(PENDING,ACTIVE):fail('active/pending mismatch')
 else:os.link(PENDING,ACTIVE,follow_symlinks=False)
 PENDING.unlink()
 fd=os.open(ROOT,os.O_RDONLY|os.O_DIRECTORY)
 try:os.fsync(fd)
 finally:os.close(fd)
def provision(admin_login,admin_password):
 assert_absent(ACTIVE);assert_absent(PENDING)
 if not re.fullmatch(r'[A-Za-z0-9_.-]{1,128}',admin_login) or not admin_password or '\n' in admin_password or '\r' in admin_password:fail('invalid administrator input')
 if query(admin_login,admin_password,'master',"SELECT CASE WHEN DB_ID(N'last132') IS NOT NULL AND SUSER_ID(N'drvo_casher_metadata_reader') IS NULL AND NOT EXISTS(SELECT 1 FROM last132.sys.database_principals WHERE name=N'drvo_casher_metadata_reader') THEN 1 ELSE 0 END;")!='1':fail('principal exists or target unavailable')
 password='Casher!Aa9'+secrets.token_hex(24)
 with PENDING.open('x') as f:
  os.chmod(PENDING,0o600);f.write(password+'\n');f.flush();os.fsync(f.fileno())
 fd=os.open(ROOT,os.O_RDONLY|os.O_DIRECTORY)
 try:os.fsync(fd)
 finally:os.close(fd)
 if query(admin_login,admin_password,'master',provisioning_sql(password))!='CASHER_METADATA_PROVISIONED':fail('provisioning not verified')
 promote()
def plan_digest(state,source,manifest):
 if not sha(source,40) or not sha(manifest,64):fail('invalid candidate identity')
 if list(state)!=['objects','ledgerColumns','ledgerChecks','ledgerIndexes','receiptPresent'] or state['objects'] or state['receiptPresent']:fail('partial/existing accounting schema')
 cols={r['name'] for r in state['ledgerColumns']}
 if not set('ID EmpID BranchID EntryDate EntryDirection EntryReason Amount PayrollMonth RefType RefID CashMoveID AttendanceID Notes IsVoided CreatedByUserID CreatedAt'.split())<=cols:fail('baseline columns missing')
 reasons=state['ledgerChecks']; reason=next((r for r in reasons if r['name']=='CK_TblEmpLedgerEntry_EntryReason'),None)
 if not reason or reason['is_disabled'] or reason['is_not_trusted'] or not reason['definition'] or 'product_target' in reason['definition'].lower() or any(r['name']=='CK_ProductTargetLedgerReasonBinding' for r in reasons):fail('baseline reason constraint mismatch')
 groups={}
 for row in state['ledgerIndexes']:
  filter=re.sub(r'[\[\]()\s]','',(row['filter_definition'] or '').lower())
  if row['is_unique'] and not row['is_disabled'] and row['has_filter'] and row['key_ordinal']>0 and all(s in filter for s in ['isvoided=0','reftypeisnotnull','refidisnotnull']):
   groups.setdefault(row['name'],set()).add(row['column_name'])
 if not any({'RefType','RefID','EntryReason'}<=s for s in groups.values()):fail('baseline index mismatch')
 body=dict(key='casher-accounting-additive-v1',database=DB,sourceSha=source,manifestDigest=manifest,state=state,status='ready-to-apply')
 return hashlib.sha256(json.dumps(body,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
def registry_evidence(document,source,registry_digest,rows):
 if not sha(registry_digest,64) or not isinstance(document,dict) or document.get('sourceSha')!=source:fail('registry manifest source mismatch')
 entries=document['manifest'];legacy=document.get('legacyChecksums',{})
 if hashlib.sha256(json.dumps(entries,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()!=registry_digest:fail('registry manifest digest mismatch')
 byid={e['migrationId']:e for e in entries};bykey={e['migrationKey']:e for e in entries}
 if len(entries)!=len(byid) or len(entries)!=len(bykey) or list(byid)!=sorted(byid):fail('invalid candidate registry manifest')
 if any(key not in bykey or not isinstance(values,list) or not all(sha(value,64) for value in values) for key,values in legacy.items()):fail('invalid legacy checksum proof')
 seen=set()
 for row in rows:
  entry=byid.get(row['MigrationId'])
  if not entry or entry['migrationKey']!=row['MigrationKey'] or row['MigrationKey'] in seen or row['Checksum'] not in [entry['checksum'],*legacy.get(row['MigrationKey'],[])]:fail('applied registry identity or checksum mismatch')
  seen.add(row['MigrationKey'])
 pending=[e for e in entries if e['migrationKey'] not in seen]
 if len(pending)!=1 or pending[0]['migrationId']!=53 or pending[0]['migrationKey']!='casher-accounting-additive-v1':fail('unexpected pending migration list')
 return dict(registryManifestDigest=registry_digest,pendingMigrationId=53,pendingMigrationKey='casher-accounting-additive-v1',registeredRowsDigest=hashlib.sha256(json.dumps(rows,ensure_ascii=False,separators=(',',':')).encode()).hexdigest())
def plan(infra,source,manifest,approval,registry_digest,registry_encoded):
 if not sha(infra,40) or not ref(approval):fail('invalid PLAN approval')
 protected(ACTIVE,0o600);password=ACTIVE.read_text().strip();reader(password)
 state=json.loads(query(LOGIN,password,DB,STATE_SQL,True))
 digest=plan_digest(state,source,manifest)
 if len(registry_encoded)>100000:fail('registry manifest too large')
 document=json.loads(base64.b64decode(registry_encoded,validate=True))
 rows=json.loads(query(LOGIN,password,DB,'DECLARE @rows nvarchar(max)=(SELECT MigrationId,MigrationKey,Checksum FROM dbo.DrvoSchemaMigration ORDER BY MigrationId FOR JSON PATH,INCLUDE_NULL_VALUES); SELECT @rows AS result;',True))
 registry=registry_evidence(document,source,registry_digest,rows)
 result=dict(status='ready-to-apply',database=DB,infraSha=infra,accountingSourceSha=source,accountingManifestDigest=manifest,accountingPlanDigest=digest,planApprovalRef=approval,verifiedAtUtc=datetime.datetime.now(datetime.timezone.utc).isoformat(),**registry)
 if not PLAN_ROOT.exists() and not PLAN_ROOT.is_symlink():PLAN_ROOT.mkdir(mode=0o700)
 protected(PLAN_ROOT,0o700,True)
 receipt=PLAN_ROOT/('plan-'+source+'-'+manifest+'-'+digest+'.json')
 # Same exact evidence may be refreshed only by a new explicit owner PLAN action.
 tmp=PLAN_ROOT/('plan-pending-'+secrets.token_hex(16))
 with tmp.open('x') as f:
  os.chmod(tmp,0o600);json.dump(result,f,sort_keys=True,separators=(',',':'));f.flush();os.fsync(f.fileno())
 if receipt.exists() or receipt.is_symlink():protected(receipt,0o600)
 os.replace(tmp,receipt)
 print(json.dumps(result,sort_keys=True))
def parse_booking_schema_result(raw):
 if not isinstance(raw,str) or len(raw)>15000:fail('invalid booking metadata result')
 result=json.loads(raw)
 if not isinstance(result,dict) or set(result)!= {'ready','uniqueKeyReady','issues'}:fail('invalid booking metadata result shape')
 ready=result['ready'];key=result['uniqueKeyReady'];issues=result['issues']
 if type(ready) is not bool or type(key) is not bool or not isinstance(issues,list) or len(issues)>len(BOOKING_FIELDS):fail('invalid booking metadata result types')
 seen=set()
 for issue in issues:
  if not isinstance(issue,dict) or set(issue)!={'TableName','ColumnName','State'} or not all(isinstance(v,str) for v in issue.values()):fail('invalid booking metadata label')
  label=issue['TableName']+'.'+issue['ColumnName']
  if label not in BOOKING_FIELDS or label in seen or issue['State'] not in ('MISSING','INCOMPATIBLE'):fail('invalid booking metadata label')
  seen.add(label)
 if ready!=(key and not issues):fail('inconsistent booking metadata readiness')
 return result

def booking_schema_check(infra,approval):
 if not sha(infra,40) or not ref(approval) or not isinstance(BOOKING_SQL,str):fail('invalid booking metadata approval')
 # Read-only operation, no provisioning or writable lock creation.
 protected(ROOT,0o700,True);protected(LOCK,0o600);protected(ACTIVE,0o600)
 fd=os.open(LOCK,os.O_RDONLY|os.O_NOFOLLOW)
 try:
  protected(LOCK,0o600);fcntl.flock(fd,fcntl.LOCK_SH|fcntl.LOCK_NB)
  protected(ACTIVE,0o600)
  password=ACTIVE.read_text().strip()
  if not password or '\\n' in password or '\\r' in password:fail('invalid metadata credential')
  result=parse_booking_schema_result(query(LOGIN,password,DB,BOOKING_SQL,True))
  print(json.dumps(dict(infraSha=infra,casherContractSha=BOOKING_SOURCE,**result),sort_keys=True,separators=(',',':')))
  if not result['ready']:fail('booking metadata not ready')
 finally:os.close(fd)

def parse_reschedule_schema_result(raw):
 if not isinstance(raw,str) or len(raw)>45000:fail('invalid reschedule metadata result')
 result=json.loads(raw)
 expected={'ready','claimKeyReady','receiptKeyReady','exceptionalHoursReady','issues','exceptionalHoursIssues'}
 if not isinstance(result,dict) or set(result)!=expected:fail('invalid reschedule metadata result shape')
 for flag in ('ready','claimKeyReady','receiptKeyReady','exceptionalHoursReady'):
  if type(result[flag]) is not bool:fail('invalid reschedule metadata result types')
 for key,allowed in (('issues',RESCHEDULE_FIELDS),('exceptionalHoursIssues',RESCHEDULE_OPTIONAL_FIELDS)):
  issues=result[key]
  if not isinstance(issues,list) or len(issues)>len(allowed):fail('invalid reschedule metadata result types')
  seen=set()
  for issue in issues:
   if not isinstance(issue,dict) or set(issue)!={'TableName','ColumnName','State'} or not all(isinstance(v,str) for v in issue.values()):fail('invalid reschedule metadata label')
   label=issue['TableName']+'.'+issue['ColumnName']
   if label not in allowed or label in seen or issue['State'] not in ('MISSING','INCOMPATIBLE'):fail('invalid reschedule metadata label')
   seen.add(label)
 if result['ready']!=(result['claimKeyReady'] and result['receiptKeyReady'] and not result['issues']):fail('inconsistent reschedule core readiness')
 if result['exceptionalHoursReady']!=(not result['exceptionalHoursIssues']):fail('inconsistent reschedule exceptional-hours readiness')
 return result

def reschedule_schema_check(infra,approval):
 if not sha(infra,40) or not ref(approval) or not isinstance(RESCHEDULE_SQL,str):fail('invalid reschedule metadata approval')
 protected(ROOT,0o700,True);protected(LOCK,0o600);protected(ACTIVE,0o600)
 fd=os.open(LOCK,os.O_RDONLY|os.O_NOFOLLOW)
 try:
  protected(LOCK,0o600);fcntl.flock(fd,fcntl.LOCK_SH|fcntl.LOCK_NB)
  protected(ACTIVE,0o600)
  password=ACTIVE.read_text().strip()
  if not password or '\\n' in password or '\\r' in password:fail('invalid metadata credential')
  result=parse_reschedule_schema_result(query(LOGIN,password,DB,RESCHEDULE_SQL,True))
  print(json.dumps(dict(infraSha=infra,casherContractSha=RESCHEDULE_SOURCE,**result),sort_keys=True,separators=(',',':')))
  if not result['ready']:fail('reschedule core metadata not ready')
 finally:os.close(fd)

def parse_reschedule_v2_schema_result(raw):
 if not isinstance(raw,str) or len(raw)>45000:fail('invalid reschedule v2 metadata result')
 result=json.loads(raw)
 expected={'ready','claimKeyReady','receiptKeyReady','exceptionalHoursReady','legacyDayOffState','issues','exceptionalHoursIssues','legacyDayOffIssues'}
 if not isinstance(result,dict) or set(result)!=expected:fail('invalid reschedule v2 metadata result shape')
 for flag in ('ready','claimKeyReady','receiptKeyReady','exceptionalHoursReady'):
  if type(result[flag]) is not bool:fail('invalid reschedule v2 metadata result types')
 if result['legacyDayOffState'] not in ('present','absent','invalid'):fail('invalid reschedule v2 legacy state')
 for key,allowed in (('issues',RESCHEDULE_V2_FIELDS),('exceptionalHoursIssues',RESCHEDULE_V2_OPTIONAL_FIELDS),('legacyDayOffIssues',RESCHEDULE_V2_LEGACY_FIELDS)):
  issues=result[key]
  if not isinstance(issues,list) or len(issues)>len(allowed):fail('invalid reschedule v2 metadata result types')
  seen=set()
  for issue in issues:
   if not isinstance(issue,dict) or set(issue)!={'TableName','ColumnName','State'} or not all(isinstance(v,str) for v in issue.values()):fail('invalid reschedule v2 metadata label')
   label=issue['TableName']+'.'+issue['ColumnName']
   if label not in allowed or label in seen or issue['State'] not in ('MISSING','INCOMPATIBLE'):fail('invalid reschedule v2 metadata label')
   seen.add(label)
 if result['ready']!=(result['claimKeyReady'] and result['receiptKeyReady'] and not result['issues'] and result['legacyDayOffState'] in ('present','absent')):fail('inconsistent reschedule v2 core readiness')
 if result['exceptionalHoursReady']!=(not result['exceptionalHoursIssues']):fail('inconsistent reschedule v2 exceptional-hours readiness')
 if (result['legacyDayOffState'] in ('present','absent') and result['legacyDayOffIssues']) or (result['legacyDayOffState']=='invalid' and not result['legacyDayOffIssues']):fail('inconsistent reschedule v2 legacy state')
 return result

def reschedule_v2_schema_check(infra,approval):
 if not sha(infra,40) or not ref(approval) or not isinstance(RESCHEDULE_V2_SQL,str):fail('invalid reschedule v2 metadata approval')
 protected(ROOT,0o700,True);protected(LOCK,0o600);protected(ACTIVE,0o600)
 fd=os.open(LOCK,os.O_RDONLY|os.O_NOFOLLOW)
 try:
  protected(LOCK,0o600);fcntl.flock(fd,fcntl.LOCK_SH|fcntl.LOCK_NB)
  protected(ACTIVE,0o600)
  password=ACTIVE.read_text().strip()
  if not password or '\\n' in password or '\\r' in password:fail('invalid metadata credential')
  result=parse_reschedule_v2_schema_result(query(LOGIN,password,DB,RESCHEDULE_V2_SQL,True))
  print(json.dumps(dict(infraSha=infra,casherContractSha=RESCHEDULE_V2_SOURCE,**result),sort_keys=True,separators=(',',':')))
  if not result['ready']:fail('reschedule v2 core metadata not ready')
 finally:os.close(fd)

def main():
 if os.geteuid()!=0:fail('root operator required')
 os.umask(0o077)
 if len(sys.argv)>1 and sys.argv[1]=='booking-reschedule-v2-check':
  if len(sys.argv)!=4:fail('invalid reschedule v2 metadata operation')
  reschedule_v2_schema_check(*sys.argv[2:]);return
 if len(sys.argv)>1 and sys.argv[1]=='booking-reschedule-check':
  if len(sys.argv)!=4:fail('invalid reschedule metadata operation')
  reschedule_schema_check(*sys.argv[2:]);return
 if len(sys.argv)>1 and sys.argv[1]=='booking-cancel-check':
  if len(sys.argv)!=4:fail('invalid booking metadata operation')
  booking_schema_check(*sys.argv[2:]);return
 if not ROOT.exists() and not ROOT.is_symlink():ROOT.mkdir(mode=0o700)
 protected(ROOT,0o700,True)
 fd=os.open(LOCK,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
 try:
  protected(LOCK,0o600);fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
  op=sys.argv[1]
  if op=='provision' and len(sys.argv)==3 and ref(sys.argv[2]):
   provision(sys.stdin.readline().rstrip('\n'),sys.stdin.readline().rstrip('\n'));print('CASHER_METADATA_PROVISION_VERIFIED')
  elif op=='reconcile' and len(sys.argv)==3 and ref(sys.argv[2]):
   promote();print('CASHER_METADATA_RECONCILED')
  elif op=='plan' and len(sys.argv)==8:plan(*sys.argv[2:])
  else:fail('invalid fixed operation')
 finally:os.close(fd)
if __name__=='__main__':
 try:main()
 except Exception:print('CASHER_METADATA_OPERATION_REFUSED',file=sys.stderr);sys.exit(1)
