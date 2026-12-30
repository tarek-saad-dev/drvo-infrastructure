# Exact read-only CUT reschedule installed schema diagnostic

Pinned to Casher 88e59e3cffe0da13e99e07d1a4a94cbcb1dc692e, canonical deploy run 52710352154 job 163130778244; verified lock and health. Under existing protected deployment lock, verify current exact release, six reviewed schema/route/proxy blobs and original cancellation route, same runtime PID/snapshots. Read all three existing BFF-authenticated GET routes, no request selectors or business data. Original and aggregate responses must agree except metadata result; 34 known category booleans must agree with aggregate when probe complete, otherwise all category facts must be false and not interpreted as actual missing schema. Cancellation must remain active; reschedule and global slot-claims flags remain off. No raw schema content, SQL errors, records, config values, migrations, activation, deployment, backup or booking mutation.

Only after independent review and explicit authorization, owner issue #114 new run attempt 1, exact merged infra main:

`drvo casher member reschedule schema facts | APPROVE READ ONLY MEMBER RESCHEDULE SCHEMA FACTS | <reviewed merged infra SHA> | 88e59e3cffe0da13e99e07d1a4a94cbcb1dc692e`

Only a complete result can identify missing categories for separately reviewed repair. Never infer repair from unknown or incomplete probe, never enable global claims simply for CUT. Fixed failure stage only, no auto retry.
