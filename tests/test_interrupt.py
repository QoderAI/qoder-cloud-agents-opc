"""任务打断（ADR-113）：停当前云端 turn → 任务落歇脚态；会话保留、直接说下一步即续传。
打断绝不能被弹性层当故障重试（否则「停下」变「重跑」）。"""
import tempfile
import unittest
from dataclasses import dataclass, field
from typing import Any, Dict

from fastapi.testclient import TestClient

from app.api.server import build_app
from app.config.service import ConfigService
from app.config.store import ConfigStore
from app.dispatch.dispatcher import Dispatcher
from app.domain.task import TaskStatus
from app.fs.store import FsStore
from app.services.project_service import ProjectService
from app.services.task_service import TaskService


@dataclass
class Ev:
    kind: str
    text: str = ""
    data: Dict[str, Any] = field(default_factory=dict)


class InterruptableAdapter:
    """流到一半触发 hook（模拟用户此刻点了打断），随后 turn 提前收尾（可能空结果/带 error）。"""
    def __init__(self, error_after: bool = False):
        self.cancelled = []
        self.hook = None
        self.error_after = error_after
        self.starts = 0

    def start_run(self, spec):
        self.starts += 1
        return "r1"

    def cancel(self, rid):
        self.cancelled.append(rid)

    def stream_events(self, run_id):
        yield Ev("status", "running")
        yield Ev("step", "请求使用工具 Bash")
        if self.hook:
            self.hook()
        if self.error_after:   # cancel 在有些时序下表现为 error 事件
            yield Ev("error", "session cancelled", {})
        yield Ev("done", "")   # 提前收尾、空结果


class FakeRegistry:
    def __init__(self, a): self.a = a
    def get(self, hitl=False, qca_model=None): return self.a


from tests._repo_helper import bind_project_git


def _mk(adapter):
    import subprocess
    root = tempfile.mkdtemp(prefix="operra-intr-")
    store = FsStore(root); svc = TaskService(store); psvc = ProjectService(store)
    p = psvc.create_project("ws", "P", "g")
    bind_project_git(store, p.id)
    t = svc.create_task("ws", "跑一个长活儿", project_id=p.id); svc.submit(t.id)
    disp = Dispatcher(svc, registry=FakeRegistry(adapter),
                      config_service=ConfigService(ConfigStore(":memory:"), None),
                      sleep=lambda _: None)
    return store, svc, t, disp


class TestInterrupt(unittest.TestCase):
    def test_interrupt_mid_stream_lands_review_no_retry(self):
        a = InterruptableAdapter()
        store, svc, t, disp = _mk(a)
        a.hook = lambda: disp.interrupt(t.id)
        final = disp.run_task(t.id)
        self.assertEqual(final, TaskStatus.REVIEW.value)             # 停到歇脚态（可直接续聊）
        self.assertEqual(a.cancelled, ["r1"])                        # 云端 turn 被 cancel
        acts = [e.payload.get("text", "") for e in store.get_events(t.id)]
        self.assertTrue(any("停下" in x for x in acts))
        self.assertFalse(any("重新派发" in x for x in acts), "打断不能被当故障重试")
        self.assertEqual(a.starts, 1, "只有首轮派发这一次 start_run，打断后不应有重试的第二次")
        with disp._act_lock:                                         # 登记必被清理
            self.assertNotIn(t.id, disp._active)
            self.assertNotIn(t.id, disp._interrupts)

    def test_interrupt_with_error_event_still_lands_not_retries(self):
        # cancel 引发 error 事件 → 弹性层本想重试；打断检查点③必须先接住
        a = InterruptableAdapter(error_after=True)
        store, svc, t, disp = _mk(a)
        a.hook = lambda: disp.interrupt(t.id)
        final = disp.run_task(t.id)
        self.assertEqual(final, TaskStatus.REVIEW.value)
        acts = [e.payload.get("text", "") for e in store.get_events(t.id)]
        self.assertFalse(any("重新派发" in x for x in acts))

    def test_interrupt_with_platform_cancel_not_retried(self):
        """用户打断 + QCA stop_reason=cancel → 落 REVIEW，不走 turn_cancelled 弹性重试。"""
        class CancelOnInterrupt(InterruptableAdapter):
            def stream_events(self, run_id):
                yield Ev("status", "running")
                if self.hook:
                    self.hook()
                yield Ev("step", "Turn cancelled")
                yield Ev("done", "", {"stop_reason": "cancel"})

        a = CancelOnInterrupt()
        store, svc, t, disp = _mk(a)
        a.hook = lambda: disp.interrupt(t.id)
        final = disp.run_task(t.id)
        self.assertEqual(final, TaskStatus.REVIEW.value)
        acts = [e.payload.get("text", "") for e in store.get_events(t.id)]
        self.assertFalse(any("重新派发" in x for x in acts))
        self.assertFalse(any(x.strip().lower() == "turn cancelled" for x in acts))

    def test_interrupt_before_dispatch_cancels_queued(self):
        # 还没跑起来（QUEUED）就打断 → 取消（终态，但任务永远可追加=说话即 reopen）
        a = InterruptableAdapter()
        store, svc, t, disp = _mk(a)
        disp.interrupt(t.id)
        final = disp.run_task(t.id)
        self.assertEqual(final, TaskStatus.CANCELLED.value)
        self.assertEqual(a.cancelled, [], "没有活跃运行就没有可 cancel 的云端 turn")

    def test_partial_buffered_during_stream_and_cleared(self):
        """打字机（ADR-114）：partial 事件进内存缓冲（可供 /stream 轮询），不进事件日志；
        完整消息落地（step）即清；运行结束兜底清。"""
        seen_mid = {}

        class PartialAdapter:
            def start_run(self, spec): return "r1"
            def cancel(self, rid): pass
            def stream_events(_self, run_id):
                yield Ev("partial", "正在写第一段")
                seen_mid["during"] = disp.partial_text(t.id)          # 流中可读到
                yield Ev("step", "第一段写完了")
                seen_mid["after_step"] = disp.partial_text(t.id)      # step 落地即清
                yield Ev("done", "全部完成")

        a = PartialAdapter()
        store, svc, t, disp = _mk(a)
        disp.run_task(t.id)
        self.assertEqual(seen_mid["during"], "正在写第一段")
        self.assertIsNone(seen_mid["after_step"])
        self.assertIsNone(disp.partial_text(t.id))                    # 收尾兜底清
        texts = [e.payload.get("text", "") for e in store.get_events(t.id)]
        self.assertNotIn("正在写第一段", texts, "partial 不落事件日志")

    def test_api_interrupt(self):
        root = tempfile.mkdtemp(prefix="operra-intrapi-")
        app = build_app(db_path=":memory:", workspace_root=root)
        client = TestClient(app)
        side = FsStore(root); svc = TaskService(side); psvc = ProjectService(side)
        p = psvc.create_project("ws_default", "P", "g")
        # 孤儿 running（重启后没线程）→ 服务端直接安全收口
        t = svc.create_task("ws_default", "孤儿运行", project_id=p.id)
        svc.submit(t.id); svc.mark_running(t.id, "cloud_qca", "sess_x")
        r = client.post(f"/api/tasks/{t.id}/interrupt").json()
        self.assertTrue(r["ok"])
        self.assertEqual(client.get(f"/api/tasks/{t.id}").json()["status"], "review")
        # 非执行中 → 婉拒
        r2 = client.post(f"/api/tasks/{t.id}/interrupt").json()
        self.assertFalse(r2["ok"])
        # 不存在 → 404
        self.assertEqual(client.post("/api/tasks/task_nope/interrupt").status_code, 404)


if __name__ == "__main__":
    unittest.main()
