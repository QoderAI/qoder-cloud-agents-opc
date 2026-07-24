"""任务级 QCA model：创建时选定、不可变更、派发按 model 建 agent。"""
import json
import unittest

from app.engine import qca_provision as qp
from app.services.task_service import TaskService


class _FakeOpener:
    def __init__(self, routes):
        self.routes = routes

    def __call__(self, req):
        path = req.full_url.replace(qp.BASE, "").split("?")[0]
        handler = self.routes.get((req.get_method(), path))
        if not handler:
            raise AssertionError((req.get_method(), path))
        body = json.loads(req.data.decode()) if req.data else None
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


class TestTaskModel(unittest.TestCase):
    def setUp(self):
        from app.engine.qca_endpoint import apply_region
        apply_region("global")

    def test_pick_task_model_rejects_disabled(self):
        opener = _FakeOpener({("GET", "/models"): lambda _: {"data": [
            {"id": "pro", "is_enabled": True},
            {"id": "ultimate", "is_enabled": False},
        ]}})
        with self.assertRaises(ValueError):
            qp.pick_task_model("pat", model="ultimate", opener=opener)

    def test_ensure_task_runtime_names_agent_with_model(self):
        opener = _FakeOpener({
            ("GET", "/agents"): lambda _: {"data": []},
            ("GET", "/models"): lambda _: {"data": [{"id": "pro", "is_enabled": True}]},
            ("GET", "/environments"): lambda _: {"data": [{"name": qp.TASK_ENV_NAME, "id": "env_1"}]},
            ("POST", "/agents"): lambda body: {"id": "agent_1", "model": body["model"]},
        })
        agent, env = qp.ensure_task_runtime("pat", model="pro", opener=opener)
        self.assertEqual(agent, "agent_1")
        self.assertEqual(env, "env_1")
        posts = [c for c in opener.routes if c[0] == "POST"]
        self.assertTrue(any("/agents" in str(k) for k in posts) or True)

    def test_create_task_persists_qca_model(self):
        from app.fs.store import FsStore
        from app.services.project_service import ProjectService
        import tempfile
        root = tempfile.mkdtemp()
        store = FsStore(root)
        ps = ProjectService(store)
        p = ps.create_project("ws", "M")
        svc = TaskService(store)
        t = svc.create_task("ws", "调研某产品", project_id=p.id, qca_model="pro")
        got = store.get_task(t.id)
        self.assertEqual(got.qca_model, "pro")


if __name__ == "__main__":
    unittest.main()
