"""Oopz 身份 + QCA 配置应用器 + ConfigService + LUI（ADR-018）测试。"""
import tempfile
import unittest

from app.assistant import AssistantProfile, DEFAULT_NAME
from app.config.applier import QcaConfigApplier
from app.config.store import ConfigStore
from app.config.service import ConfigService
from app.store.resource_store import ResourceStore
from app.store.event_store import EventStore
from app.services.task_service import TaskService
from app.dispatch.dispatcher import Dispatcher
from app.operator.operator import Operator
from app.intent.parser import RuleBasedIntentParser, CONFIG_SET_ASSISTANT
from tests.test_dispatcher import FakeAdapter, FakeRegistry, Ev


class TestAssistant(unittest.TestCase):
    def test_default_is_oopz(self):
        p = AssistantProfile()
        self.assertEqual(p.name, "Oopz")
        sp = p.system_prompt()
        self.assertIn("Oopz", sp)
        self.assertIn("运营搭档", sp)          # 定位（用户嫌「一号管理员」死板，改运营搭档）
        self.assertNotIn("一号管理员", sp)     # 旧头衔已去掉
        self.assertNotIn("参谋长", sp)  # 用户明确不要

    def test_customizable(self):
        p = AssistantProfile(name="阿强", style="活泼俏皮")
        sp = p.system_prompt()
        self.assertIn("阿强", sp)
        self.assertIn("活泼俏皮", sp)


class FakeAgentApi:
    """模拟 QcaAdapter 的配置原语，记录调用。"""
    def __init__(self):
        self.agent = {"id": "a1", "version": 1, "system": "old", "tools": [], "mcp_servers": []}
        self.uploaded = []
        self.deleted = []

    def get_agent(self):
        return dict(self.agent)

    def update_agent(self, changes):
        self.agent.update(changes)
        self.agent["version"] += 1   # PUT+version 语义
        return dict(self.agent)

    def upload_file(self, name, content):
        self.uploaded.append((name, content)); return {"id": "f1"}

    def delete_file(self, name):
        self.deleted.append(name); return True


class TestQcaApplier(unittest.TestCase):
    def setUp(self):
        self.api = FakeAgentApi()
        self.a = QcaConfigApplier(self.api)

    def test_set_persona_puts_agent(self):
        self.a.set_persona("你是Oopz")
        self.assertEqual(self.api.agent["system"], "你是Oopz")
        self.assertEqual(self.api.agent["version"], 2)  # version 递增

    def test_tool_permission_on_agent(self):
        self.a.set_tool_permission("Write", "always_ask")
        cfgs = self.api.agent["tools"][0]["configs"]
        self.assertEqual(cfgs[0]["name"], "Write")
        self.assertEqual(cfgs[0]["permission_policy"]["type"], "always_ask")

    def test_mcp_and_files(self):
        self.a.set_mcp({"fs": {"command": "npx"}})
        self.assertEqual(self.api.agent["mcp_servers"][0]["name"], "fs")
        self.a.put_file("r.md", "x"); self.a.delete_file("r.md")
        self.assertEqual(self.api.uploaded, [("r.md", "x")])
        self.assertEqual(self.api.deleted, ["r.md"])


class TestConfigServiceAndLUI(unittest.TestCase):
    def setUp(self):
        self.cfg = ConfigStore(":memory:")
        self.res = ResourceStore(":memory:")
        self.svc = ConfigService(self.cfg, self.res)

    def test_set_assistant_persists(self):
        self.svc.set_assistant("ws", name="阿强", style="活泼")
        p = self.svc.get_assistant("ws")
        self.assertEqual(p.name, "阿强")
        self.assertEqual(p.style, "活泼")

    def test_apply_to_projects_everything(self):
        self.svc.set_assistant("ws", name="阿强")
        self.svc.set_tool_permission("ws", "Bash", "deny")
        self.svc.add_mcp("ws", "fs", {"command": "npx"})
        self.svc.add_env("ws", "K", "v")
        self.svc.add_file("ws", "notes/brief.md", "# 需求")
        api = FakeAgentApi()
        applier = QcaConfigApplier(api)
        snap = self.svc.apply_to("ws", applier)
        self.assertIn("阿强", snap["system"])
        self.assertEqual(snap["tools"][0]["configs"][0]["name"], "Bash")
        self.assertEqual(snap["mcp_servers"][0]["name"], "fs")
        self.assertEqual(api.agent["metadata"]["operra_env_keys"], ["K"])
        self.assertEqual(api.uploaded, [("notes/brief.md", "# 需求")])

    def test_lui_rename_via_operator(self):
        store = EventStore(":memory:"); tsvc = TaskService(store)
        disp = Dispatcher(tsvc, registry=FakeRegistry(FakeAdapter([[Ev("done", "ok")]])),
                          config_service=self.svc, sleep=lambda _: None)
        op = Operator(tsvc, disp, config_service=self.svc)
        r = op.handle("ws", "以后叫你 小强")
        self.assertEqual(r.action, CONFIG_SET_ASSISTANT)
        self.assertEqual(self.svc.get_assistant("ws").name, "小强")
        self.assertIn("小强", r.reply)

    def test_parser_detects_style(self):
        i = RuleBasedIntentParser().parse("以后说话风格活泼一点")
        self.assertEqual(i.action, CONFIG_SET_ASSISTANT)
        self.assertIn("style", i.slots)


class TestDispatcherUsesProfile(unittest.TestCase):
    def test_persona_from_profile(self):
        cfg = ConfigStore(":memory:"); res = ResourceStore(":memory:")
        svc = ConfigService(cfg, res)
        svc.set_assistant("ws", name="阿福")
        store = EventStore(":memory:"); tsvc = TaskService(store)
        from tests.test_persona_resources import RecordingAdapter
        adapter = RecordingAdapter()
        disp = Dispatcher(tsvc, registry=FakeRegistry(adapter), config_service=svc, sleep=lambda _: None)
        t = tsvc.create_task("ws", "把访谈整理成报告周五前")
        tsvc.submit(t.id); disp.run_task(t.id)
        self.assertIn("阿福", adapter.spec.instructions)   # 注入的是定制后的 Oopz


if __name__ == "__main__":
    unittest.main()
