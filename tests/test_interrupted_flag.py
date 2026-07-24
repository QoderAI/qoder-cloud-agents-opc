"""task_detail interrupted 标记（P0 重启恢复）。"""
import tempfile
import unittest

from fastapi.testclient import TestClient

from app.api.server import build_app
from app.domain.events import EventType
from app.fs.store import FsStore
from app.services.project_service import ProjectService
from app.services.task_service import TaskService


class TestInterruptedFlag(unittest.TestCase):
    def test_interrupted_true_after_reconcile_activity(self):
        root = tempfile.mkdtemp(prefix="operra-intr-")
        store = FsStore(root)
        psvc = ProjectService(store)
        svc = TaskService(store)
        p = psvc.create_project("ws_default", "P", "g")
        t = svc.create_task("ws_default", "job", project_id=p.id)
        svc.submit(t.id)
        svc.mark_running(t.id, "cloud_qca", "r1")
        svc.activity(t.id, "上次执行被中断（服务重启/断流），已自动收口为待验收。")
        svc.to_review(t.id)
        c = TestClient(build_app(":memory:", workspace_root=root))
        r = c.get(f"/api/tasks/{t.id}")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json().get("interrupted"))


if __name__ == "__main__":
    unittest.main()
