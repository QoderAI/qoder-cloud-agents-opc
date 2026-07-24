"""Oopz 项目资源工具：连接器(MCP)与技能（ADR-129）。"""
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.api.server import build_app
from tests._repo_helper import create_project_via_api


class TestOopzCreateTaskModel(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="operra-oopz-model-")
        self.c = TestClient(build_app(":memory:", workspace_root=self.root))
        self.reg = self.c.app.state.oopz_registry
        create_project_via_api(self.c, "儿童健康饮食指导助手", "指导")
        self.proj = "儿童健康饮食指导助手"

    @patch("app.engine.qca_provision.pick_task_model", return_value="lite")
    def test_create_task_accepts_qca_model(self, _pick):
        import os
        os.environ["QODER_PAT"] = "pt-test-oopz-model"
        r = self.reg["create_task"]["fn"]({
            "project": self.proj,
            "goal": "优化 HTML 页面交互",
            "qca_model": "lite",
        })
        self.assertEqual(r.get("qca_model"), "lite")
        self.assertIn("id", r)
        t = self.c.get(f"/api/tasks/{r['id']}").json()
        self.assertEqual(t["qca_model"], "lite")

    def test_list_qca_models_in_registry(self):
        self.assertIn("list_qca_models", self.reg)


class TestOopzResourceTools(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="operra-oopz-res-")
        self.c = TestClient(build_app(":memory:", workspace_root=self.root))
        self.reg = self.c.app.state.oopz_registry
        self.pid = create_project_via_api(self.c, "AI 产品调研", "调研")["id"]
        self.proj = "AI 产品调研"

    def test_registry_has_resource_tools(self):
        for name in ("list_project_resources", "add_connector", "remove_connector",
                     "add_skill", "remove_skill", "get_capabilities", "get_product_knowledge"):
            self.assertIn(name, self.reg)
        self.assertNotIn("learning_auto_save", self.reg["set_config"]["schema"]["properties"])

    def test_get_capabilities_reports_current_boundaries(self):
        snap = self.reg["get_capabilities"]["fn"]({})
        self.assertTrue(snap["authoritative"])
        self.assertIn("artifact_apply", snap["boundaries"])
        self.assertEqual(snap["engines"]["supported_task_runtimes"], ["cloud_qca"])

    def test_product_knowledge_tool_reads_complete_oopz_source(self):
        knowledge = self.reg["get_product_knowledge"]["fn"]({})
        self.assertEqual(knowledge["source"], "docs/09-how-operra-works.md")
        self.assertIn("Operra 产品知识库（Oopz）", knowledge["content"])
        self.assertIn("Oopz、Task 与 QCA", knowledge["content"])
        self.assertIn("项目是独立仓库", knowledge["content"])

    def test_add_and_list_connector(self):
        r = self.reg["add_connector"]["fn"]({
            "project": self.proj,
            "name": "coingecko",
            "url": "https://mcp.api.coingecko.com/mcp",
        })
        self.assertTrue(r.get("ok"))
        self.assertEqual(r["connector"]["name"], "coingecko")
        listed = self.reg["list_project_resources"]["fn"]({"project": self.proj, "kind": "connectors"})
        self.assertEqual(len(listed["connectors"]), 1)
        self.assertEqual(listed["connectors"][0]["payload"]["url"],
                         "https://mcp.api.coingecko.com/mcp")

    def test_add_connector_with_auth_masks_in_list(self):
        self.reg["add_connector"]["fn"]({
            "project": self.proj, "name": "ctx7", "url": "https://mcp.example/mcp",
            "authorization": "Bearer secret-token",
        })
        listed = self.reg["list_project_resources"]["fn"]({"project": self.proj})
        c = listed["connectors"][0]
        self.assertTrue(c["has_auth"])
        self.assertEqual(c["payload"]["headers"]["Authorization"], "••••••")

    def test_add_connector_upsert_keeps_auth_when_omitted(self):
        self.reg["add_connector"]["fn"]({
            "project": self.proj, "name": "api", "url": "https://old/mcp",
            "authorization": "Bearer keep-me",
        })
        self.reg["add_connector"]["fn"]({
            "project": self.proj, "name": "api", "url": "https://new/mcp",
        })
        listed = self.reg["list_project_resources"]["fn"]({"project": self.proj})
        c = listed["connectors"][0]
        self.assertEqual(c["payload"]["url"], "https://new/mcp")
        self.assertTrue(c["has_auth"])

    def test_remove_connector(self):
        self.reg["add_connector"]["fn"]({
            "project": self.proj, "name": "x", "url": "https://x/mcp",
        })
        r = self.reg["remove_connector"]["fn"]({"project": self.proj, "name": "x"})
        self.assertTrue(r.get("ok"))
        listed = self.reg["list_project_resources"]["fn"]({"project": self.proj, "kind": "connectors"})
        self.assertEqual(listed["connectors"], [])

    def test_add_skill_inline(self):
        r = self.reg["add_skill"]["fn"]({
            "project": self.proj,
            "name": "周报",
            "instructions": "按模板汇总本周进展",
        })
        self.assertTrue(r.get("ok"))
        listed = self.reg["list_project_resources"]["fn"]({"project": self.proj, "kind": "skills"})
        self.assertEqual(len(listed["skills"]), 1)
        self.assertEqual(listed["skills"][0]["name"], "周报")
        self.assertEqual(listed["skills"][0]["payload"]["instructions"], "按模板汇总本周进展")

    def test_unknown_project_errors(self):
        r = self.reg["add_connector"]["fn"]({
            "project": "不存在", "name": "x", "url": "https://x/mcp",
        })
        self.assertIn("error", r)


if __name__ == "__main__":
    unittest.main()
