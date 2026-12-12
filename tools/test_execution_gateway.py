import tempfile
from pathlib import Path
import unittest

from execution_gateway import (BASE, REPOSITORY, WORKFLOW, WORKFLOW_PATH, GatewayError,
                               Receipts, dispatch, track, request_id)

SHA = "a"*40


class FakeTransport:
    def __init__(self):
        self.calls = []
        self.ref_sha = SHA
        self.workflow_state = "active"
        self.response = (200, {"workflow_run_id": 123})
        self.run = {"id": 123, "repository": {"full_name": REPOSITORY},
                    "head_sha": SHA, "head_branch": "main", "event": "workflow_dispatch",
                    "path": WORKFLOW_PATH, "status": "completed", "conclusion": "success"}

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
        if path == BASE + "/actions/runs/123":
            return 200, self.run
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
                             ("repository", {"full_name": "other/repo"})):
            original = self.transport.run[field]
            self.transport.run[field] = wrong
            self.assertEqual(track(self.transport, self.receipts, SHA)["reason"], "RUN_IDENTITY_MISMATCH")
            self.transport.run[field] = original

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
