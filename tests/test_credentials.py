"""凭据解析单一入口（ConfigService effective/persisted/connected）——防 UI/API 口径分裂。"""
import os
import tempfile
import unittest

from app.config.service import ConfigService
from app.config.store import ConfigStore
from fastapi.testclient import TestClient

from app.api.server import build_app


class TestConfigCredentials(unittest.TestCase):
    def setUp(self):
        self.c = ConfigService(ConfigStore(":memory:"), None)

    def test_github_effective_db_over_env(self):
        import os as _os
        old = _os.environ.get("GITHUB_PAT")
        _os.environ["GITHUB_PAT"] = "github_pat_ENVONLY"
        try:
            self.c.set_github_pat("ws", "github_pat_DBTOKEN1234567890")
            self.assertEqual(self.c.get_effective_github_token("ws"), "github_pat_DBTOKEN1234567890")
            self.assertTrue(self.c.github_pat_persisted("ws"))
            self.assertFalse(self.c.github_via_env("ws"))
        finally:
            if old:
                _os.environ["GITHUB_PAT"] = old
            else:
                _os.environ.pop("GITHUB_PAT", None)

    def test_github_env_fallback_when_db_empty(self):
        import os as _os
        old = _os.environ.get("GITHUB_PAT")
        _os.environ["GITHUB_PAT"] = "github_pat_ENVFALLBACK999"
        try:
            self.assertEqual(self.c.get_effective_github_token("ws"), "github_pat_ENVFALLBACK999")
            self.assertTrue(self.c.github_connected("ws"))
            self.assertFalse(self.c.github_pat_persisted("ws"))
            self.assertTrue(self.c.github_via_env("ws"))
        finally:
            if old:
                _os.environ["GITHUB_PAT"] = old
            else:
                _os.environ.pop("GITHUB_PAT", None)

    def test_github_placeholder_never_effective(self):
        import os as _os
        old = _os.environ.pop("GITHUB_PAT", None)
        try:
            self.c.set_github_pat("ws", "github_pat_E2E1234567890")
            self.assertEqual(self.c.get_github_pat("ws"), "")
            self.assertEqual(self.c.get_effective_github_token("ws"), "")
        finally:
            if old:
                _os.environ["GITHUB_PAT"] = old

    def test_qca_effective_db_over_env(self):
        import os as _os
        old = _os.environ.get("QODER_PAT")
        _os.environ["QODER_PAT"] = "pt-env-only"
        try:
            self.c.set_qca_pat("ws", "pt-db-token")
            self.assertEqual(self.c.get_effective_qca_pat("ws"), "pt-db-token")
            self.assertTrue(self.c.qca_pat_persisted("ws"))
            self.assertFalse(self.c.qca_via_env("ws"))
        finally:
            if old:
                _os.environ["QODER_PAT"] = old
            else:
                _os.environ.pop("QODER_PAT", None)

    def test_resolve_github_token_project_override(self):
        self.c.set_github_pat("ws", "github_pat_WORKSPACE123456789")
        tok = self.c.resolve_github_token("ws", "github_pat_PROJECT1234567890")
        self.assertEqual(tok, "github_pat_PROJECT1234567890")


class TestApiInfoCredentials(unittest.TestCase):
    def test_info_github_and_qca_fields_aligned(self):
        root = tempfile.mkdtemp(prefix="operra-cred-")
        import os as _os
        gh_old = _os.environ.get("GITHUB_PAT")
        qca_old = _os.environ.get("QODER_PAT")
        _os.environ["GITHUB_PAT"] = "github_pat_ENVINFO999"
        _os.environ["QODER_PAT"] = "pt-env-info"
        try:
            c = TestClient(build_app(":memory:", workspace_root=root))
            info = c.get("/api/info").json()
            self.assertTrue(info["github_connected"])
            self.assertFalse(info["github_pat_set"])
            self.assertTrue(info["github_via_env"])
            self.assertTrue(info["qca_connected"])
            self.assertFalse(info["qca_pat_set"])
            self.assertTrue(info["qca_via_env"])
            gh = c.get("/api/settings/github").json()
            self.assertTrue(gh["connected"])
            self.assertTrue(gh["via_env"])
            q = c.get("/api/settings/qca").json()
            self.assertTrue(q["connected"])
            self.assertTrue(q["via_env"])
        finally:
            if gh_old:
                _os.environ["GITHUB_PAT"] = gh_old
            else:
                _os.environ.pop("GITHUB_PAT", None)
            if qca_old:
                _os.environ["QODER_PAT"] = qca_old
            else:
                _os.environ.pop("QODER_PAT", None)


if __name__ == "__main__":
    unittest.main()
