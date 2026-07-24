"""Intent Parser（规则版）+ Operator 编排测试（用 fake 适配器，零网络）。"""
import unittest

from app.intent.parser import (
    RuleBasedIntentParser, TASK_CREATE, QUERY_LIST, QUERY_STATUS, REVIEW_ACCEPT, META_HELP,
)
from app.store.event_store import EventStore
from app.services.task_service import TaskService
from app.dispatch.dispatcher import Dispatcher
from app.operator.operator import Operator
from app.domain.task import TaskStatus
from tests.test_dispatcher import FakeAdapter, FakeRegistry, Ev, create_via_op


class TestParser(unittest.TestCase):
    def setUp(self):
        self.p = RuleBasedIntentParser()

    def test_create_is_default(self):
        i = self.p.parse("帮我做一版产品落地页")
        self.assertEqual(i.action, TASK_CREATE)
        self.assertEqual(i.slots["goal"], "帮我做一版产品落地页")

    def test_list(self):
        self.assertEqual(self.p.parse("现在都有什么在进行？").action, QUERY_LIST)
        self.assertEqual(self.p.parse("有什么需要我的").action, QUERY_LIST)

    def test_status_with_ref(self):
        i = self.p.parse("那个落地页进度如何")
        self.assertEqual(i.action, QUERY_STATUS)
        self.assertEqual(i.target_ref, "落地页")

    def test_accept(self):
        i = self.p.parse("验收「落地页」")
        self.assertEqual(i.action, REVIEW_ACCEPT)
        self.assertEqual(i.target_ref, "落地页")

    def test_help(self):
        self.assertEqual(self.p.parse("你能帮我做什么").action, META_HELP)


class TestOperator(unittest.TestCase):
    def setUp(self):
        self.store = EventStore(":memory:")
        self.svc = TaskService(self.store)
        # 同步派发（run_task 在后台线程；这里用确定性 fake，立刻完成）
        adapter = FakeAdapter([[Ev("status", "running"), Ev("step", "干活中"),
                                Ev("done", "做好了")]] * 5)
        self.disp = Dispatcher(self.svc, registry=FakeRegistry(adapter), sleep=lambda _: None)
        self.op = Operator(self.svc, self.disp)

    def _wait_review(self, task_id, tries=200):
        import time
        for _ in range(tries):
            t = self.store.get_task(task_id)
            if t and t.status in (TaskStatus.REVIEW, TaskStatus.FAILED, TaskStatus.DONE):
                return t
            time.sleep(0.01)
        return self.store.get_task(task_id)

    def test_propose_requires_confirm(self):
        # 对话形态：派任务先提案，不直接建
        r0 = self.op.handle("ws", "做一版落地页")
        self.assertEqual(r0.action, "task.propose")
        self.assertIn("plan", r0.data.get("propose", {}))
        self.assertGreaterEqual(len(r0.data["propose"]["plan"]), 2)
        self.assertEqual(len(self.store.list_tasks("ws")), 0)   # 还没建
        # 取消 → 仍不建
        self.op.handle("ws", "算了")
        self.assertEqual(len(self.store.list_tasks("ws")), 0)

    def test_create_then_list_then_accept(self):
        r = create_via_op(self.op, "ws", "做一版落地页")  # 提案+确认
        self.assertIsNotNone(r.task_id)
        t = self._wait_review(r.task_id)
        self.assertEqual(t.status, TaskStatus.REVIEW)

        rl = self.op.handle("ws", "现在都有什么在进行")
        self.assertEqual(rl.action, QUERY_LIST)
        self.assertIn("有结果", rl.reply)   # ADR-079：待验收 → 有结果

        ra = self.op.handle("ws", "验收「落地页」")
        self.assertEqual(ra.action, REVIEW_ACCEPT)
        self.assertEqual(self.store.get_task(r.task_id).status, TaskStatus.DONE)

    def test_status_query(self):
        # 用足够具体的目标，避免被 Triage 判为信息不足
        r = create_via_op(self.op, "ws", "整理上周的报价信息做一份正式报价单 PDF")
        self._wait_review(r.task_id)
        rs = self.op.handle("ws", "那个报价单进度如何")
        self.assertEqual(rs.action, QUERY_STATUS)
        self.assertIn("报价单", rs.reply)


if __name__ == "__main__":
    unittest.main()
