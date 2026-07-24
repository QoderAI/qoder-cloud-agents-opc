"""Dispatcher 翻译 + ADR-012 弹性测试（用确定性 fake 适配器，零网络）。"""
import unittest
from dataclasses import dataclass, field
from typing import Any, Dict, List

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


class FakeAdapter:
    """按脚本逐次返回事件流；每次 start_run 用下一段脚本（模拟重试 = 新 Run）。"""
    def __init__(self, scripts: List[List[Ev]]):
        self.scripts = scripts
        self.calls = 0

    def start_run(self, spec):
        self.calls += 1
        return f"run{self.calls}"

    def stream_events(self, run_id):
        for ev in self.scripts[self.calls - 1]:
            yield ev


class FakeRegistry:
    def __init__(self, adapter):
        self.adapter = adapter

    def get(self, hitl=False, qca_model=None):
        return self.adapter


def create_via_op(op, ws, msg, confirm="确认"):
    """对话形态新流程：派任务先提案卡片，再确认才建。返回确认后的回复（含 task_id）。"""
    op.handle(ws, msg)              # 提案
    return op.handle(ws, confirm)   # 确认 → 真正创建+派发


def _queued_task(svc):
    t = svc.create_task("ws", "创建 power.txt 内容 1024")
    svc.submit(t.id)
    return t


def _dispatcher(svc, adapter):
    return Dispatcher(svc, registry=FakeRegistry(adapter), sleep=lambda _: None)


class TestDispatcher(unittest.TestCase):
    def setUp(self):
        self.store = EventStore(":memory:")
        self.svc = TaskService(self.store)

    def test_happy_path(self):
        adapter = FakeAdapter([[Ev("status", "running"), Ev("step", "正在写文件"),
                                Ev("done", "已创建 power.txt")]])
        t = _queued_task(self.svc)
        final = _dispatcher(self.svc, adapter).run_task(t.id)
        self.assertEqual(final, TaskStatus.REVIEW.value)
        types = [e.type for e in self.store.get_events(t.id)]
        self.assertIn(EventType.RUN_DISPATCHED, types)
        self.assertIn(EventType.ARTIFACT, types)   # 最终答复登记为文本产物
        self.assertEqual(adapter.calls, 1)

    def test_mixed_final_splits_process_from_deliverable(self):
        mixed = ("我先读取现有报告。\n\nNow I need to update the conclusion.\n\n"
                 "## 结论\n调研已经完成。\n\n## 交付物\n- `reports/research.md`\n\n"
                 "## 验证\n- 已检查文件存在。")
        adapter = FakeAdapter([[Ev("step", mixed), Ev("done", mixed)]])
        t = _queued_task(self.svc)
        final = _dispatcher(self.svc, adapter).run_task(t.id)
        self.assertEqual(final, TaskStatus.REVIEW.value)
        acts = [e.payload for e in self.store.get_events(t.id) if e.type == EventType.ACTIVITY]
        delivered = [a["text"] for a in acts if a.get("deliverable")]
        process = [a["text"] for a in acts if a.get("process")]
        self.assertEqual(len(delivered), 1)
        self.assertIn("## 结论", delivered[0])
        self.assertNotIn("Now I need", delivered[0])
        self.assertTrue(any("Now I need" in p for p in process))
        traces = [e.payload.get("text", "") for e in self.store.get_events(t.id)
                  if e.type == EventType.RUN_EVENT]
        self.assertTrue(any("Now I need" in x for x in traces))

    def test_transient_retry_then_success(self):
        adapter = FakeAdapter([
            [Ev("status", "running"),
             Ev("error", "Sandbox manager http://cloud-sandbox-manager.qoder.svc:8091 status 500")],
            [Ev("status", "running"), Ev("done", "这次成功了")],
        ])
        t = _queued_task(self.svc)
        final = _dispatcher(self.svc, adapter).run_task(t.id)
        self.assertEqual(final, TaskStatus.REVIEW.value)
        self.assertEqual(adapter.calls, 2)  # 重试了一次
        # 人话进展里不应泄漏内部地址
        acts = [e.payload.get("text", "") for e in self.store.get_events(t.id)
                if e.type == EventType.ACTIVITY]
        self.assertFalse(any("qoder.svc" in a for a in acts))

    def test_hollow_success_triggers_retry(self):
        adapter = FakeAdapter([
            [Ev("status", "running"),
             Ev("log", "工具返回", {"content": "Sandbox environment initialization failed, tools unavailable",
                                   "is_error": True}),
             Ev("done", "抱歉，我没能完成。")],   # 空壳 end_turn
            [Ev("status", "running"), Ev("done", "真正完成了")],
        ])
        t = _queued_task(self.svc)
        final = _dispatcher(self.svc, adapter).run_task(t.id)
        self.assertEqual(final, TaskStatus.REVIEW.value)
        self.assertEqual(adapter.calls, 2)

    def test_corrupt_output_triggers_retry(self):
        leak = "` 标签），从而注入上下文。" + "x" * 120 + "\n<parameter=old_string>\nfoo\n</parameter>\n</function>"
        adapter = FakeAdapter([
            [Ev("status", "running"), Ev("done", leak)],
            [Ev("status", "running"), Ev("done", "## 结论\nManaged Agents 调研完成。")],
        ])
        t = _queued_task(self.svc)
        final = _dispatcher(self.svc, adapter).run_task(t.id)
        self.assertEqual(final, TaskStatus.REVIEW.value)
        self.assertEqual(adapter.calls, 2)
        acts = [e.payload.get("text", "") for e in self.store.get_events(t.id)
                if e.type == EventType.ACTIVITY]
        self.assertFalse(any("<parameter" in a for a in acts))

    def test_non_retryable_fails_with_human_reason(self):
        adapter = FakeAdapter([[Ev("error", "401 Unauthorized: invalid token expired")]])
        t = _queued_task(self.svc)
        final = _dispatcher(self.svc, adapter).run_task(t.id)
        self.assertEqual(final, TaskStatus.FAILED.value)
        self.assertEqual(adapter.calls, 1)  # 不重试
        failed = [e for e in self.store.get_events(t.id) if e.type == EventType.FAILED]
        self.assertTrue(failed and failed[0].payload["reason"])

    def test_retry_exhausted_fails(self):
        scripts = [[Ev("error", "Sandbox manager 500 internal_error")] for _ in range(4)]
        adapter = FakeAdapter(scripts)
        t = _queued_task(self.svc)
        final = Dispatcher(self.svc, registry=FakeRegistry(adapter),
                           max_attempts=4, sleep=lambda _: None).run_task(t.id)
        self.assertEqual(final, TaskStatus.FAILED.value)
        self.assertEqual(adapter.calls, 4)


if __name__ == "__main__":
    unittest.main()
