"""资源引擎级注入测试（ADR-016 后续）：mcp 进 RunSpec、file 物化到工作目录。"""
import os
import unittest

from app.store.event_store import EventStore
from app.store.resource_store import ResourceStore
from app.services.task_service import TaskService
from app.dispatch.dispatcher import Dispatcher
from app.domain.resource import ResourceType
from tests.test_dispatcher import Ev, FakeRegistry
from tests.test_persona_resources import RecordingAdapter


class TestResourceInjection(unittest.TestCase):
    def setUp(self):
        self.store = EventStore(":memory:")
        self.svc = TaskService(self.store)
        self.res = ResourceStore(":memory:")

    def test_mcp_injected_into_runspec(self):
        self.res.add("ws", ResourceType.MCP, "filesystem",
                     {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem"]})
        adapter = RecordingAdapter()
        disp = Dispatcher(self.svc, registry=FakeRegistry(adapter), resources=self.res, sleep=lambda _: None)
        t = self.svc.create_task("ws", "需要文件系统 MCP 的足够具体任务")
        self.svc.submit(t.id)
        disp.run_task(t.id)
        self.assertEqual(len(adapter.spec.mcp), 1)
        self.assertEqual(adapter.spec.mcp[0]["name"], "filesystem")

    def test_helpers(self):
        self.res.add("ws", ResourceType.FILE, "brief.md", {"content": "# 需求\n做个落地页"})
        files = self.res.files_for("ws")
        self.assertEqual(files[0]["name"], "brief.md")
        self.assertIn("落地页", files[0]["content"])
        self.assertEqual(self.res.mcp_for("ws"), [])

    def test_inline_skill_rendered_into_persona(self):
        # 内联技能（playbook）→ 渲染进 QCA instructions
        self.res.add("ws", ResourceType.SKILL, "周报",
                     {"instructions": "按公司模板汇总本周进展与下周计划"})
        adapter = RecordingAdapter()
        disp = Dispatcher(self.svc, registry=FakeRegistry(adapter), resources=self.res, sleep=lambda _: None)
        t = self.svc.create_task("ws", "帮我生成这周的周报，内容要足够具体")
        self.svc.submit(t.id)
        disp.run_task(t.id)
        self.assertIn("可用技能", adapter.spec.instructions)
        self.assertIn("按公司模板汇总", adapter.spec.instructions)
        self.assertEqual(adapter.spec.skills, [])  # 内联技能不进 skill 引用

    def test_skill_reference_passed_via_runspec(self):
        # QCA 注册技能引用（带 skill_id）→ 进 RunSpec.skills，供注入 agent.skills
        self.res.add("ws", ResourceType.SKILL, "pdf-fill",
                     {"skill_id": "skill_abc123", "qca_type": "custom"})
        adapter = RecordingAdapter()
        disp = Dispatcher(self.svc, registry=FakeRegistry(adapter), resources=self.res, sleep=lambda _: None)
        t = self.svc.create_task("ws", "用 pdf-fill 技能填好这份足够具体的表单")
        self.svc.submit(t.id)
        disp.run_task(t.id)
        self.assertEqual(adapter.spec.skills, [{"type": "custom", "skill_id": "skill_abc123"}])

    def test_credential_injected_as_env(self):
        # 凭证 = 默认脱敏 env，进 RunSpec.env，QCA 经 session environment_variables 注入
        self.res.add("ws", ResourceType.ENV_VAR, "OPENAI_API_KEY", {"value": "sk-secret"})
        adapter = RecordingAdapter()
        disp = Dispatcher(self.svc, registry=FakeRegistry(adapter), resources=self.res, sleep=lambda _: None)
        t = self.svc.create_task("ws", "调用需要密钥的服务完成这个足够具体的任务")
        self.svc.submit(t.id)
        disp.run_task(t.id)
        self.assertEqual(adapter.spec.env.get("OPENAI_API_KEY"), "sk-secret")

    def test_skill_for_collector(self):
        self.res.add("ws", ResourceType.SKILL, "a", {"instructions": "x"})
        self.res.add("ws", ResourceType.SKILL, "b", {"skill_id": "s1"})
        got = {s["name"]: s for s in self.res.skill_for("ws")}
        self.assertEqual(got["a"]["instructions"], "x")
        self.assertEqual(got["b"]["skill_id"], "s1")

    def test_project_scope_merge_and_override(self):
        # 工作区级 + 项目级合并；同名时项目级覆盖
        self.res.add("ws", ResourceType.ENV_VAR, "REGION", {"value": "global"})       # 工作区级
        self.res.add("ws", ResourceType.ENV_VAR, "API_KEY", {"value": "ws-key"})      # 工作区级
        self.res.add("ws", ResourceType.ENV_VAR, "API_KEY", {"value": "proj-key"},
                     project_id="p1")                                                 # 项目级覆盖
        self.res.add("ws", ResourceType.ENV_VAR, "PROJ_ONLY", {"value": "x"}, project_id="p1")
        # 无 project_id：仅工作区级
        self.assertEqual(self.res.env_for("ws"),
                         {"REGION": "global", "API_KEY": "ws-key"})
        # 带 project_id：合并 + 覆盖
        self.assertEqual(self.res.env_for("ws", "p1"),
                         {"REGION": "global", "API_KEY": "proj-key", "PROJ_ONLY": "x"})
        # 另一项目看不到 p1 的项目级资源
        self.assertEqual(self.res.env_for("ws", "p2"),
                         {"REGION": "global", "API_KEY": "ws-key"})

    def test_project_scope_list_isolation(self):
        self.res.add("ws", ResourceType.MCP, "ws-mcp", {"url": "u"})
        self.res.add("ws", ResourceType.MCP, "p-mcp", {"url": "u"}, project_id="p1")
        self.assertEqual([r.name for r in self.res.list("ws", ResourceType.MCP)], ["ws-mcp"])
        self.assertEqual([r.name for r in self.res.list("ws", ResourceType.MCP, "p1")], ["p-mcp"])

    def test_find_and_update(self):
        self.res.add("ws", ResourceType.SKILL, "周报", {"instructions": "v1"}, project_id="p1")
        found = self.res.find("ws", ResourceType.SKILL, "周报", "p1")
        self.assertIsNotNone(found)
        self.assertEqual(found.payload["instructions"], "v1")
        # 跨 scope 找不到
        self.assertIsNone(self.res.find("ws", ResourceType.SKILL, "周报", None))
        self.assertIsNone(self.res.find("ws", ResourceType.SKILL, "不存在", "p1"))
        # 更新 payload
        self.assertTrue(self.res.update(found.id, {"instructions": "v2", "skill_id": "s9"}))
        again = self.res.get(found.id)
        self.assertEqual(again.payload["instructions"], "v2")
        self.assertEqual(again.payload["skill_id"], "s9")


if __name__ == "__main__":
    unittest.main()
