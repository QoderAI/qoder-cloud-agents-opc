"""开源源码版更新提示 /api/update/check。"""
import tempfile
import unittest

from fastapi.testclient import TestClient

from app.api.server import build_app


class TestUpdateCheck(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="operra-upd-")
        self.c = TestClient(build_app(":memory:", workspace_root=self.root))

    def test_no_manifest(self):
        r = self.c.get("/api/update/check")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.json()["update_available"])
        self.assertEqual(r.json()["distribution"], "source")
        self.assertEqual(r.json()["source_url"], "https://github.com/QoderAI/oder-cloud-agents-opc")

    def test_install_is_disabled_for_source_distribution(self):
        response = self.c.post("/api/update/install")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "not_installable")
        self.assertIn("官方仓库", response.json()["message"])


if __name__ == "__main__":
    unittest.main()
