"""QCA stop_reason=cancel 不应误进 REVIEW（用户真机 task_acc975350aec）。"""
import tempfile
import unittest
from dataclasses import dataclass, field
from typing import Any, Dict

from app.config.service import ConfigService
from app.config.store import ConfigStore
from app.dispatch.dispatcher import Dispatcher
from app.domain.events import EventType
from app.domain.task import TaskStatus
from app.fs.store import FsStore
from app.services.project_service import ProjectService
from app.services.task_service import TaskService
from tests._repo_helper import bind_project_git


@dataclass
class Ev:
    kind: str
    text: str = ""
    data: Dict[str, Any] = field(default_factory=dict)


class CancelAdapter:
    def __init__(self):
        self.streams = 0
        self.last_goal = ""

    def start_run(self, spec):
        self.last_goal = spec.goal
        return "sess_1"

    def resume_run(self, sid, spec):
        self.last_goal = spec.goal
        return sid

    def stream_events(self, run_id):
        self.streams += 1
        yield Ev("status", "running")
        if self.streams == 1:   # 首轮正常收尾
            yield Ev("done", "首轮完成", {"stop_reason": "end_turn"})
            return
        if self.streams == 2:   # 续传第一次 → 平台 cancel
            yield Ev("step", "好，项目仓库是空的")
            yield Ev("step", "Turn cancelled")
            yield Ev("done", "", {"stop_reason": "cancel"})
            return
        yield Ev("step", "这是按你要求复述的结论摘要。")
        yield Ev("done", "这是按你要求复述的结论摘要。", {"stop_reason": "end_turn"})


class FakeRegistry:
    def __init__(self, a): self.a = a
    def get(self, hitl=False, qca_model=None): return self.a


from tests._repo_helper import bind_project_git


def _mk(adapter):
    root = tempfile.mkdtemp(prefix="operra-tc-")
    store = FsStore(root)
    svc = TaskService(store)
    psvc = ProjectService(store)
    p = psvc.create_project("ws", "P", "g")
    bind_project_git(store, p.id)
    t = svc.create_task("ws", "调研 Claude Tag", project_id=p.id)
    svc.submit(t.id)
    disp = Dispatcher(svc, registry=FakeRegistry(adapter),
                      config_service=ConfigService(ConfigStore(":memory:"), None),
                      sleep=lambda _: None)
    return store, svc, t, disp


class TestTurnCancelled(unittest.TestCase):
    def test_platform_cancel_retries_not_lands_review_with_turn_cancelled(self):
        a = CancelAdapter()
        store, svc, t, disp = _mk(a)
        disp.run_task(t.id)
        svc.revise(t.id, "再发一次结论，我看看")
        final = disp.run_task(t.id)
        self.assertEqual(final, TaskStatus.REVIEW.value)
        acts = [e.payload.get("text", "") for e in store.get_events(t.id) if e.type == EventType.ACTIVITY]
        self.assertFalse(any(x.strip().lower() == "turn cancelled" for x in acts))
        self.assertTrue(any("重试" in x for x in acts), "cancel 应触发弹性重试的人话提示")
        self.assertIn("复述的结论", acts[-1])

    def test_resume_goal_includes_repo_hint(self):
        a = CancelAdapter()
        store, svc, t, disp = _mk(a)
        disp.run_task(t.id)
        svc.revise(t.id, "再发一次结论，我看看")
        disp.run_task(t.id)
        self.assertIn("/workspace/repo", a.last_goal)
        self.assertIn("再发一次结论", a.last_goal)
        self.assertIn("勿重头调研", a.last_goal)

    def test_cancel_exhausted_retries_fails_human_reason(self):
        """平台 cancel 连番 → 弹性重试耗尽后进 FAILED，人话原因可追加指令续跑。"""
        class AlwaysCancel:
            def __init__(self):
                self.n = 0
            def start_run(self, spec):
                self.n += 1
                return "sess_1"
            def resume_run(self, sid, spec):
                return sid
            def stream_events(self, run_id):
                yield Ev("status", "running")
                yield Ev("step", "Turn cancelled")
                yield Ev("done", "", {"stop_reason": "cancel"})

        a = AlwaysCancel()
        store, svc, t, disp = _mk(a)
        disp.max_attempts = 2   # 快测：1 次失败 + 1 次重试后放弃
        disp.sleep = lambda _: None
        final = disp.run_task(t.id)
        self.assertEqual(final, TaskStatus.FAILED.value)
        reason = next(e.payload.get("reason", "") for e in reversed(store.get_events(t.id))
                      if e.type == EventType.FAILED)
        self.assertIn("意外中断", reason)
        acts = [e.payload.get("text", "") for e in store.get_events(t.id) if e.type == EventType.ACTIVITY]
        self.assertFalse(any(x.strip().lower() == "turn cancelled" for x in acts))

    def test_partial_content_before_cancel_preserved_on_retry(self):
        """cancel 前有实质 step → 重试后仍可达 REVIEW（真机：先说了几句再 cancel）。"""
        class PartialThenCancel(CancelAdapter):
            def stream_events(self, run_id):
                self.streams += 1
                yield Ev("status", "running")
                if self.streams == 2:
                    yield Ev("step", "好，我先看了仓库里的报告")
                    yield Ev("step", "Turn cancelled")
                    yield Ev("done", "", {"stop_reason": "cancel"})
                    return
                yield Ev("step", "这是按你要求复述的结论摘要。")
                yield Ev("done", "这是按你要求复述的结论摘要。", {"stop_reason": "end_turn"})

        a = PartialThenCancel()
        store, svc, t, disp = _mk(a)
        disp.run_task(t.id)
        svc.revise(t.id, "再发一次结论")
        final = disp.run_task(t.id)
        self.assertEqual(final, TaskStatus.REVIEW.value)
        acts = [e.payload.get("text", "") for e in store.get_events(t.id) if e.type == EventType.ACTIVITY]
        self.assertTrue(any("看了仓库" in x for x in acts))
        self.assertTrue(any("复述的结论" in x for x in acts))


if __name__ == "__main__":
    unittest.main()
