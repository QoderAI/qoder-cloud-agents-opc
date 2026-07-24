"""凭证保存前真验：无效值不覆盖旧配置，状态明确区分 verified/invalid/unchecked。"""
from __future__ import annotations

import os
import tempfile
import unittest

from fastapi.testclient import TestClient

from app.api.server import build_app


class TestCredentialVerification(unittest.TestCase):
    def setUp(self):
        self.old = os.environ.pop("OPERRA_CREDENTIAL_VERIFY", None)
        self.client = TestClient(build_app(":memory:", workspace_root=tempfile.mkdtemp()))

    def tearDown(self):
        if self.old is None:
            os.environ["OPERRA_CREDENTIAL_VERIFY"] = "0"
        else:
            os.environ["OPERRA_CREDENTIAL_VERIFY"] = self.old
        os.environ.pop("QODER_PAT", None)

    def test_github_verified_identity_and_invalid_does_not_overwrite(self):
        import app.git.github as gh

        original = gh.whoami
        try:
            gh.whoami = lambda pat: {"login": "octocat"}
            saved = self.client.post("/api/settings/github", json={"pat": "github_pat_good"})
            self.assertEqual(saved.status_code, 200)
            self.assertEqual(saved.json()["verification"]["status"], "verified")
            self.assertEqual(saved.json()["verification"]["identity"], "octocat")

            def fail(_pat):
                raise gh.GithubError("GitHub API 401: Bad credentials")

            gh.whoami = fail
            rejected = self.client.post("/api/settings/github", json={"pat": "github_pat_bad"})
            self.assertEqual(rejected.status_code, 400)
            self.assertEqual(rejected.json()["verification"]["status"], "invalid")
            current = self.client.get("/api/settings/github").json()
            self.assertEqual(current["verification"]["identity"], "octocat")
            self.assertTrue(current["pat_masked"].endswith("good"))
        finally:
            gh.whoami = original

    def test_qca_detects_region_and_invalid_does_not_overwrite(self):
        from app.engine import qca_provision as qp
        from app.engine.qca_endpoint import CN_BASE, GLOBAL_BASE

        original = qp._req
        try:
            def cn_only(method, path, pat, *, base=None):
                if base == GLOBAL_BASE:
                    raise RuntimeError("401")
                if path.startswith("/agents"):
                    return {"data": []}
                raise RuntimeError("CN model discovery unavailable")
            qp._req = cn_only
            saved = self.client.post("/api/settings/qca", json={"pat": "pt-good-123456"})
            self.assertEqual(saved.status_code, 200)
            self.assertEqual(saved.json()["verification"]["models"], ["ultimate"])
            self.assertEqual(saved.json()["region"], "cn")
            self.assertEqual(self.client.get("/api/qca/models").json()["models"],
                             [{"id": "ultimate", "display_name": "ultimate"}])

            qp._req = lambda method, path, pat, **kwargs: (_ for _ in ()).throw(RuntimeError("401"))
            rejected = self.client.post("/api/settings/qca", json={"pat": "pt-bad-123456"})
            self.assertEqual(rejected.status_code, 400)
            current = self.client.get("/api/settings/qca").json()
            self.assertEqual(current["verification"]["models"], ["ultimate"])
            self.assertEqual(current["region"], "cn")
            self.assertTrue(current["pat_masked"].endswith("3456"))
        finally:
            qp._req = original


if __name__ == "__main__":
    unittest.main()
