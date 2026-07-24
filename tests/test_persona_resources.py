"""人格注入（#1）+ 资源管理（#2）测试。"""
import unittest

from app.store.event_store import EventStore
from app.store.resource_store import ResourceStore
from app.services.task_service import TaskService
from app.dispatch.dispatcher import Dispatcher
from app.domain.resource import ResourceType
from app.operator.persona import DEFAULT_PERSONA
from tests.test_dispatcher import Ev, FakeRegistry


class RecordingAdapter:
    """记录 start_run 收到的 RunSpec，验证人格/env 注入。"""
    def __init__(self):
        self.spec = None
        self.calls = 0

    def start_run(self, spec):
        self.spec = spec
        self.calls += 1
        return "run1"

    def stream_events(self, run_id):
        yield Ev("done", "ok")


class TestPersonaInjection(unittest.TestCase):
    def test_default_persona_injected_into_runspec(self):
        store = EventStore(":memory:")
        svc = TaskService(store)
        adapter = RecordingAdapter()
        disp = Dispatcher(svc, registry=FakeRegistry(adapter), sleep=lambda _: None)
        t = svc.create_task("ws", "把访谈整理成报告周五前")
        svc.submit(t.id)
        disp.run_task(t.id)
        self.assertEqual(adapter.spec.instructions, DEFAULT_PERSONA)
        self.assertIn("Oopz", adapter.spec.instructions)        # 默认助手身份（ADR-018）
        self.assertIn("运营搭档", adapter.spec.instructions)    # 定位（不再用「一号管理员」）

    def test_custom_persona(self):
        store = EventStore(":memory:")
        svc = TaskService(store)
        adapter = RecordingAdapter()
        disp = Dispatcher(svc, registry=FakeRegistry(adapter), persona="你是一只猫。", sleep=lambda _: None)
        t = svc.create_task("ws", "x 任务足够具体的描述")
        svc.submit(t.id)
        disp.run_task(t.id)
        self.assertEqual(adapter.spec.instructions, "你是一只猫。")


class TestResourceInjection(unittest.TestCase):
    def test_env_vars_injected(self):
        store = EventStore(":memory:")
        svc = TaskService(store)
        res = ResourceStore(":memory:")
        res.add("ws", ResourceType.ENV_VAR, "STRIPE_KEY", {"value": "sk_test_123"})
        adapter = RecordingAdapter()
        disp = Dispatcher(svc, registry=FakeRegistry(adapter), resources=res, sleep=lambda _: None)
        t = svc.create_task("ws", "需要用到 STRIPE_KEY 的足够具体任务")
        svc.submit(t.id)
        disp.run_task(t.id)
        self.assertEqual(adapter.spec.env.get("STRIPE_KEY"), "sk_test_123")


class TestResourceStore(unittest.TestCase):
    def setUp(self):
        self.res = ResourceStore(":memory:")

    def test_crud_and_env_for(self):
        a = self.res.add("ws", ResourceType.ENV_VAR, "API_KEY", {"value": "v1"})
        self.res.add("ws", ResourceType.SKILL, "周报流程", {"prompt": "每周一汇总…"})
        self.assertEqual(len(self.res.list("ws")), 2)
        self.assertEqual(len(self.res.list("ws", ResourceType.ENV_VAR)), 1)
        self.assertEqual(self.res.env_for("ws"), {"API_KEY": "v1"})
        self.assertTrue(self.res.delete(a.id))
        self.assertEqual(self.res.env_for("ws"), {})

    def test_env_var_secret_by_default_and_masked(self):
        a = self.res.add("ws", ResourceType.ENV_VAR, "TOKEN", {"value": "secret"})
        self.assertTrue(a.secret)
        self.assertEqual(a.masked().payload["value"], "••••••")

    def test_skill_not_secret(self):
        s = self.res.add("ws", ResourceType.SKILL, "x", {"prompt": "p"})
        self.assertFalse(s.secret)
        self.assertEqual(s.masked().payload["prompt"], "p")   # 非密不脱敏


if __name__ == "__main__":
    unittest.main()
