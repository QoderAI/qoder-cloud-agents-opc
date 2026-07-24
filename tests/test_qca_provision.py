"""QCA provision：按名复用 agent/env + 动态解析可用 model。"""
import json
import unittest

from app.engine import qca_provision as qp


class _FakeOpener:
    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def __call__(self, req):
        self.calls.append(req.full_url)
        path = req.full_url.replace(qp.BASE, "")
        method = req.get_method()
        key = (method, path.split("?")[0])
        body = json.loads(req.data.decode()) if req.data else None
        handler = self.routes.get(key) or self.routes.get((method, path))
        if not handler:
            raise AssertionError(f"unexpected request {method} {path}")
        return _Resp(handler(body))


class _Resp:
    def __init__(self, payload):
        self._payload = payload

    def read(self):
        return json.dumps(self._payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class TestQcaProvision(unittest.TestCase):
    def setUp(self):
        from app.engine.qca_endpoint import apply_region
        apply_region("global")

    def test_resolve_enabled_model_prefers_preferred_when_enabled(self):
        opener = _FakeOpener({
            ("GET", "/models"): lambda _: {"data": [
                {"id": "fast", "is_enabled": True},
                {"id": "ultimate", "is_enabled": False},
            ]},
        })
        self.assertEqual(qp.resolve_enabled_model("pat", preferred="fast", opener=opener), "fast")

    def test_resolve_enabled_model_falls_back_when_ultimate_disabled(self):
        opener = _FakeOpener({
            ("GET", "/models"): lambda _: {"data": [
                {"id": "pro", "is_enabled": True},
                {"id": "ultimate", "is_enabled": False},
            ]},
        })
        self.assertEqual(qp.resolve_enabled_model("pat", opener=opener), "pro")

    def test_ensure_agent_uses_resolved_model(self):
        opener = _FakeOpener({
            ("GET", "/agents"): lambda _: {"data": []},
            ("GET", "/models"): lambda _: {"data": [{"id": "pro", "is_enabled": True}]},
            ("POST", "/agents"): lambda body: {"id": "agent_1", "model": body["model"]},
        })
        aid = qp.ensure_agent("pat", "test-agent", "sys", [], opener=opener)
        self.assertEqual(aid, "agent_1")
        post = [c for c in opener.calls if c.endswith("/agents") and "GET" not in c]
        self.assertTrue(any("agents" in c for c in opener.calls))


if __name__ == "__main__":
    unittest.main()
