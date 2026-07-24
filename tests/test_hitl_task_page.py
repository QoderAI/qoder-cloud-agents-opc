"""HITL 任务页闭环（UX-1）：卡点问题进 conversation；任务页回复优先唤醒等待中的派发线程。"""
import tempfile
import unittest

from fastapi.testclient import TestClient

from app.api.server import build_app
from app.domain.task import TaskStatus
from app.fs.store import FsStore
from app.services.project_service import ProjectService
from app.services.task_service import TaskService


class TestHitlTaskPage(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="operra-hitl-page-")
        self.app = build_app(":memory:", workspace_root=self.root)
        self.c = TestClient(self.app)
        self.store = FsStore(self.root)
        psvc = ProjectService(self.store)
        self.svc = TaskService(self.store)
        p = psvc.create_project("ws_default", "测试项目", "目标")
        self.t = self.svc.create_task("ws_default", "写报告", project_id=p.id)
        self.svc.submit(self.t.id)
        self.svc.mark_running(self.t.id, "cloud_qca", "run1")
        self.svc.request_input(self.t.id, "主色调用什么？", options=["品牌蓝", "暖色"])

    def test_conversation_includes_input_requested(self):
        d = self.c.get(f"/api/tasks/{self.t.id}").json()
        asks = [m for m in d["conversation"] if m.get("ask")]
        self.assertEqual(len(asks), 1)
        self.assertEqual(asks[0]["role"], "bot")
        self.assertIn("主色调用什么？", asks[0]["text"])
        self.assertIn("· 品牌蓝", asks[0]["text"])
        self.assertIn("· 暖色", asks[0]["text"])

    def test_message_resolves_pending_checkpoint(self):
        # 模拟派发线程正在等卡点：登记 pending 槽位（真实场景由 dispatcher run 循环登记）
        disp = self.app.state.dispatcher
        q = disp._register_pending(self.t.id)
        r = self.c.post(f"/api/tasks/{self.t.id}/message", json={"text": "用品牌蓝"}).json()
        self.assertTrue(r["ok"])
        decision = q.get_nowait()
        self.assertEqual(decision.kind, "answer")
        self.assertEqual(decision.text, "用品牌蓝")
        # 端点不越权转移状态——收口由被唤醒的派发线程自己 provide_input 完成
        self.assertEqual(self.store.get_task(self.t.id).status, TaskStatus.NEEDS_INPUT)

    def test_message_fallback_without_pending(self):
        # 没有线程在等（如重启后孤儿态）→ 走老路：直接记录回答并拉回 RUNNING
        r = self.c.post(f"/api/tasks/{self.t.id}/message", json={"text": "用暖色"}).json()
        self.assertTrue(r["ok"])
        self.assertEqual(self.store.get_task(self.t.id).status, TaskStatus.RUNNING)


if __name__ == "__main__":
    unittest.main()
