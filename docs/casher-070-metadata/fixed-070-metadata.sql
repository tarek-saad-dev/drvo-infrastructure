-- Metadata-only 070 preflight. No business or registry row queries.
-- Pinned Casher af3bf3ebae67271303cf4a5c0c57603074d9e705; schema checksum 875ba25942c5f954566db3dd0146205a2502f1297a2706bd2b53356173c8ef64.
SET NOCOUNT ON;
IF DB_NAME()<>N'last132' OR ORIGINAL_LOGIN()<>N'drvo_casher_metadata_reader' OR USER_NAME()<>N'drvo_casher_metadata_reader' THROW 51610,'Reader identity mismatch',1;
IF ISNULL(HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','VIEW DEFINITION'),0)<>1 THROW 51611,'Metadata visibility missing',1;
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


-- Assert effective catalog SELECT visibility, then reject metadata DENY for self/public.
IF ISNULL(HAS_PERMS_BY_NAME(N'sys.objects',N'OBJECT',N'SELECT'),0)<>1
 OR ISNULL(HAS_PERMS_BY_NAME(N'sys.database_permissions',N'OBJECT',N'SELECT'),0)<>1
 OR ISNULL(HAS_PERMS_BY_NAME(N'sys.schemas',N'OBJECT',N'SELECT'),0)<>1
 OR ISNULL(HAS_PERMS_BY_NAME(N'sys.user_token',N'OBJECT',N'SELECT'),0)<>1
 THROW 51623,'Catalog visibility not complete',1;
-- A lower-level DENY could hide an object collision even with database VIEW DEFINITION.
IF EXISTS(SELECT 1 FROM sys.database_permissions p
 WHERE p.state=N'D' AND p.permission_name IN(N'VIEW DEFINITION',N'VIEW SECURITY DEFINITION')
 AND (p.grantee_principal_id=DATABASE_PRINCIPAL_ID(N'public') OR EXISTS(SELECT 1 FROM sys.user_token t WHERE t.principal_id=p.grantee_principal_id)))
 THROW 51622,'Metadata visibility not complete',1;
DECLARE @collisions int=(SELECT COUNT(*) FROM sys.objects o JOIN sys.schemas s ON s.schema_id=o.schema_id WHERE s.name=N'dbo' AND o.name IN(
N'CK_EmployeeExpenseAllocationEvent_Amount',
N'CK_EmployeeExpenseAllocationEvent_Balance',
N'CK_EmployeeExpenseAllocationEvent_Cash',
N'CK_EmployeeExpenseAllocationEvent_CreditDebt',
N'CK_EmployeeExpenseAllocationEvent_IDs',
N'CK_EmployeeExpenseAllocationEvent_Kind',
N'CK_EmployeeExpenseAllocationEvent_Month',
N'CK_EmployeeExpenseAllocationEvent_Reversal',
N'CK_EmployeeExpenseAllocationEvent_Status',
N'CK_EmployeeExpenseAllocationEvent_Transfer',
N'CK_EmployeeExpenseAllocationLine_Amount',
N'CK_EmployeeExpenseAllocationLine_Kind',
N'CK_EmployeeExpenseAllocationLine_Original',
N'CK_EmployeeExpenseAllocationSource_Actor',
N'CK_EmployeeExpenseAllocationSource_Amount',
N'CK_EmployeeExpenseAllocationSource_Center',
N'CK_EmployeeExpenseAllocationSource_Direct',
N'CK_EmployeeExpenseAllocationSource_IDs',
N'CK_EmployeeExpenseAllocationSource_InitialDebt',
N'CK_EmployeeExpenseAllocationSource_Kind',
N'CK_EmployeeExpenseAllocationSource_Month',
N'CK_EmployeeExpenseAllocationSource_Origin',
N'CK_EmployeeExpenseCreditRevisionLine_Amount',
N'CK_EmployeeExpenseCreditRevision_Actor',
N'CK_EmployeeExpenseCreditRevision_Amount',
N'CK_EmployeeExpenseCreditRevision_Scope',
N'CK_EmployeeExpenseCreditRevision_Type',
N'CK_EmployeeExpenseCreditRevision_Version',
N'CK_EmployeeExpenseDeductionLine_Amount',
N'CK_EmployeeExpenseDeductionLine_Kind',
N'CK_EmployeeExpenseDeductionRevision_Actor',
N'CK_EmployeeExpenseDeductionRevision_Amount',
N'CK_EmployeeExpenseDeductionRevision_Scope',
N'CK_EmployeeExpenseDeductionRevision_Version',
N'CK_EmployeeExpenseManualTarget_Amounts',
N'CK_EmployeeExpenseManualTarget_Scope',
N'CK_EmployeeExpenseNotice_Scope',
N'CK_EmployeeExpenseNotice_State',
N'DF_EmployeeExpenseAllocationEvent_CreatedAt',
N'DF_EmployeeExpenseAllocationEvent_CreditDebt',
N'DF_EmployeeExpenseAllocationSource_ActorKind',
N'DF_EmployeeExpenseAllocationSource_CreatedAt',
N'DF_EmployeeExpenseAllocationSource_InitialDebt',
N'DF_EmployeeExpenseCreditRevision_CreatedAt',
N'DF_EmployeeExpenseDeductionRevision_CreatedAt',
N'DF_EmployeeExpenseManualTarget_Created',
N'DF_EmployeeExpenseNotice_Created',
N'DF_EmployeeExpenseNotice_State',
N'EmployeeExpenseAllocationEvent',
N'EmployeeExpenseAllocationEvent_Immutable',
N'EmployeeExpenseAllocationLine',
N'EmployeeExpenseAllocationLine_Immutable',
N'EmployeeExpenseAllocationSource',
N'EmployeeExpenseAllocationSource_Immutable',
N'EmployeeExpenseAttendanceNotice',
N'EmployeeExpenseAttendanceNotice_Immutable',
N'EmployeeExpenseManualTargetRequest',
N'EmployeeExpenseManualTargetRequest_Immutable',
N'EmployeeExpenseOrdinaryCreditRevision',
N'EmployeeExpenseOrdinaryCreditRevisionLine',
N'EmployeeExpenseOrdinaryCreditRevisionLine_Immutable',
N'EmployeeExpenseOrdinaryCreditRevision_Immutable',
N'EmployeeExpensePayrollDeductionLine',
N'EmployeeExpensePayrollDeductionLine_Immutable',
N'EmployeeExpensePayrollDeductionRevision',
N'EmployeeExpensePayrollDeductionRevision_Immutable',
N'FK_EmployeeExpenseAllocationEvent_Original',
N'FK_EmployeeExpenseAllocationLine_Event',
N'FK_EmployeeExpenseAllocationLine_Original',
N'FK_EmployeeExpenseAllocationLine_Source',
N'FK_EmployeeExpenseAllocationSource_Parent',
N'FK_EmployeeExpenseCreditRevisionLine_Revision',
N'FK_EmployeeExpenseCreditRevisionLine_Source',
N'FK_EmployeeExpenseCreditRevision_Previous',
N'FK_EmployeeExpenseDeductionLine_Original',
N'FK_EmployeeExpenseDeductionLine_Revision',
N'FK_EmployeeExpenseDeductionLine_Source',
N'FK_EmployeeExpenseDeductionRevision_Previous',
N'FK_EmployeeExpenseManualTarget_Source',
N'FK_EmployeeExpenseNotice_Revision',
N'PK_EmployeeExpenseAllocationEvent',
N'PK_EmployeeExpenseAllocationLine',
N'PK_EmployeeExpenseAllocationSource',
N'PK_EmployeeExpenseManualTargetRequest',
N'UQ_EmployeeExpenseAllocationEvent_LedgerKind',
N'UQ_EmployeeExpenseAllocationEvent_Request',
N'UQ_EmployeeExpenseAllocationEvent_Scope',
N'UQ_EmployeeExpenseAllocationLine_Ordinal',
N'UQ_EmployeeExpenseAllocationLine_ParentScope',
N'UQ_EmployeeExpenseAllocationLine_Scope',
N'UQ_EmployeeExpenseAllocationSource_Ordinal',
N'UQ_EmployeeExpenseAllocationSource_Scope',
N'UQ_EmployeeExpenseCreditRevisionLine_Ordinal',
N'UQ_EmployeeExpenseCreditRevision_Scope',
N'UQ_EmployeeExpenseCreditRevision_Version',
N'UQ_EmployeeExpenseDeductionLine_Ordinal',
N'UQ_EmployeeExpenseDeductionLine_Scope',
N'UQ_EmployeeExpenseDeductionRevision_Scope',
N'UQ_EmployeeExpenseDeductionRevision_Version',
N'UQ_EmployeeExpenseManualTarget_Source',
N'UQ_EmployeeExpenseNotice_Key'
));
;WITH required(G,T,C,Ty,MinLen,MinPrecision,Scale) AS (
 SELECT * FROM (VALUES
(N'tenantShape',N'Location',N'LegacyBranchId',N'int',NULL,NULL,NULL),
(N'tenantShape',N'Location',N'TenantId',N'uniqueidentifier',NULL,NULL,NULL),
(N'tenantShape',N'Location',N'Status',N'nvarchar',40,NULL,NULL),
(N'tenantShape',N'Tenant',N'TenantId',N'uniqueidentifier',NULL,NULL,NULL),
(N'tenantShape',N'Tenant',N'Status',N'nvarchar',40,NULL,NULL),
(N'tenantShape',N'TenantMembership',N'TenantId',N'uniqueidentifier',NULL,NULL,NULL),
(N'tenantShape',N'TenantMembership',N'LegacyUserId',N'int',NULL,NULL,NULL),
(N'tenantShape',N'TblBranch',N'BranchID',N'int',NULL,NULL,NULL),
(N'tenantShape',N'TblEmp',N'EmpID',N'int',NULL,NULL,NULL),
(N'tenantShape',N'TblEmp',N'TenantId',N'uniqueidentifier',NULL,NULL,NULL),
(N'cashLedgerShape',N'TblCashMove',N'ID',N'int',NULL,NULL,NULL),
(N'cashLedgerShape',N'TblCashMove',N'BranchID',N'int',NULL,NULL,NULL),
(N'cashLedgerShape',N'TblCashMove',N'BusinessDayID',N'int',NULL,NULL,NULL),
(N'cashLedgerShape',N'TblCashMove',N'ShiftMoveID',N'int',NULL,NULL,NULL),
(N'cashLedgerShape',N'TblCashMove',N'GrandTolal',N'decimal',NULL,10,2),
(N'cashLedgerShape',N'TblCashMove',N'PaymentMethodID',N'int',NULL,NULL,NULL),
(N'cashLedgerShape',N'TblCashMove',N'IsReversed',N'bit',NULL,NULL,NULL),
(N'cashLedgerShape',N'TblCashMove',N'ReversalOfCashMoveId',N'int',NULL,NULL,NULL),
(N'cashLedgerShape',N'TblEmpLedgerEntry',N'ID',N'int',NULL,NULL,NULL),
(N'cashLedgerShape',N'TblEmpLedgerEntry',N'EmpID',N'int',NULL,NULL,NULL),
(N'cashLedgerShape',N'TblEmpLedgerEntry',N'BranchID',N'int',NULL,NULL,NULL),
(N'cashLedgerShape',N'TblEmpLedgerEntry',N'CashMoveID',N'int',NULL,NULL,NULL),
(N'cashLedgerShape',N'TblEmpLedgerEntry',N'Amount',N'decimal',NULL,12,2),
(N'cashLedgerShape',N'TblEmpLedgerEntry',N'IsVoided',N'bit',NULL,NULL,NULL),
(N'cashLedgerShape',N'TblEmpLedgerEntry',N'PayrollMonth',N'nvarchar',14,NULL,NULL),
(N'cashLedgerShape',N'TblEmpLedgerEntry',N'EntryDate',N'date',NULL,NULL,NULL),
(N'cashLedgerShape',N'TblNewDay',N'ID',N'int',NULL,NULL,NULL),
(N'cashLedgerShape',N'TblNewDay',N'BranchID',N'int',NULL,NULL,NULL),
(N'cashLedgerShape',N'TblShiftMove',N'ID',N'int',NULL,NULL,NULL),
(N'cashLedgerShape',N'TblShiftMove',N'BranchID',N'int',NULL,NULL,NULL),
(N'cashLedgerShape',N'TblShiftMove',N'BusinessDayID',N'int',NULL,NULL,NULL),
(N'treasuryRegistryShape',N'TreasuryMovementRegistry',N'Id',N'bigint',NULL,NULL,NULL),
(N'treasuryRegistryShape',N'TreasuryMovementRegistry',N'TenantId',N'uniqueidentifier',NULL,NULL,NULL),
(N'treasuryRegistryShape',N'TreasuryMovementRegistry',N'IdempotencyKey',N'nvarchar',512,NULL,NULL),
(N'treasuryRegistryShape',N'TreasuryMovementRegistry',N'CashMoveId',N'int',NULL,NULL,NULL),
(N'treasuryRegistryShape',N'TreasuryMovementRegistry',N'Fingerprint',N'nvarchar',256,NULL,NULL),
(N'employeePolicyShape',N'TblEmpExpensePolicy',N'TenantId',N'uniqueidentifier',NULL,NULL,NULL),
(N'employeePolicyShape',N'TblEmpExpensePolicy',N'EmpID',N'int',NULL,NULL,NULL),
(N'employeePolicyShape',N'TblEmpExpensePolicy',N'AllowExpenses',N'bit',NULL,NULL,NULL),
(N'productShape',N'ProductTargetLedgerPosting',N'PostingID',N'int',NULL,NULL,NULL),
(N'productShape',N'ProductTargetLedgerPosting',N'TenantID',N'uniqueidentifier',NULL,NULL,NULL),
(N'productShape',N'ProductTargetLedgerPosting',N'BranchID',N'int',NULL,NULL,NULL),
(N'productShape',N'ProductTargetLedgerPosting',N'SellerEmpID',N'int',NULL,NULL,NULL),
(N'productShape',N'ProductTargetLedgerPosting',N'LedgerEntryID',N'int',NULL,NULL,NULL),
(N'productShape',N'ProductTargetLedgerPosting',N'PayrollMonth',N'nvarchar',14,NULL,NULL),
(N'productShape',N'ProductTargetPayoutAllocation',N'CreditPostingID',N'int',NULL,NULL,NULL),
(N'productShape',N'ProductTargetPayoutAllocation',N'AmountMinor',N'bigint',NULL,NULL,NULL),
(N'productShape',N'ProductTargetPayoutAllocation',N'TenantID',N'uniqueidentifier',NULL,NULL,NULL),
(N'productShape',N'ProductTargetPayoutAllocation',N'BranchID',N'int',NULL,NULL,NULL),
(N'registryShape',N'DrvoSchemaMigration',N'MigrationId',N'int',NULL,NULL,NULL),
(N'registryShape',N'DrvoSchemaMigration',N'MigrationKey',N'nvarchar',128,NULL,NULL),
(N'registryShape',N'DrvoSchemaMigration',N'Checksum',N'nvarchar',128,NULL,NULL)
 ) x(G,T,C,Ty,MinLen,MinPrecision,Scale)
), missing AS (
 SELECT r.G FROM required r WHERE NOT EXISTS(
 SELECT 1 FROM sys.tables t JOIN sys.schemas s ON s.schema_id=t.schema_id JOIN sys.columns c ON c.object_id=t.object_id JOIN sys.types ty ON ty.user_type_id=c.user_type_id
 WHERE s.name=N'dbo' AND t.name=r.T AND c.name=r.C AND ty.is_user_defined=0
 AND (ty.name=r.Ty OR(r.Ty=N'decimal' AND ty.name=N'numeric'))
 AND (r.MinLen IS NULL OR c.max_length>=r.MinLen)
 AND (r.MinPrecision IS NULL OR c.precision>=r.MinPrecision)
 AND (r.Scale IS NULL OR c.scale=r.Scale)
 ))
SELECT CONVERT(bit,1) databaseIdentityMatches,CONVERT(bit,1) completeVisibility,@collisions collisionCount,CONVERT(bit,CASE WHEN @collisions=0 THEN 1 ELSE 0 END) collisionFree,
CONVERT(bit,CASE WHEN EXISTS(SELECT 1 FROM missing WHERE G=N'tenantShape') THEN 0 ELSE 1 END) tenantShape,
CONVERT(bit,CASE WHEN EXISTS(SELECT 1 FROM missing WHERE G=N'cashLedgerShape') THEN 0 ELSE 1 END) cashLedgerShape,
CONVERT(bit,CASE WHEN EXISTS(SELECT 1 FROM missing WHERE G=N'treasuryRegistryShape') THEN 0 ELSE 1 END) treasuryRegistryShape,
CONVERT(bit,CASE WHEN EXISTS(SELECT 1 FROM missing WHERE G=N'employeePolicyShape') THEN 0 ELSE 1 END) employeePolicyShape,
CONVERT(bit,CASE WHEN EXISTS(SELECT 1 FROM missing WHERE G=N'productShape') THEN 0 ELSE 1 END) productShape,
CONVERT(bit,CASE WHEN EXISTS(SELECT 1 FROM missing WHERE G=N'registryShape') THEN 0 ELSE 1 END) registryShape
FOR JSON PATH,WITHOUT_ARRAY_WRAPPER;
