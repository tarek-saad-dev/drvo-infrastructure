"""Static acceptance only for the draft fixed catalog query. No SQL connection."""
import pathlib
import re
import unittest

SQL = (pathlib.Path(__file__).parent / "fixed-cancellation-metadata.sql").read_text(encoding="utf-8")
EXPECTED = {
  "Bookings": [
    "BookingID",
    "BookingCode",
    "ClientID",
    "BranchID",
    "AssignedEmpID",
    "Status",
    "Source",
    "Notes",
    "BookingDate",
    "StartTime",
    "PublicWorkDate",
    "PublicDayOffset",
    "AbsoluteStartUtc",
    "AbsoluteEndUtc",
    "CancelledAt",
    "ConvertedInvID",
    "ConvertedInvType",
    "PublicCancelledAtUtc",
    "PublicCancellationReasonCode",
    "PublicCancellationReasonText",
    "PublicCancellationSource",
    "PublicCancellationRequestID",
    "UpdatedAt",
    "CancelReason"
  ],
  "TblClient": [
    "ClientID",
    "TenantId",
    "Mobile"
  ],
  "Location": [
    "LegacyBranchId",
    "TenantId",
    "Status"
  ],
  "BookingServices": [
    "BookingID",
    "Price",
    "Qty"
  ],
  "TblClientInventory": [
    "UsedBookingID"
  ],
  "BookingOfferRedemption": [
    "BookingID"
  ],
  "TblBookingCashierHandoff": [
    "BookingID"
  ],
  "TblBookingAddonTransferRequest": [
    "BookingID"
  ],
  "TblBookingSlotClaim": [
    "BookingID",
    "ClaimID",
    "EmpID",
    "BranchID",
    "AbsoluteSlotStartUtc",
    "ClaimType",
    "HoldToken",
    "ExpiresAtUtc"
  ],
  "TblPublicBookingCancelRequest": [
    "CancelRequestID",
    "IdempotencyKey",
    "RequestFingerprint",
    "BookingCode",
    "Status",
    "ResponseJson",
    "LastErrorCode",
    "NotificationSent",
    "CreatedAt",
    "CompletedAt"
  ]
}
EXPECTED_TYPES = {
  "TblPublicBookingCancelRequest": {
    "CancelRequestID": [
      "bigint",
      8,
      None,
      0,
      1
    ],
    "IdempotencyKey": [
      "nvarchar",
      256,
      None,
      0,
      0
    ],
    "RequestFingerprint": [
      "char",
      64,
      None,
      0,
      0
    ],
    "BookingCode": [
      "nvarchar",
      64,
      None,
      0,
      0
    ],
    "Status": [
      "nvarchar",
      48,
      None,
      0,
      0
    ],
    "ResponseJson": [
      "nvarchar",
      -1,
      None,
      1,
      0
    ],
    "LastErrorCode": [
      "nvarchar",
      128,
      None,
      1,
      0
    ],
    "NotificationSent": [
      "bit",
      1,
      None,
      0,
      0
    ],
    "CreatedAt": [
      "datetime2",
      None,
      0,
      0,
      0
    ],
    "CompletedAt": [
      "datetime2",
      None,
      0,
      1,
      0
    ]
  },
  "Bookings": {
    "PublicCancelledAtUtc": [
      "datetime2",
      None,
      0,
      1,
      0
    ],
    "PublicCancellationReasonCode": [
      "nvarchar",
      128,
      None,
      1,
      0
    ],
    "PublicCancellationReasonText": [
      "nvarchar",
      500,
      None,
      1,
      0
    ],
    "PublicCancellationSource": [
      "nvarchar",
      80,
      None,
      1,
      0
    ],
    "PublicCancellationRequestID": [
      "bigint",
      8,
      None,
      1,
      0
    ],
    "UpdatedAt": [
      "datetime2",
      None,
      0,
      1,
      0
    ],
    "CancelReason": [
      "nvarchar",
      1000,
      None,
      1,
      0
    ]
  }
}
LABEL_RE = re.compile(r"^\s+\(N'(\w+)',N'(\w+)',([^\n]+)\)[,]?$", re.M)

class MetadataDraftPolicy(unittest.TestCase):
    def setUp(self):
        self.labels = LABEL_RE.findall(SQL)
    def test_exact_fixed_set(self):
        self.assertEqual([(t,c) for t,c,_ in self.labels],
            [(t,c) for t,cs in EXPECTED.items() for c in cs])
        self.assertEqual(len(set((t,c) for t,c,_ in self.labels)), 55)
    def test_exact_types_for_idempotency_and_audit_fields(self):
        for t,c,rest in self.labels:
            expected = EXPECTED_TYPES.get(t,{}).get(c,[None]*5)
            csv = ",".join("NULL" if v is None else "N'%s'" % v if isinstance(v,str) else str(v) for v in expected)
            self.assertEqual(rest,csv)
        self.assertEqual(sum(len(v) for v in EXPECTED_TYPES.values()),17)
    def test_existing_principal_and_permissions_guard(self):
        for required in ("DB_NAME()<>N'last132'", "ORIGINAL_LOGIN()<>N'drvo_casher_metadata_reader'",
                         "VIEW DEFINITION')<>1", "Unexpected role membership", "Unexpected database privilege",
                         "Unexpected server privilege", "Unexpected direct/object grant",
                         "Unexpected public business/schema grant", "Unexpected table permission",
                         "Unexpected cross database access"):
            self.assertIn(required,SQL)
    def test_catalog_sources_only(self):
        allowed={"sys.user_token","sys.login_token","sys.fn_my_permissions","sys.database_permissions",
            "sys.objects","sys.tables","sys.schemas","sys.databases","sys.columns",
            "required","checked","sys.indexes","sys.index_columns"}
        self.assertTrue(set(re.findall(r"\b(?:FROM|JOIN)\s+([a-zA-Z_.][\w.]*)",SQL,re.I)) <= allowed)
    def test_no_mutations(self):
        self.assertNotRegex(SQL,re.compile(r"\b(?:INSERT\s+INTO|UPDATE\s+(?:dbo|sys)\.|DELETE\s+FROM|ALTER\s+TABLE|CREATE\s+TABLE|DROP\s+TABLE|EXEC(?:UTE)?\s*\(|GRANT\s+(?:SELECT|CONNECT)|BACKUP\s+DATABASE|RESTORE\s+DATABASE)\b",re.I))
    def test_unique_index_contract(self):
        self.assertIn("i.is_unique=1 AND i.is_disabled=0 AND i.has_filter=0 AND i.is_hypothetical=0",SQL)
        self.assertIn("ic.key_ordinal=1 AND c.name=N'IdempotencyKey'",SQL)
        self.assertIn("k.key_ordinal>1",SQL)
    def test_result_contract(self):
        self.assertIn("SELECT TableName,ColumnName,State FROM checked WHERE State<>N'OK'",SQL)
        self.assertIn("AS uniqueKeyReady",SQL)
        self.assertIn("AS ready",SQL)
        self.assertIn("AS issues",SQL)
    def test_no_accounting_receipt_gate(self):
        self.assertNotIn("CasherAccountingBundleReceipt",SQL)

if __name__ == "__main__":
    unittest.main()
