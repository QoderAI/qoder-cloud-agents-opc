"""Oopz 默认云端 QCA + 与任务运行时独立 provision（ADR-123）。"""
import unittest
from unittest.mock import patch

from app.config.store import ConfigStore
from app.config.service import ConfigService
from app.engine import qca_provision as prov


class TestOopzLuiConfig(unittest.TestCase):
    def setUp(self):
        self.cfg = ConfigService(ConfigStore(":memory:"), None)

    def test_default_lui_engine_is_cloud(self):
        self.assertEqual(self.cfg.get_lui_engine("ws"), "cloud")

    def test_set_pat_clears_oopz_env_cache(self):
        self.cfg.set_oopz_env_id("ws", "env_old")
        self.cfg.set_qca_pat("ws", "pat_new")
        self.assertEqual(self.cfg.get_oopz_env_id("ws"), "")

    def test_oopz_and_task_env_names_differ(self):
        self.assertNotEqual(prov.OOPZ_ENV_NAME, prov.TASK_ENV_NAME)

    @patch.object(prov, "_req")
    @patch.object(prov, "_find")
    def test_ensure_oopz_env_uses_dedicated_name(self, find, req):
        find.return_value = None
        req.return_value = {"id": "env_oopz"}
        eid = prov.ensure_oopz_env("pat")
        self.assertEqual(eid, "env_oopz")
        body = req.call_args[0][3]
        self.assertEqual(body["name"], prov.OOPZ_ENV_NAME)

    @patch.object(prov, "_req")
    @patch.object(prov, "_find")
    def test_ensure_task_env_uses_dedicated_name(self, find, req):
        find.return_value = None
        req.return_value = {"id": "env_task"}
        eid = prov.ensure_task_env("pat")
        self.assertEqual(eid, "env_task")
        body = req.call_args[0][3]
        self.assertEqual(body["name"], prov.TASK_ENV_NAME)

    def test_legacy_unknown_lui_mode_normalizes_to_cloud(self):
        qca = self.cfg.cfg.get_qca("ws_default")
        qca["lui_engine"] = "legacy"
        self.cfg.cfg.set_qca("ws_default", qca)
        self.assertEqual(self.cfg.get_lui_engine("ws_default"), "cloud")

    def test_lui_mode_rejects_unknown_value(self):
        with self.assertRaises(ValueError):
            self.cfg.set_lui_engine("ws_default", "legacy")


class TestResolveLuiMode(unittest.TestCase):
    def test_get_qca_settings_default_cloud(self):
        import tempfile
        from fastapi.testclient import TestClient
        from app.api.server import build_app
        root = tempfile.mkdtemp(prefix="operra-lui-")
        c = TestClient(build_app(":memory:", workspace_root=root))
        r = c.get("/api/settings/qca")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["lui_engine"], "cloud")
        self.assertEqual(r.json()["oopz_env"], "operra-oopz-env")
        self.assertEqual(r.json()["task_env"], "operra-rt-env")


if __name__ == "__main__":
    unittest.main()
