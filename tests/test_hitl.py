"""HITL（J2）测试：执行中卡点 → 对话批准/否决 → 续跑。用 fake 适配器，零网络。"""
import threading
import time
import unittest

from app.store.event_store import EventStore
from app.services.task_service import TaskService
from app.dispatch.dispatcher import Dispatcher
from app.operator.operator import Operator
from app.domain.task import TaskStatus
from app.domain.events import EventType
from tests.test_dispatcher import Ev, FakeRegistry, create_via_op


class HitlAdapter:
    """模拟 QCA HITL：yield action_required 后阻塞，等带外 confirm_tool 再续跑（docs/05 §3.3）。"""
    def __init__(self):
        self.confirmed = None
        self.deny_msg = None
        self._gate = threading.Event()
        self.calls = 0

    def start_run(self, spec):
        self.calls += 1
        return "run1"

    def stream_events(self, run_id):
        yield Ev("status", "running")
        yield Ev("action_required", "我要用 Write 创建 power.txt，批准吗？", {"tool_use_ids": ["tu_1"]})
        self._gate.wait(timeout=5)
        if self.confirmed:
            yield Ev("done", "已创建 power.txt")
        else:
            yield Ev("done", f"好的，已取消。{self.deny_msg or ''}")

    def confirm_tool(self, run_id, tool_use_id, allow=True, deny_message=None):
        self.confirmed = allow
        self.deny_msg = deny_message
        self._gate.set()

    def provide_input(self, run_id, text):
        self.confirmed = True
        self._gate.set()


def _setup():
    store = EventStore(":memory:")
    svc = TaskService(store)
    adapter = HitlAdapter()
    disp = Dispatcher(svc, registry=FakeRegistry(adapter), checkpoint_timeout=5, sleep=lambda _: None)
    op = Operator(svc, disp)
    return store, svc, adapter, op


def _wait(store, tid, status, tries=300):
    for _ in range(tries):
        t = store.get_task(tid)
        if t and t.status == status:
            return t
        time.sleep(0.01)
    return store.get_task(tid)


class TestHITL(unittest.TestCase):
    def test_approve_resumes_to_review(self):
        store, svc, adapter, op = _setup()
        r = create_via_op(op, "ws", "帮我创建 power.txt 内容 1024")
        tid = r.task_id
        # 跑到卡点
        self.assertEqual(_wait(store, tid, TaskStatus.NEEDS_INPUT).status, TaskStatus.NEEDS_INPUT)
        self.assertTrue(op.dispatcher.has_pending(tid))
        # 对话批准
        ra = op.handle("ws", "批准")
        self.assertEqual(ra.task_id, tid)
        # 续跑到待验收
        self.assertEqual(_wait(store, tid, TaskStatus.REVIEW).status, TaskStatus.REVIEW)
        self.assertTrue(adapter.confirmed)
        types = [e.type for e in store.get_events(tid)]
        self.assertIn(EventType.INPUT_REQUESTED, types)
        self.assertIn(EventType.INPUT_PROVIDED, types)

    def test_soft_affirm_approves_when_pending(self):
        store, svc, adapter, op = _setup()
        r = create_via_op(op, "ws", "创建 a.txt")
        tid = r.task_id
        _wait(store, tid, TaskStatus.NEEDS_INPUT)
        op.handle("ws", "可以")          # 软肯定，有待确认 → 批准
        self.assertEqual(_wait(store, tid, TaskStatus.REVIEW).status, TaskStatus.REVIEW)
        self.assertTrue(adapter.confirmed)

    def test_deny(self):
        store, svc, adapter, op = _setup()
        r = create_via_op(op, "ws", "创建 b.txt")
        tid = r.task_id
        _wait(store, tid, TaskStatus.NEEDS_INPUT)
        rd = op.handle("ws", "拒绝")
        self.assertEqual(rd.action, "checkpoint.deny")
        _wait(store, tid, TaskStatus.REVIEW)
        self.assertFalse(adapter.confirmed)

    def test_free_text_as_answer_when_pending(self):
        store, svc, adapter, op = _setup()
        r = create_via_op(op, "ws", "创建 c.txt")
        tid = r.task_id
        _wait(store, tid, TaskStatus.NEEDS_INPUT)
        # 卡点等待时，自由文本当作澄清回答（不会新建任务）
        before = len(store.list_tasks("ws"))
        op.handle("ws", "用蓝色主题")
        self.assertEqual(len(store.list_tasks("ws")), before)  # 没新建任务
        _wait(store, tid, TaskStatus.REVIEW)                   # 等后台线程续跑
        self.assertTrue(adapter.confirmed)  # provide_input 走通


if __name__ == "__main__":
    unittest.main()
