import tempfile
from pathlib import Path
import unittest

from execution_gateway import (BASE, REPOSITORY, WORKFLOW, WORKFLOW_PATH, GatewayError,
                               Receipts, dispatch, track, request_id, GitHubTransport, reconcile)

SHA = "a"*40


class FakeTransport:
    def __init__(self):
        self.calls = []
        self.ref_sha = SHA
        self.workflow_state = "active"
        self.response = (200, {"workflow_run_id": 123})
        self.run = {"id": 123, "repository": {"full_name": REPOSITORY},
                    "head_sha": SHA, "head_branch": "main", "event": "workflow_dispatch",
                    "path": WORKFLOW_PATH + "@main", "display_title": "DRVO gateway " + request_id(SHA),
                    "status": "completed", "conclusion": "success"}
        self.search = {"total_count": 1, "workflow_runs": [self.run.copy()]}
        self.jobs = {"total_count": 1, "jobs": [{"id": 456, "run_id": 123, "conclusion": "failure",
                      "steps": [{"number": 2, "conclusion": "failure"}]}]}

    def call(self, method, path, payload=None):
        self.calls.append((method, path, payload))
        if path == BASE + "/git/ref/heads/main":
            return 200, {"object": {"sha": self.ref_sha}}
        if path == BASE + "/actions/workflows/" + WORKFLOW:
            return 200, {"state": self.workflow_state, "path": WORKFLOW_PATH}
        if path == BASE + "/actions/workflows/" + WORKFLOW + "/dispatches":
            if isinstance(self.response, Exception):
                raise self.response
            return self.response
        if path == BASE + "/actions/workflows/" + WORKFLOW + "/runs?event=workflow_dispatch&branch=main&head_sha=" + SHA + "&per_page=100":
            return 200, self.search
        if path == BASE + "/actions/runs/123":
            return 200, self.run
        if path == BASE + "/actions/runs/123/jobs?per_page=100":
            if isinstance(self.jobs, Exception):
                raise self.jobs
            return 200, self.jobs
        raise AssertionError("Unexpected endpoint")

    @property
    def posts(self):
        return [call for call in self.calls if call[0] == "POST"]


class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "receipts.sqlite"
        self.receipts = Receipts(self.path)
        self.addCleanup(self.receipts.close)
        self.transport = FakeTransport()

    def test_dispatch_and_duplicate(self):
        result = dispatch(self.transport, self.receipts, SHA)
        self.assertEqual(result["run_id"], 123)
        self.assertEqual(result["state"], "SUBMITTED")
        self.assertEqual(self.transport.posts[0][2],
                         {"ref": "main", "inputs": {"expected_sha": SHA, "request_id": request_id(SHA)}})
        self.assertEqual(dispatch(self.transport, self.receipts, SHA), result)
        self.assertEqual(len(self.transport.posts), 1)

    def test_reject_changed_commit_and_disabled_workflow(self):
        self.transport.ref_sha = "b"*40
        with self.assertRaises(GatewayError):
            dispatch(self.transport, self.receipts, SHA)
        self.transport.ref_sha = SHA
        self.transport.workflow_state = "disabled_manually"
        with self.assertRaises(GatewayError):
            dispatch(self.transport, self.receipts, SHA)
        self.assertEqual(self.transport.posts, [])
        self.assertIsNone(self.receipts.get(request_id(SHA)))

    def test_unknown_submission_persists_across_connections(self):
        self.transport.response = GatewayError("transport failure")
        result = dispatch(self.transport, self.receipts, SHA)
        self.assertEqual(result["state"], "SUBMISSION_UNKNOWN")
        other = Receipts(self.path)
        try:
            self.assertEqual(dispatch(self.transport, other, SHA), result)
            self.assertEqual(track(self.transport, other, SHA)["state"], "BLOCKED")
        finally:
            other.close()
        self.assertEqual(len(self.transport.posts), 1)

    def test_missing_run_id_blocks_replay(self):
        self.transport.response = (204, None)
        self.assertEqual(dispatch(self.transport, self.receipts, SHA)["state"], "SUBMISSION_UNKNOWN")
        dispatch(self.transport, self.receipts, SHA)
        self.assertEqual(len(self.transport.posts), 1)

    def test_tracking_never_infers_delivery(self):
        dispatch(self.transport, self.receipts, SHA)
        self.assertEqual(track(self.transport, self.receipts, SHA)["state"], "VERIFYING")
        for status, conclusion, expected in (
            ("queued", None, "QUEUED"), ("in_progress", None, "RUNNING"),
            ("completed", "failure", "FAILED")):
            self.transport.run.update(status=status, conclusion=conclusion)
            self.assertEqual(track(self.transport, self.receipts, SHA)["state"], expected)
        for field, wrong in (("head_sha", "b"*40), ("head_branch", "other"),
                             ("event", "push"), ("path", ".github/workflows/other.yml"),
                             ("display_title", "DRVO gateway wrong-request"),
                             ("repository", {"full_name": "other/repo"})):
            original = self.transport.run[field]
            self.transport.run[field] = wrong
            self.assertEqual(track(self.transport, self.receipts, SHA)["reason"], "RUN_IDENTITY_MISMATCH")
            self.transport.run[field] = original

    def test_failed_without_steps_is_blocked_and_not_retried(self):
        dispatch(self.transport, self.receipts, SHA)
        self.transport.run.update(status="completed", conclusion="failure")
        result = track(self.transport, self.receipts, SHA)
        self.assertEqual(result["state"], "FAILED")
        self.assertEqual(result["failed_steps"], [{"job_id": 456, "step_number": 2, "conclusion": "failure"}])
        self.assertFalse(result["retry_allowed"])
        self.transport.jobs["jobs"][0]["steps"] = None
        result = track(self.transport, self.receipts, SHA)
        self.assertEqual(result["state"], "BLOCKED")
        self.assertEqual(result["reason"], "FAILED_WITHOUT_STEP_EVIDENCE")
        self.transport.jobs = GatewayError("unavailable")
        self.assertEqual(track(self.transport, self.receipts, SHA)["reason"], "JOB_METADATA_UNAVAILABLE")
        self.assertEqual(len(self.transport.posts), 1)

    def test_transport_rejects_unregistered_operations_before_network(self):
        client = GitHubTransport("ghs_fixture-only")
        for method, path in (
            ("DELETE", BASE + "/actions/runs/123"),
            ("POST", BASE + "/actions/runs/123/rerun"),
            ("GET", BASE + "/../other"),
            ("GET", "/repos/other/repo/actions/runs/123"),
            ("POST", BASE + "/actions/workflows/other.yml/dispatches"),
        ):
            with self.subTest(path=path), self.assertRaises(GatewayError):
                client.call(method, path)

    def test_reconcile_unknown_receipt_without_second_post(self):
        self.transport.response = (204, None)
        dispatch(self.transport, self.receipts, SHA)
        result = reconcile(self.transport, self.receipts, SHA)
        self.assertEqual(result["run_id"], 123)
        self.assertEqual(result["state"], "VERIFYING")
        self.assertEqual(self.receipts.get(request_id(SHA))["state"], "SUBMITTED")
        self.assertEqual(len(self.transport.posts), 1)
        self.assertEqual(dispatch(self.transport, self.receipts, SHA)["run_id"], 123)

    def test_reconcile_blocks_missing_ambiguous_and_incomplete_results(self):
        self.transport.response = GatewayError("lost response")
        dispatch(self.transport, self.receipts, SHA)
        for search, reason in (
            ({"total_count": 0, "workflow_runs": []}, "RUN_NOT_FOUND"),
            ({"total_count": 1, "workflow_runs": [{**self.transport.run, "display_title": "wrong"}]}, "RUN_NOT_FOUND"),
            ({"total_count": 2, "workflow_runs": [self.transport.run, {**self.transport.run, "id": 124}]}, "MULTIPLE_MATCHING_RUNS"),
            ({"total_count": 101, "workflow_runs": [self.transport.run]}, "RUN_SEARCH_INCOMPLETE"),
        ):
            with self.subTest(reason=reason):
                self.transport.search = search
                result = reconcile(self.transport, self.receipts, SHA)
                self.assertEqual(result["reason"], reason)
                self.assertFalse(result["retry_allowed"])
                self.assertIsNone(self.receipts.get(request_id(SHA))["run_id"])
        self.assertEqual(len(self.transport.posts), 1)

    def test_reconcile_requires_existing_receipt_and_confirmed_identity(self):
        with self.assertRaises(GatewayError):
            reconcile(self.transport, self.receipts, SHA)
        self.receipts.reserve(request_id(SHA), SHA)
        self.transport.run["head_sha"] = "b"*40
        result = reconcile(self.transport, self.receipts, SHA)
        self.assertEqual(result["reason"], "RUN_IDENTITY_MISMATCH")
        self.assertIsNone(self.receipts.get(request_id(SHA))["run_id"])
        self.assertEqual(self.transport.posts, [])

    def test_invalid_sha_and_receipt_reservation(self):
        for sha in ("main", "a"*39, "A"*40, "../main"):
            with self.assertRaises(GatewayError):
                request_id(sha)
        key = request_id(SHA)
        self.assertTrue(self.receipts.reserve(key, SHA))
        other = Receipts(self.path)
        try:
            self.assertFalse(other.reserve(key, SHA))
        finally:
            other.close()
        self.assertEqual(dispatch(self.transport, self.receipts, SHA)["state"], "SUBMISSION_UNKNOWN")
        self.assertEqual(self.transport.posts, [])


if __name__ == "__main__":
    unittest.main()
