SET NOCOUNT ON;
IF DB_NAME()<>N'last132' OR ORIGINAL_LOGIN()<>N'drvo_casher_metadata_reader' OR USER_NAME()<>N'drvo_casher_metadata_reader' THROW 51610,'Reader identity mismatch',1;
IF HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','VIEW DEFINITION')<>1 THROW 51611,'Metadata visibility missing',1;
IF EXISTS(SELECT 1 FROM sys.user_token WHERE type=N'DATABASE ROLE' AND name<>N'public')
 OR EXISTS(SELECT 1 FROM sys.login_token WHERE type=N'SERVER ROLE' AND name<>N'public') THROW 51612,'Unexpected role membership',1;
IF EXISTS(SELECT 1 FROM sys.fn_my_permissions(NULL,'DATABASE') WHERE permission_name NOT IN(N'CONNECT',N'VIEW DEFINITION',N'VIEW SECURITY DEFINITION',N'VIEW PERFORMANCE DEFINITION',N'VIEW ANY COLUMN ENCRYPTION KEY DEFINITION',N'VIEW ANY COLUMN MASTER KEY DEFINITION')) THROW 51613,'Unexpected database privilege',1;
IF EXISTS(SELECT 1 FROM sys.fn_my_permissions(NULL,'SERVER') WHERE permission_name NOT IN(N'CONNECT SQL',N'VIEW ANY DATABASE')) THROW 51614,'Unexpected server privilege',1;
IF EXISTS(SELECT 1 FROM sys.database_permissions p JOIN sys.user_token t ON t.principal_id=p.grantee_principal_id WHERE p.state IN('G','W') AND p.grantee_principal_id<>DATABASE_PRINCIPAL_ID(N'public') AND NOT(p.class=0 AND p.permission_name IN(N'CONNECT',N'VIEW DEFINITION') AND p.state='G')) THROW 51615,'Unexpected direct/object grant',1;
IF EXISTS(SELECT 1 FROM sys.database_permissions p WHERE p.grantee_principal_id=DATABASE_PRINCIPAL_ID(N'public') AND p.state IN('G','W') AND ((p.class=1 AND EXISTS(SELECT 1 FROM sys.objects o WHERE o.object_id=p.major_id AND o.is_ms_shipped=0)) OR (p.class=3 AND p.major_id=SCHEMA_ID(N'dbo')))) THROW 51619,'Unexpected public business/schema grant',1;
IF EXISTS(SELECT 1 FROM sys.tables t JOIN sys.schemas s ON s.schema_id=t.schema_id WHERE t.is_ms_shipped=0 AND (HAS_PERMS_BY_NAME(QUOTENAME(s.name)+'.'+QUOTENAME(t.name),'OBJECT','SELECT')=1 OR HAS_PERMS_BY_NAME(QUOTENAME(s.name)+'.'+QUOTENAME(t.name),'OBJECT','INSERT')=1 OR HAS_PERMS_BY_NAME(QUOTENAME(s.name)+'.'+QUOTENAME(t.name),'OBJECT','UPDATE')=1 OR HAS_PERMS_BY_NAME(QUOTENAME(s.name)+'.'+QUOTENAME(t.name),'OBJECT','DELETE')=1 OR HAS_PERMS_BY_NAME(QUOTENAME(s.name)+'.'+QUOTENAME(t.name),'OBJECT','ALTER')=1)) THROW 51616,'Unexpected table permission',1;
IF EXISTS(SELECT 1 FROM sys.databases WHERE database_id>4 AND name<>DB_NAME() AND HAS_DBACCESS(name)=1) THROW 51617,'Unexpected cross database access',1;
-- This pre-apply PLAN adapter intentionally refuses pre-existing receipt rather than grant data SELECT.
IF OBJECT_ID(N'dbo.CasherAccountingBundleReceipt',N'U') IS NOT NULL THROW 51618,'Existing receipt requires separate reviewed evidence',1;
SELECT N'CASHER_METADATA_READER_VERIFIED';
