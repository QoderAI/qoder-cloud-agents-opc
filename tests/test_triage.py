"""Triage 信息充足判定 + Operator 一次性澄清闭环（J1）。"""
import time
import unittest

from app.services.triage import RuleBasedTriage
from app.store.event_store import EventStore
from app.services.task_service import TaskService
from app.dispatch.dispatcher import Dispatcher
from app.operator.operator import Operator
from app.domain.task import TaskStatus
from app.domain.events import EventType
from tests.test_dispatcher import FakeAdapter, FakeRegistry, Ev, create_via_op


class TestRuleTriage(unittest.TestCase):
    def setUp(self):
        self.t = RuleBasedTriage()

    def test_vague_needs_clarify(self):
        for g in ["做个网站", "弄一下", "写个东西", "搞个app", ""]:
            self.assertFalse(self.t.assess(g).sufficient, f"{g!r} 应判定信息不足")
        self.assertTrue(self.t.assess("做个网站").questions)

    def test_detailed_is_sufficient(self):
        g = "把上周 3 篇访谈整理成一份 2000 字的市场分析报告，本周五前要"
        self.assertTrue(self.t.assess(g).sufficient)

    def test_context_relaxes(self):
        # 有附件/上下文时放宽
        self.assertTrue(self.t.assess("改一下", context=["spec.pdf"]).sufficient)

class TestOperatorClarify(unittest.TestCase):
    def setUp(self):
        self.store = EventStore(":memory:")
        self.svc = TaskService(self.store)
        adapter = FakeAdapter([[Ev("done", "做好了")]] * 5)
        self.op = Operator(self.svc, Dispatcher(self.svc, registry=FakeRegistry(adapter), sleep=lambda _: None))

    def _wait(self, tid, status, tries=300):
        for _ in range(tries):
            t = self.store.get_task(tid)
            if t and t.status == status:
                return t
            time.sleep(0.01)
        return self.store.get_task(tid)

    def test_vague_create_then_clarify_then_run(self):
        self.op.handle("ws", "做个网站")          # 提案
        r = self.op.handle("ws", "确认")          # 确认 → 信息不足 → 进澄清
        tid = r.task_id
        self.assertEqual(self.store.get_task(tid).status, TaskStatus.CLARIFYING)
        self.assertIn("确认", r.reply)
        reqs = [e for e in self.store.get_events(tid) if e.type == EventType.INPUT_REQUESTED]
        self.assertTrue(reqs)
        # 补充信息 → 排队执行 → 待验收
        r2 = self.op.handle("ws", "一个卖手冲咖啡的单页电商，参考 Apple 风格，下周一上线")
        self.assertEqual(r2.task_id, tid)
        self.assertEqual(self._wait(tid, TaskStatus.REVIEW).status, TaskStatus.REVIEW)

    def test_detailed_create_runs_directly(self):
        r = create_via_op(self.op, "ws", "把上周访谈整理成一份 2000 字市场分析报告，周五前")
        self.assertEqual(self._wait(r.task_id, TaskStatus.REVIEW).status, TaskStatus.REVIEW)


if __name__ == "__main__":
    unittest.main()
