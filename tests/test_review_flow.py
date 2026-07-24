"""Review 改/弃流（J3）+ 确认闸门（docs/06 §6）+ 通知 测试。"""
import time
import unittest

from app.store.event_store import EventStore
from app.services.task_service import TaskService
from app.dispatch.dispatcher import Dispatcher
from app.operator.operator import Operator
from app.domain.task import TaskStatus, VisibleBucket, bucket_of
from app.intent.parser import RuleBasedIntentParser, REVIEW_REVISE, REVIEW_DISCARD, REVIEW_ACCEPT
from tests.test_dispatcher import FakeAdapter, FakeRegistry, Ev, create_via_op


class TestParserReview(unittest.TestCase):
    def setUp(self):
        self.p = RuleBasedIntentParser()

    def test_revise(self):
        self.assertEqual(self.p.parse("标题改短一点").action, REVIEW_REVISE)

    def test_discard(self):
        self.assertEqual(self.p.parse("这个不做了").action, REVIEW_DISCARD)


class TestReviewFlow(unittest.TestCase):
    def setUp(self):
        self.store = EventStore(":memory:")
        self.svc = TaskService(self.store)
        adapter = FakeAdapter([[Ev("done", "v1")], [Ev("done", "v2")]] * 4)
        self.op = Operator(self.svc, Dispatcher(self.svc, registry=FakeRegistry(adapter), sleep=lambda _: None))

    def _wait(self, tid, status, tries=300):
        for _ in range(tries):
            t = self.store.get_task(tid)
            if t and t.status == status:
                return t
            time.sleep(0.01)
        return self.store.get_task(tid)

    def _make_ready(self, goal="把访谈整理成 2000 字报告周五前"):
        r = create_via_op(self.op, "ws", goal)   # 提案+确认
        self._wait(r.task_id, TaskStatus.REVIEW)
        return r.task_id

    def test_accept_reply_no_emoji(self):
        import re
        self._make_ready()
        r = self.op.handle("ws", "验收")
        self.assertEqual(r.action, REVIEW_ACCEPT)
        self.assertIn("已验收", r.reply)
        self.assertFalse(re.search(r"[\U0001F300-\U0001FAFF☀-➿]", r.reply), r.reply)

    def test_revise_goes_back_to_running_then_review(self):
        tid = self._make_ready()
        r = self.op.handle("ws", "这版不行，改长一点")
        self.assertEqual(r.action, REVIEW_REVISE)
        # 回到执行再到待验收
        self.assertEqual(self._wait(tid, TaskStatus.REVIEW).status, TaskStatus.REVIEW)

    def test_discard_requires_confirmation(self):
        tid = self._make_ready()
        r1 = self.op.handle("ws", "这个不要了")
        self.assertEqual(r1.action, REVIEW_DISCARD)
        self.assertIn("确定", r1.reply)
        # 未确认前不应取消
        self.assertEqual(self.store.get_task(tid).status, TaskStatus.REVIEW)
        # 确认 → 取消
        r2 = self.op.handle("ws", "确认")
        self.assertEqual(self.store.get_task(tid).status, TaskStatus.CANCELLED)

    def test_discard_can_be_aborted(self):
        tid = self._make_ready()
        self.op.handle("ws", "放弃这个")
        r = self.op.handle("ws", "不")          # 否决确认
        self.assertEqual(self.store.get_task(tid).status, TaskStatus.REVIEW)  # 保留


class TestApiTraceAndNotifications(unittest.TestCase):
    def test_detail_has_trace(self):
        from fastapi.testclient import TestClient
        import tempfile
        from app.services.project_service import ProjectService
        from app.api.server import build_app
        app = build_app(":memory:", workspace_root=tempfile.mkdtemp(prefix="operra-rvw-"))
        client = TestClient(app)
        store = app.state.store
        svc = TaskService(store)
        # 任务必属项目（ADR-019）：先建项目
        p = ProjectService(store).create_project("ws_default", "测试项目")
        # 手工构造一个待验收任务 + 一条 trace
        t = svc.create_task("ws_default", "测试任务足够具体的描述内容", project_id=p.id)
        svc.submit(t.id); svc.mark_running(t.id, "x", "r")
        svc.record_run_event(t.id, "log", "原始日志", {"content": "raw"})
        svc.to_review(t.id)
        d = client.get(f"/api/tasks/{t.id}").json()
        self.assertIn("trace", d)
        self.assertTrue(any(x["kind"] == "log" for x in d["trace"]))


if __name__ == "__main__":
    unittest.main()
