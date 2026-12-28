-- Fixed owner-gated catalog query; PR draft must not be dispatched until reviewed and merged.
-- Source Casher #921 4e1ab6d906339e4f19d5535aa6b2f0204d4a3acc.
-- Existing scoped principal only. No application data query or change.
SET NOCOUNT ON;
IF DB_NAME()<>N'last132' OR ORIGINAL_LOGIN()<>N'drvo_casher_metadata_reader' OR USER_NAME()<>N'drvo_casher_metadata_reader' THROW 51610,'Reader identity mismatch',1;
IF HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','VIEW DEFINITION')<>1 THROW 51611,'Metadata visibility missing',1;
IF EXISTS(SELECT 1 FROM sys.user_token WHERE type=N'DATABASE ROLE' AND name<>N'public')
 OR EXISTS(SELECT 1 FROM sys.login_token WHERE type=N'SERVER ROLE' AND name<>N'public') THROW 51612,'Unexpected role membership',1;
IF EXISTS(SELECT 1 FROM sys.fn_my_permissions(NULL,'DATABASE') WHERE permission_name NOT IN(N'CONNECT',N'VIEW DEFINITION',N'VIEW SECURITY DEFINITION',N'VIEW PERFORMANCE DEFINITION',N'VIEW ANY COLUMN ENCRYPTION KEY DEFINITION',N'VIEW ANY COLUMN MASTER KEY DEFINITION')) THROW 51613,'Unexpected database privilege',1;
IF EXISTS(SELECT 1 FROM sys.fn_my_permissions(NULL,'SERVER') WHERE permission_name NOT IN(N'CONNECT SQL',N'VIEW ANY DATABASE')) THROW 51614,'Unexpected server privilege',1;
IF EXISTS(SELECT 1 FROM sys.database_permissions p JOIN sys.user_token t ON t.principal_id=p.grantee_principal_id WHERE p.state IN('G','W') AND p.grantee_principal_id<>DATABASE_PRINCIPAL_ID(N'public') AND NOT((p.class=0 AND p.permission_name IN(N'CONNECT',N'VIEW DEFINITION') AND p.state='G') OR (p.class=1 AND p.major_id=OBJECT_ID(N'dbo.DrvoSchemaMigration',N'U') AND p.minor_id>0 AND COL_NAME(p.major_id,p.minor_id) IN(N'MigrationId',N'MigrationKey',N'Checksum') AND p.permission_name=N'SELECT' AND p.state='G'))) THROW 51615,'Unexpected direct/object grant',1;
IF EXISTS(SELECT 1 FROM sys.database_permissions p WHERE p.grantee_principal_id=DATABASE_PRINCIPAL_ID(N'public') AND p.state IN('G','W') AND ((p.class=1 AND EXISTS(SELECT 1 FROM sys.objects o WHERE o.object_id=p.major_id AND o.is_ms_shipped=0)) OR (p.class=3 AND p.major_id=SCHEMA_ID(N'dbo')))) THROW 51619,'Unexpected public business/schema grant',1;
IF EXISTS(SELECT 1 FROM sys.tables t JOIN sys.schemas s ON s.schema_id=t.schema_id WHERE t.is_ms_shipped=0 AND ((t.object_id<>OBJECT_ID(N'dbo.DrvoSchemaMigration',N'U') AND HAS_PERMS_BY_NAME(QUOTENAME(s.name)+'.'+QUOTENAME(t.name),'OBJECT','SELECT')=1) OR HAS_PERMS_BY_NAME(QUOTENAME(s.name)+'.'+QUOTENAME(t.name),'OBJECT','INSERT')=1 OR HAS_PERMS_BY_NAME(QUOTENAME(s.name)+'.'+QUOTENAME(t.name),'OBJECT','UPDATE')=1 OR HAS_PERMS_BY_NAME(QUOTENAME(s.name)+'.'+QUOTENAME(t.name),'OBJECT','DELETE')=1 OR HAS_PERMS_BY_NAME(QUOTENAME(s.name)+'.'+QUOTENAME(t.name),'OBJECT','ALTER')=1)) THROW 51616,'Unexpected table permission',1;
IF EXISTS(SELECT 1 FROM sys.databases WHERE database_id>4 AND name<>DB_NAME() AND HAS_DBACCESS(name)=1) THROW 51617,'Unexpected cross database access',1;
IF OBJECT_ID(N'dbo.DrvoSchemaMigration',N'U') IS NULL OR (SELECT COUNT(*) FROM sys.columns WHERE object_id=OBJECT_ID(N'dbo.DrvoSchemaMigration',N'U') AND name IN(N'MigrationId',N'MigrationKey',N'Checksum'))<>3 THROW 51620,'Registry metadata unavailable',1;
IF EXISTS(SELECT 1 FROM sys.columns c WHERE c.object_id=OBJECT_ID(N'dbo.DrvoSchemaMigration',N'U') AND ((c.name IN(N'MigrationId',N'MigrationKey',N'Checksum') AND ISNULL(HAS_PERMS_BY_NAME(N'dbo.DrvoSchemaMigration','OBJECT','SELECT',c.name,'COLUMN'),0)<>1) OR (c.name NOT IN(N'MigrationId',N'MigrationKey',N'Checksum') AND HAS_PERMS_BY_NAME(N'dbo.DrvoSchemaMigration','OBJECT','SELECT',c.name,'COLUMN')=1))) THROW 51621,'Registry column grant mismatch',1;
-- Receipt-independent because cancellation is unrelated to accounting apply.
-- Fail closed on any missing or incompatible metadata.
;WITH required(TableName,ColumnName,TypeName,MaxLength,Scale,IsNullable,IsIdentity) AS (
 SELECT * FROM (VALUES
  (N'Bookings',N'BookingID',NULL,NULL,NULL,NULL,NULL),
  (N'Bookings',N'BookingCode',NULL,NULL,NULL,NULL,NULL),
  (N'Bookings',N'ClientID',NULL,NULL,NULL,NULL,NULL),
  (N'Bookings',N'BranchID',NULL,NULL,NULL,NULL,NULL),
  (N'Bookings',N'AssignedEmpID',NULL,NULL,NULL,NULL,NULL),
  (N'Bookings',N'Status',NULL,NULL,NULL,NULL,NULL),
  (N'Bookings',N'Source',NULL,NULL,NULL,NULL,NULL),
  (N'Bookings',N'Notes',NULL,NULL,NULL,NULL,NULL),
  (N'Bookings',N'BookingDate',NULL,NULL,NULL,NULL,NULL),
  (N'Bookings',N'StartTime',NULL,NULL,NULL,NULL,NULL),
  (N'Bookings',N'EndTime',NULL,NULL,NULL,NULL,NULL),
  (N'Bookings',N'PublicWorkDate',NULL,NULL,NULL,NULL,NULL),
  (N'Bookings',N'PublicDayOffset',NULL,NULL,NULL,NULL,NULL),
  (N'Bookings',N'AbsoluteStartUtc',NULL,NULL,NULL,NULL,NULL),
  (N'Bookings',N'AbsoluteEndUtc',NULL,NULL,NULL,NULL,NULL),
  (N'Bookings',N'CancelledAt',NULL,NULL,NULL,NULL,NULL),
  (N'Bookings',N'ConvertedInvID',NULL,NULL,NULL,NULL,NULL),
  (N'Bookings',N'ConvertedInvType',NULL,NULL,NULL,NULL,NULL),
  (N'Bookings',N'PublicCancelledAtUtc',NULL,NULL,NULL,NULL,NULL),
  (N'Bookings',N'PublicCancellationReasonCode',NULL,NULL,NULL,NULL,NULL),
  (N'Bookings',N'PublicCancellationReasonText',NULL,NULL,NULL,NULL,NULL),
  (N'Bookings',N'PublicCancellationSource',NULL,NULL,NULL,NULL,NULL),
  (N'Bookings',N'PublicCancellationRequestID',NULL,NULL,NULL,NULL,NULL),
  (N'Bookings',N'UpdatedAt',NULL,NULL,NULL,NULL,NULL),
  (N'Bookings',N'CancelReason',NULL,NULL,NULL,NULL,NULL),
  (N'TblinvServHead',N'BranchID',NULL,NULL,NULL,NULL,NULL),
  (N'TblinvServHead',N'ClientID',NULL,NULL,NULL,NULL,NULL),
  (N'TblinvServHead',N'invDate',NULL,NULL,NULL,NULL,NULL),
  (N'TblinvServHead',N'invType',NULL,NULL,NULL,NULL,NULL),
  (N'TblClient',N'ClientID',NULL,NULL,NULL,NULL,NULL),
  (N'TblClient',N'TenantId',NULL,NULL,NULL,NULL,NULL),
  (N'TblClient',N'Mobile',NULL,NULL,NULL,NULL,NULL),
  (N'Location',N'LegacyBranchId',NULL,NULL,NULL,NULL,NULL),
  (N'Location',N'TenantId',NULL,NULL,NULL,NULL,NULL),
  (N'Location',N'Status',NULL,NULL,NULL,NULL,NULL),
  (N'BookingServices',N'BookingID',NULL,NULL,NULL,NULL,NULL),
  (N'BookingServices',N'Price',NULL,NULL,NULL,NULL,NULL),
  (N'BookingServices',N'Qty',NULL,NULL,NULL,NULL,NULL),
  (N'TblClientInventory',N'UsedBookingID',NULL,NULL,NULL,NULL,NULL),
  (N'BookingOfferRedemption',N'BookingID',NULL,NULL,NULL,NULL,NULL),
  (N'TblBookingCashierHandoff',N'BookingID',NULL,NULL,NULL,NULL,NULL),
  (N'TblBookingAddonTransferRequest',N'BookingID',NULL,NULL,NULL,NULL,NULL),
  (N'TblBookingSlotClaim',N'BookingID',NULL,NULL,NULL,NULL,NULL),
  (N'TblBookingSlotClaim',N'ClaimID',NULL,NULL,NULL,NULL,NULL),
  (N'TblBookingSlotClaim',N'EmpID',NULL,NULL,NULL,NULL,NULL),
  (N'TblBookingSlotClaim',N'BranchID',NULL,NULL,NULL,NULL,NULL),
  (N'TblBookingSlotClaim',N'AbsoluteSlotStartUtc',NULL,NULL,NULL,NULL,NULL),
  (N'TblBookingSlotClaim',N'ClaimType',NULL,NULL,NULL,NULL,NULL),
  (N'TblBookingSlotClaim',N'HoldToken',NULL,NULL,NULL,NULL,NULL),
  (N'TblBookingSlotClaim',N'ExpiresAtUtc',NULL,NULL,NULL,NULL,NULL),
  (N'TblPublicBookingCancelRequest',N'CancelRequestID',N'bigint',8,NULL,0,1),
  (N'TblPublicBookingCancelRequest',N'IdempotencyKey',N'nvarchar',256,NULL,0,NULL),
  (N'TblPublicBookingCancelRequest',N'RequestFingerprint',N'char',64,NULL,0,NULL),
  (N'TblPublicBookingCancelRequest',N'BookingCode',N'nvarchar',64,NULL,0,NULL),
  (N'TblPublicBookingCancelRequest',N'Status',N'nvarchar',48,NULL,0,NULL),
  (N'TblPublicBookingCancelRequest',N'ResponseJson',N'nvarchar',-1,NULL,1,NULL),
  (N'TblPublicBookingCancelRequest',N'LastErrorCode',N'nvarchar',128,NULL,1,NULL),
  (N'TblPublicBookingCancelRequest',N'NotificationSent',N'bit',1,NULL,0,NULL),
  (N'TblPublicBookingCancelRequest',N'CreatedAt',N'datetime2',NULL,NULL,0,NULL),
  (N'TblPublicBookingCancelRequest',N'CompletedAt',N'datetime2',NULL,NULL,1,NULL)
 ) AS v(TableName,ColumnName,TypeName,MaxLength,Scale,IsNullable,IsIdentity)
), checked AS (
 SELECT r.TableName,r.ColumnName,
    CASE WHEN c.column_id IS NULL THEN N'MISSING'
         WHEN r.TypeName IS NOT NULL AND
            (TYPE_NAME(c.system_type_id)<>r.TypeName OR c.user_type_id<>c.system_type_id OR
             (r.MaxLength IS NOT NULL AND c.max_length<>r.MaxLength) OR
             (r.Scale IS NOT NULL AND c.scale<>r.Scale) OR
             (r.IsNullable IS NOT NULL AND c.is_nullable<>r.IsNullable) OR
             (r.IsIdentity IS NOT NULL AND c.is_identity<>r.IsIdentity))
              THEN N'INCOMPATIBLE'
         ELSE N'OK' END AS State
 FROM required r
 LEFT JOIN sys.schemas s ON s.name=N'dbo'
 LEFT JOIN sys.tables t ON t.schema_id=s.schema_id AND t.name=r.TableName AND t.is_ms_shipped=0
 LEFT JOIN sys.columns c ON c.object_id=t.object_id AND c.name=r.ColumnName
)
SELECT
 CAST(CASE WHEN NOT EXISTS(SELECT 1 FROM checked WHERE State<>N'OK') AND EXISTS(
   SELECT 1 FROM sys.indexes i
   JOIN sys.index_columns ic ON ic.object_id=i.object_id AND ic.index_id=i.index_id
   JOIN sys.columns c ON c.object_id=ic.object_id AND c.column_id=ic.column_id
   WHERE i.object_id=OBJECT_ID(N'dbo.TblPublicBookingCancelRequest',N'U')
      AND i.is_unique=1 AND i.is_disabled=0 AND i.has_filter=0 AND i.is_hypothetical=0
      AND ic.key_ordinal=1 AND c.name=N'IdempotencyKey'
      AND NOT EXISTS(SELECT 1 FROM sys.index_columns k WHERE k.object_id=i.object_id AND k.index_id=i.index_id AND k.key_ordinal>1)
 ) THEN 1 ELSE 0 END AS bit) AS ready,
 CAST(CASE WHEN EXISTS(
   SELECT 1 FROM sys.indexes i
   JOIN sys.index_columns ic ON ic.object_id=i.object_id AND ic.index_id=i.index_id
   JOIN sys.columns c ON c.object_id=ic.object_id AND c.column_id=ic.column_id
   WHERE i.object_id=OBJECT_ID(N'dbo.TblPublicBookingCancelRequest',N'U')
      AND i.is_unique=1 AND i.is_disabled=0 AND i.has_filter=0 AND i.is_hypothetical=0
      AND ic.key_ordinal=1 AND c.name=N'IdempotencyKey'
      AND NOT EXISTS(SELECT 1 FROM sys.index_columns k WHERE k.object_id=i.object_id AND k.index_id=i.index_id AND k.key_ordinal>1)
 ) THEN 1 ELSE 0 END AS bit) AS uniqueKeyReady,
 JSON_QUERY(COALESCE((SELECT TableName,ColumnName,State FROM checked WHERE State<>N'OK'
   ORDER BY TableName,ColumnName FOR JSON PATH),N'[]')) AS issues
FOR JSON PATH,WITHOUT_ARRAY_WRAPPER;
