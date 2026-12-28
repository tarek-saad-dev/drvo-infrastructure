# Casher signed member reschedule: fixed installed metadata (DRAFT)

No live operation, production schema change, new privilege, credential path, backup or deployment is triggered by this draft. Independent review, exact hosted disposable fixture acceptance and exact owner authorization are required before any live use.

## Contract

Casher PR [#922](https://github.com/tarek-saad-dev/casher/pull/922), pinned source `f06e7c43064b2441d876e5773997611ca3541a7e`, `src/lib/booking/memberRescheduleInstalledSchema.ts` blob `b551e34c8fcc1ffe046a98300745a91847d05d07`. Check 29 tables, 204 fixed required column labels, 20 exact critical base type/byte-width constraints, two usable unique nonfiltered enabled nonhypothetical indexes: slot claim key consisting of EmpID and AbsoluteSlotStartUtc (either ordering, exactly two key columns), and singleton reschedule receipt IdempotencyKey. The capability is a schema preflight, not proof of deployed code, runtime settings, booking ownership, business policy or availability.

Optional branch exceptional hours: the exact loader checks the table when its feature is enabled. This operation separately checks presence of the nine columns actually referenced by its strict query. Report `exceptionalHoursReady` and `exceptionalHoursIssues` separately; core readiness does not imply this optional feature is ready or enabled. If the feature is enabled (or its configuration is unknown), an absent optional table or column must block the deployment/activation decision until verified compatibility. No feature flag or data is read or changed by this probe.

## Existing operator path

Adds a single fixed `booking-reschedule-check` case to existing owner-authenticated private metadata route and existing scoped reader, with no new DBA grant, credentials, root transport or arbitrary query input. Main-only exact reviewed infrastructure SHA, owner-authenticated event/manual dispatch and separate typed approval. No caller-selected candidate SQL/source or host/database. The existing protected reader file and read-only existing lock are used, with actual effective privilege checks. Account/product/backup/cancellation operations are otherwise unchanged.

Bounded output: `infraSha`, `casherContractSha`, booleans `ready` (core), `claimKeyReady`, `receiptKeyReady`, `exceptionalHoursReady`, and fixed-name `issues` and `exceptionalHoursIssues` arrays with MISSING/INCOMPATIBLE labels only. Strict output validator refuses extra/unknown fields, unknown/duplicate labels and inconsistent flags. Business data, actual index names/definitions, secret values and raw SQL are not returned. False core readiness fails the workflow. Optional readiness is conditional and must be assessed separately.

No live execution until exact merged revision and explicit owner-approved operation through existing trusted route. Re-fetch the final Casher guard blob before accepting evidence. Snapshot pin identifies the reviewed contract, not a deployed release SHA.

## Acceptance

12 exact offline policy/operator tests pass locally in a read-only in-memory harness. Dedicated ephemeral GitHub-hosted fixture uses pinned official SQL Server image, synthetic credentials, network-none container with no host bind mounts. Actual catalog positive/missing-required/missing-optional/type-width/disabled-filtered-multikey-index/permission negative tests, wrong identity/db and business SELECT denied; no backup or production access. Existing fake transport test adds the new case and asserts no DBA credential for it; existing legacy and cancellation workflows must pass. Await fresh hosted results before independent review.