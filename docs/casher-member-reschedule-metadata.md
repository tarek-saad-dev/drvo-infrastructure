# CUT member reschedule metadata: exact read-only verification

This fixed operator verifies deployed Casher 4aedd5380342e842675afa343825ec6621857ab6, run 52694567854 job 163079150224, canonical lock and production health already proved. It checks exact release/current main and the five reviewed new metadata/route/proxy blobs plus original cancellation route before/after read, under canonical deployment lock and unchanged PID/snapshots. It uses existing protected BFF loopback key only in process, reads old and new GET projection, verifies exact fixed response and no differences except reschedule metadata readiness, and proves cancellation remains active and reschedule/global claims flags remain off. No booking writes, migrations, config changes, deploy, backups, credential exposure, nor activation.

Only after independent review and explicit authorization, owner issue #114 on exact merged infra main, new run attempt 1:

`drvo casher member reschedule metadata | APPROVE READ ONLY MEMBER RESCHEDULE METADATA | <exact merged infra SHA> | 4aedd5380342e842675afa343825ec6621857ab6`

A true rescheduleSchemaReady means installed metadata only; the separate scoped claim coverage and rollout proof remains mandatory. A false result is not permission to repair or create any table. No automatic retry. Fixed failure stage only; no raw logs. The diagnostic refuses release/config/PID/response drift and unexpected active rescheduling.
