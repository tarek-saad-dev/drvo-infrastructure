# DRVO agent operations

Start from the exact project repository and its current AGENTS.md. Consult this private repository's AGENTS.md, projects/registry.json and DATABASE_ACCESS.md. Access and mapping are not authorization. Never copy private registry data or credentials into another repository or chat.

## Reusable inventory from ChatGPT / GitHub

Use the existing GitHub connector to post exactly `drvo inventory` as a new comment on [the dedicated issue #35](https://github.com/tarek-saad-dev/drvo-infrastructure/issues/35). The main-branch workflow `.github/workflows/production-inventory.yml` accepts only the fixed text on this open issue from the repository owner account (not PR comments). No shell or parameters are accepted. The same workflow is available by manual dispatch. It reports bounded service state, release markers, disk usage, Opal booking gate and dependency counts. Inspect the corresponding Actions run (event issue_comment, same main SHA) and its verify job. A skipped job is not success; confirm actual execution, never print secrets or raw private paths in public repositories. If the connector's identity cannot trigger the workflow, report the restriction; do not weaken it.

Inventory performs no fetch, build, restart, DB operation or deletion. The one-time Opal source-fetch and restore-copy tests completed in runs 48688761364 and 48689748093 respectively; the latter proved an isolated artifact boot and cleanup, not a live rollback. Those temporary operations are retired from routine inventory.

## Development and production deployment

1. Resolve project: `python3 -B tools/project_lookup.py <repository> --environment production|staging [--component app|backend]`. This is informational, not an execution command.
2. Check project instructions, exact commit, CI results and deployment route. For an existing deployment workflow, do not create a competing central deploy job. Apply the owner’s standing authorization for routine merges and deployment; retain technical and sensitive-operation gates.
3. Prepare PR, verify tests, build, review and any migration/rollback requirements. Where main-push deploy is configured, a verified merge is the deployment trigger. No separate human approval is required for routine delivery. Do not deploy unrelated changes merely to update documentation.
4. Read the exact main-commit Actions runs, verify service health and the running SHA (when applicable); report blocked or failed results, and preserve recovery evidence. Use central inventory as supplementary evidence, not proof of a successful deployment.
5. If a registered route is not yet verified, do not guess a server command or automate it. Prepare a narrowly scoped reviewed adapter. Backend and staging are separate targets; no live payment, destructive DB, permission or secret changes without separate authorization.

The lookup reports the documented route. Routine task-scoped delivery is owner-authorized under AGENTS.md; sensitive operations remain separately gated. No generic remote shell or new production privilege is introduced by this change. Existing central root-equivalent access remains a sensitive, owner-approved exception; do not broaden it. This repository does not yet offer universal autonomous deploy/rollback/cleanup.

## Verified operation discovery

The current registry records evidence separately for direct requests, existing manual workflows, read-only migration PLAN, sensitive migration APPLY, isolated rollback tests and blocked operations. `project_lookup.py` exposes only operations matching the explicit environment/component. Inventory direct request was verified in run 48701285560. Casher migration PLAN was verified in run 47865087333; APPLY remains subject to exact migration-specific approval and recovery. DRVOWA plan-count has a fixed owner-only direct request (`drvo db drvowa plan-count` on issue #35); both manual and direct paths are verified ([direct run 49000157680](https://github.com/tarek-saad-dev/drvo-infrastructure/actions/runs/49000157680)). This request cannot provision or reconcile credentials. Opal cleanup/build are not yet accepted; no new database-creation adapter is registered. Do not confuse these metadata records with successful execution.
