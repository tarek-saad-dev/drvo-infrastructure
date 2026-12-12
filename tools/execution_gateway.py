#!/usr/bin/env python3
"""Fixed, credential-free workflow pilot; transport uses an externally issued installation token.

No shell, token minting, new permissions, production operation or server deployment.
Run from a trusted workstation or existing control plane only. One receipt database
must be shared by all invocations of this pilot; unknown submissions are never replayed.
"""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, HTTPRedirectHandler

REPOSITORY = "tarek-saad-dev/drvo-infrastructure"
WORKFLOW = "registry-validation.yml"
WORKFLOW_PATH = ".github/workflows/" + WORKFLOW
BASE = "/repos/" + REPOSITORY
API_VERSION = "2026-03-10"


class GatewayError(RuntimeError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class GitHubTransport:
    def __init__(self, token):
        if not token or not token.startswith("ghs_") or any(c.isspace() for c in token):
            raise GatewayError("GitHub App installation token required; issuance not implemented")
        self.token = token
        self.opener = build_opener(NoRedirect())

    def call(self, method, path, payload=None):
        allowed = (
            method == "GET" and (
                path in (BASE + "/git/ref/heads/main", BASE + "/actions/workflows/" + WORKFLOW)
                or re.fullmatch(re.escape(BASE) + r"/actions/runs/[1-9][0-9]*(?:/jobs\?per_page=100)?", path)
                or re.fullmatch(re.escape(BASE + "/actions/workflows/" + WORKFLOW)
                                + r"/runs\?event=workflow_dispatch&branch=main&head_sha=[0-9a-f]{40}&per_page=100", path)
            )
        ) or (method == "POST" and path == BASE + "/actions/workflows/" + WORKFLOW + "/dispatches")
        if not allowed:
            raise GatewayError("Unregistered API operation")
        req = Request("https://api.github.com" + path,
                      data=None if payload is None else json.dumps(payload).encode(),
                      headers={"Authorization": "Bearer " + self.token,
                               "Accept": "application/vnd.github+json",
                               "X-GitHub-Api-Version": API_VERSION,
                               "Content-Type": "application/json",
                               "User-Agent": "DRVO-Execution-Gateway/0.1"},
                      method=method)
        try:
            with self.opener.open(req, timeout=15) as res:
                raw = res.read(1048577)
                if len(raw) > 1048576:
                    raise GatewayError("Response exceeds bound")
                return res.status, json.loads(raw) if raw else None
        except HTTPError as exc:
            raise GatewayError("GitHub HTTP " + str(exc.code)) from None
        except (URLError, TimeoutError, OSError, ValueError):
            raise GatewayError("GitHub transport or response unavailable") from None


def request_id(sha):
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise GatewayError("Exact lowercase Git commit SHA required")
    request = {"repository": REPOSITORY, "workflow": WORKFLOW_PATH,
               "ref": "main", "expected_sha": sha, "operation": "registry-validation"}
    return hashlib.sha256(json.dumps(request, sort_keys=True,
                                   separators=(",", ":")).encode()).hexdigest()


class Receipts:
    def __init__(self, path):
        path = Path(path)
        # Require a caller-managed private directory, not a repo or temp artifact.
        if not path.is_absolute() or not path.parent.is_dir():
            raise GatewayError("Absolute receipt path in an existing private directory required")
        if path.is_symlink():
            raise GatewayError("Receipt symlinks not supported")
        if os.name == "posix":
            st = path.parent.stat()
            if st.st_uid != os.getuid() or st.st_mode & 0o077:
                raise GatewayError("Receipt directory must be owner-only")
            if path.exists() and (not path.is_file() or path.stat().st_uid != os.getuid()
                                  or path.stat().st_mode & 0o077):
                raise GatewayError("Receipt database must be owner-only")
        old = os.umask(0o077)
        try:
            self.db = sqlite3.connect(path, timeout=5)
            self.db.execute("CREATE TABLE IF NOT EXISTS receipts (id TEXT PRIMARY KEY, sha TEXT NOT NULL, state TEXT NOT NULL, run_id INTEGER)")
            self.db.commit()
        finally:
            os.umask(old)

    def close(self):
        self.db.close()

    def get(self, key):
        row = self.db.execute("SELECT sha,state,run_id FROM receipts WHERE id=?", (key,)).fetchone()
        if row is None:
            return None
        return {"request_id": key, "expected_sha": row[0], "state": row[1], "run_id": row[2]}

    def reserve(self, key, sha):
        # Durable reservation before POST. Even a crash leaves a blocking receipt.
        with self.db:
            cur = self.db.execute("INSERT OR IGNORE INTO receipts VALUES (?,?,?,NULL)",
                                  (key, sha, "SUBMISSION_UNKNOWN"))
            return cur.rowcount == 1

    def record_run(self, key, run_id):
        with self.db:
            self.db.execute("UPDATE receipts SET state='SUBMITTED',run_id=? WHERE id=? AND state='SUBMISSION_UNKNOWN'",
                            (run_id, key))
        return self.get(key)


def dispatch(transport, receipts, sha):
    key = request_id(sha)
    existing = receipts.get(key)
    if existing is not None:
        return existing
    status, ref = transport.call("GET", BASE + "/git/ref/heads/main")
    if status != 200 or ref.get("object", {}).get("sha") != sha:
        raise GatewayError("Main changed or not verified; dispatch blocked")
    status, workflow = transport.call("GET", BASE + "/actions/workflows/" + WORKFLOW)
    if status != 200 or workflow.get("state") != "active" or workflow.get("path") != WORKFLOW_PATH:
        raise GatewayError("Registered workflow not active")
    if not receipts.reserve(key, sha):
        return receipts.get(key)
    # Do not auto-retry any POST, including rejected/malformed/204 responses.
    try:
        status, reply = transport.call("POST", BASE + "/actions/workflows/" + WORKFLOW + "/dispatches",
                                      {"ref": "main", "inputs": {"expected_sha": sha, "request_id": key}})
        run_id = reply.get("workflow_run_id") if isinstance(reply, dict) else None
        if status != 200 or type(run_id) is not int or run_id <= 0 or run_id >= 2**63:
            return receipts.get(key)
    except GatewayError:
        return receipts.get(key)
    return receipts.record_run(key, run_id)


def matches_run(run, run_id, sha):
    return (isinstance(run, dict) and type(run_id) is int and 0 < run_id < 2**63
            and type(run.get("id")) is int and run["id"] == run_id
            and isinstance(run.get("repository"), dict)
            and run["repository"].get("full_name") == REPOSITORY
            and run.get("head_sha") == sha and run.get("head_branch") == "main"
            and run.get("event") == "workflow_dispatch"
            and run.get("path") in (WORKFLOW_PATH, WORKFLOW_PATH + "@main", WORKFLOW_PATH + "@refs/heads/main")
            and run.get("display_title") == "DRVO gateway " + request_id(sha))


def reconcile(transport, receipts, sha):
    """Recover an unknown receipt using read-only correlation; never submit again."""
    key = request_id(sha)
    receipt = receipts.get(key)
    if receipt is None:
        raise GatewayError("No prior submission reservation")
    if receipt["run_id"] is not None:
        return track(transport, receipts, sha)
    blocked = {**receipt, "state": "BLOCKED", "retry_allowed": False}
    try:
        status, payload = transport.call(
            "GET", BASE + "/actions/workflows/" + WORKFLOW
            + "/runs?event=workflow_dispatch&branch=main&head_sha=" + sha + "&per_page=100")
    except GatewayError:
        return {**blocked, "reason": "RUN_SEARCH_UNAVAILABLE"}
    runs = payload.get("workflow_runs") if isinstance(payload, dict) else None
    if (status != 200 or not isinstance(runs, list)
            or type(payload.get("total_count")) is not int
            or payload["total_count"] != len(runs) or len(runs) > 100
            or any(not isinstance(run, dict) for run in runs)):
        return {**blocked, "reason": "RUN_SEARCH_INCOMPLETE"}
    candidates = [run for run in runs if matches_run(run, run.get("id"), sha)]
    if len(candidates) != 1:
        return {**blocked, "reason": "RUN_NOT_FOUND" if not candidates else "MULTIPLE_MATCHING_RUNS"}
    run_id = candidates[0]["id"]
    try:
        status, run = transport.call("GET", BASE + "/actions/runs/" + str(run_id))
    except GatewayError:
        return {**blocked, "reason": "RUN_CONFIRMATION_UNAVAILABLE"}
    if status != 200 or not matches_run(run, run_id, sha):
        return {**blocked, "reason": "RUN_IDENTITY_MISMATCH"}
    receipts.record_run(key, run_id)
    return track(transport, receipts, sha)


def track(transport, receipts, sha):
    key = request_id(sha)
    receipt = receipts.get(key)
    if not receipt:
        raise GatewayError("No recorded dispatch")
    if receipt["run_id"] is None:
        return {**receipt, "state": "BLOCKED", "reason": "UNKNOWN_SUBMISSION_NO_RETRY"}
    status, run = transport.call("GET", BASE + "/actions/runs/" + str(receipt["run_id"]))
    if status != 200 or not matches_run(run, receipt["run_id"], sha):
        return {**receipt, "state": "BLOCKED", "reason": "RUN_IDENTITY_MISMATCH"}
    phase = run.get("status")
    conclusion = run.get("conclusion")
    state = {"queued": "QUEUED", "pending": "QUEUED", "requested": "QUEUED",
             "waiting": "QUEUED", "in_progress": "RUNNING"}.get(phase, "BLOCKED")
    if phase == "completed":
        # Completion of CI is not completion of an application deployment.
        state = "VERIFYING" if conclusion == "success" else "FAILED"
    result = {**receipt, "state": state, "github_status": phase,
              "github_conclusion": conclusion,
              "run_url": "https://github.com/" + REPOSITORY + "/actions/runs/" + str(receipt["run_id"])}
    if phase == "completed" and conclusion != "success":
        result.update(diagnose_failure(transport, receipt["run_id"]))
    return result


def diagnose_failure(transport, run_id):
    """Return bounded failure evidence, not raw potentially sensitive logs."""
    try:
        status, payload = transport.call("GET", BASE + "/actions/runs/" + str(run_id) + "/jobs?per_page=100")
    except GatewayError:
        return {"state": "BLOCKED", "reason": "JOB_METADATA_UNAVAILABLE", "retry_allowed": False}
    jobs = payload.get("jobs") if isinstance(payload, dict) else None
    if status != 200 or not isinstance(jobs, list) or not jobs or payload.get("total_count") != len(jobs):
        return {"state": "BLOCKED", "reason": "JOB_METADATA_INCOMPLETE", "retry_allowed": False}
    failed = [j for j in jobs if j.get("conclusion") in ("failure", "timed_out", "startup_failure")]
    if not failed:
        return {"state": "BLOCKED", "reason": "NO_FAILED_JOB_EVIDENCE", "retry_allowed": False}
    if any(j.get("run_id") != run_id or not isinstance(j.get("steps"), list) or not j["steps"]
           for j in failed):
        return {"state": "BLOCKED", "reason": "FAILED_WITHOUT_STEP_EVIDENCE", "retry_allowed": False}
    evidence = []
    for job in failed:
        for step in job["steps"]:
            if step.get("conclusion") in ("failure", "timed_out", "startup_failure"):
                if type(job.get("id")) is int and type(step.get("number")) is int:
                    evidence.append({"job_id": job["id"], "step_number": step["number"],
                                     "conclusion": step["conclusion"]})
    if not evidence:
        return {"state": "BLOCKED", "reason": "FAILED_STEP_NOT_IDENTIFIED", "retry_allowed": False}
    return {"state": "FAILED", "reason": "STEP_FAILURE_REVIEW_REQUIRED",
            "failed_steps": evidence[:20], "retry_allowed": False}



def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["dispatch", "track", "reconcile"])
    parser.add_argument("--expected-sha", required=True)
    parser.add_argument("--receipts", required=True)
    args = parser.parse_args(argv)
    try:
        request_id(args.expected_sha)
        from gateway_routes import pilot_route
        from project_lookup import REGISTRY
        pilot_route(json.loads(REGISTRY.read_text(encoding="utf-8")))
        token = os.environ.pop("DRVO_GITHUB_INSTALLATION_TOKEN", "")
        transport = GitHubTransport(token)
        with closing(Receipts(args.receipts)) as receipts:
            result = {"dispatch": dispatch, "track": track, "reconcile": reconcile}[args.operation](
                transport, receipts, args.expected_sha)
        print(json.dumps(result, indent=2))
        return 2 if result["state"] in ("BLOCKED", "FAILED", "SUBMISSION_UNKNOWN") else 0
    except (GatewayError, sqlite3.Error, OSError, ValueError, AttributeError):
        print("Gateway blocked; verify local receipt storage, token and GitHub access", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
