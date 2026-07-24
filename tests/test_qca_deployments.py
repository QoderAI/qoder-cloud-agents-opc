"""QCA Deployment API 原语：云端调度不依赖 Operra 本地进程。"""
import json
import unittest

from app.engine.qca import QcaAdapter


class _Response:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return json.dumps(self.payload).encode()


class TestQcaDeployments(unittest.TestCase):
    def setUp(self):
        self.adapter = QcaAdapter("pat", "agent_1", "env_1")
        self.calls = []

        def request(method, path, body=None, stream=False):
            self.calls.append((method, path, body, stream))
            if path.endswith("/runs?limit=100"):
                return _Response({"data": [{"id": "drun_1", "session_id": "sess_1"}]})
            return _Response({"id": "dep_1", "status": "active"})

        self.adapter._req = request

    def test_create_update_and_lifecycle_paths(self):
        body = {"name": "weekly", "schedule": {"type": "cron", "expression": "0 9 * * 1",
                                                  "timezone": "Asia/Shanghai"}}
        self.assertEqual(self.adapter.create_deployment(body)["id"], "dep_1")
        self.adapter.update_deployment("dep_1", {"name": "weekly-2"})
        self.adapter.pause_deployment("dep_1")
        self.adapter.unpause_deployment("dep_1")
        self.adapter.run_deployment("dep_1")
        self.adapter.archive_deployment("dep_1")
        self.assertEqual([(x[0], x[1]) for x in self.calls], [
            ("POST", "/deployments"),
            ("POST", "/deployments/dep_1"),
            ("POST", "/deployments/dep_1/pause"),
            ("POST", "/deployments/dep_1/unpause"),
            ("POST", "/deployments/dep_1/run"),
            ("POST", "/deployments/dep_1/archive"),
        ])

    def test_list_runs_caps_limit_and_encodes_cursor(self):
        self.adapter.list_deployment_runs("dep_1", limit=999, triggered_after="2026-07-13T01:02:03+00:00")
        method, path, _, _ = self.calls[-1]
        self.assertEqual(method, "GET")
        self.assertIn("limit=100", path)
        self.assertIn("triggered_after=2026-07-13T01%3A02%3A03%2B00%3A00", path)


if __name__ == "__main__":
    unittest.main()
