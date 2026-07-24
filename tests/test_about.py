"""产品文档双层：前端用户指南 + Oopz 完整知识库。"""
import tempfile
import unittest

from fastapi.testclient import TestClient

from app.api.server import build_app


class TestAboutOperra(unittest.TestCase):
    def test_about_api_serves_plain_user_guide(self):
        app = build_app(":memory:", workspace_root=tempfile.mkdtemp(prefix="operra-about-"))
        r = TestClient(app).get("/api/about")

        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["source"], "docs/10-user-guide.md")
        self.assertIn("## 目录", body["content"])
        self.assertIn("欢迎来到 Operra", body["content"])
        self.assertIn("File-System-Based", body["content"])
        self.assertIn("日常应该怎么用", body["content"])
        self.assertIn("你始终拥有控制权", body["content"])
        self.assertNotIn("AGENTS.md", body["content"])
        self.assertNotIn("QCA", body["content"])
        self.assertNotIn("Trace", body["content"])


if __name__ == "__main__":
    unittest.main()
