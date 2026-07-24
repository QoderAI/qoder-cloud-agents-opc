"""执行期追加指令：本轮跑完后接着执行（连续会话），不是重做（修复①②）。"""
import unittest
from dataclasses import dataclass, field
from typing import Any, Dict

from app.store.event_store import EventStore
from app.services.task_service import TaskService
from app.dispatch.dispatcher import Dispatcher
from app.domain.task import TaskStatus
from app.domain.events import EventType


@dataclass
class Ev:
    kind: str
    text: str = ""
    data: Dict[str, Any] = field(default_factory=dict)


class FakeRegistry:
    def __init__(self, a): self.a = a
    def get(self, hitl=False, qca_model=None): return self.a


class DrainAdapter:
    """第一轮执行途中模拟用户追加一条指令，验证收尾后会自动接着跑第二轮。"""
    def __init__(self, svc, holder):
        self.svc = svc; self.holder = holder; self.calls = 0; self.goals = []
    def start_run(self, spec):
        self.calls += 1; self.goals.append(spec.goal); return f"run{self.calls}"
    def stream_events(self, run_id):
        yield Ev("status", "running")
        if self.calls == 1:   # 执行中：用户经任务对话框追加指令（kind=followup）
            self.svc.store.append_event(self.holder["id"], EventType.INPUT_PROVIDED,
                                        {"answer": "再加个页脚", "kind": "followup"})
        yield Ev("done", "ok")


class TestFollowupDrain(unittest.TestCase):
    def setUp(self):
        self.store = EventStore(":memory:")
        self.svc = TaskService(self.store)

    def test_queued_instruction_continues_after_turn(self):
        holder = {}
        adapter = DrainAdapter(self.svc, holder)
        disp = Dispatcher(self.svc, registry=FakeRegistry(adapter), sleep=lambda _: None)
        t = self.svc.create_task("ws", "做个落地页"); self.svc.submit(t.id); holder["id"] = t.id

        final = disp.run_task(t.id)

        # ① 排队的指令真的被接着执行：跑了两轮
        self.assertEqual(adapter.calls, 2, "执行期追加的指令应触发第二轮执行")
        # 第二轮的目标就是那条追加指令（连续会话）
        self.assertIn("再加个页脚", adapter.goals[1])
        self.assertEqual(final, TaskStatus.REVIEW.value)

        acts = [e.payload.get("text") for e in self.store.get_events(t.id) if e.type == EventType.ACTIVITY]
        # ② 续轮文案是「继续执行」，不是「开始重做」
        self.assertIn("继续执行", acts)
        self.assertNotIn("开始重做", acts)

    def test_no_followup_single_turn(self):
        """没有追加指令时只跑一轮，不会无限续。"""
        class Once:
            def __init__(s): s.calls = 0
            def start_run(s, spec): s.calls += 1; return "r"
            def stream_events(s, run_id):
                yield Ev("status", "running"); yield Ev("done", "ok")
        a = Once()
        disp = Dispatcher(self.svc, registry=FakeRegistry(a), sleep=lambda _: None)
        t = self.svc.create_task("ws", "x"); self.svc.submit(t.id)
        disp.run_task(t.id)
        self.assertEqual(a.calls, 1)


if __name__ == "__main__":
    unittest.main()
