"""GitHub 一键连接（OAuth 设备流，ADR-025 体验升级）：流程逻辑 + 端点（全 mock，不打网络）。"""
import json
import os
import tempfile
import unittest
import zlib
from pathlib import Path

from fastapi.testclient import TestClient

from app.api.server import build_app
from app.config.service import ConfigService
from app.config.store import ConfigStore
from app.services.github_oauth_monitor import GitHubOAuthMonitor
import app.git.github_oauth as oauth


class _Resp:
    def __init__(self, d): self._d = json.dumps(d).encode()
    def read(self): return self._d
    def __enter__(self): return self
    def __exit__(self, *a): return False


class TestDeviceFlowLib(unittest.TestCase):
    def test_start_and_poll(self):
        start = {"device_code": "dc", "user_code": "ABCD-1234",
                 "verification_uri": "https://github.com/login/device", "interval": 5, "expires_in": 900}
        r = oauth.start_device_flow("cid", opener=lambda req: _Resp(start))
        self.assertEqual(r["user_code"], "ABCD-1234")
        pend = oauth.poll_token("cid", "dc", opener=lambda req: _Resp({"error": "authorization_pending"}))
        self.assertEqual(pend["error"], "authorization_pending")
        done = oauth.poll_token("cid", "dc", opener=lambda req: _Resp({"access_token": "gho_TOKEN123"}))
        self.assertEqual(done["access_token"], "gho_TOKEN123")

    def test_requests_disable_content_encoding(self):
        seen = []

        def opener(req):
            seen.append(req)
            return _Resp({"device_code": "dc"})

        oauth.start_device_flow("cid", opener=opener)
        self.assertEqual(seen[0].get_header("Accept-encoding"), "identity")

    def test_pending_device_code_uses_vault_when_available(self):
        class _Vault:
            enabled = True
            values = {}
            workspace_account = staticmethod(lambda kind, ws: f"{ws}:{kind}")
            def set(self, account, value): self.values[account] = value
            def get(self, account): return self.values.get(account, "")
            def delete(self, account): self.values.pop(account, None)

        cfg = ConfigStore(":memory:")
        service = ConfigService(cfg, None, credential_vault=_Vault())
        service.set_github_oauth_pending("ws", {
            "device_code": "short-lived-secret", "user_code": "ABCD-1234",
            "verification_uri": "https://github.com/login/device", "interval": 5, "expires_in": 900})
        self.assertNotIn("device_code", cfg.get_git("ws")["oauth_pending"])
        self.assertEqual(service.get_github_oauth_pending("ws")["device_code"], "short-lived-secret")
        service.clear_github_oauth_pending("ws")
        self.assertEqual(service.get_github_oauth_pending("ws"), {})


class TestConnectEndpoints(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="operra-oauth-")

    def test_no_client_id(self):
        os.environ.pop("OPERRA_GITHUB_CLIENT_ID", None)
        c = TestClient(build_app(":memory:", workspace_root=self.root))
        self.assertFalse(c.get("/api/settings/github/oauth_status").json()["client_id_set"])
        self.assertEqual(c.post("/api/settings/github/connect/start").status_code, 400)

    def test_decompression_failure_explains_reinstall(self):
        os.environ["OPERRA_GITHUB_CLIENT_ID"] = "cid_test"
        original = oauth.start_device_flow
        try:
            oauth.start_device_flow = lambda *args, **kwargs: (_ for _ in ()).throw(
                zlib.error("Error -3 while decompressing data: incorrect header check"))
            c = TestClient(build_app(":memory:", workspace_root=self.root))
            response = c.post("/api/settings/github/connect/start")
            self.assertEqual(response.status_code, 502)
            self.assertEqual(response.json()["error"], "package_integrity")
            self.assertIn("安装脚本", response.json()["message"])
            self.assertIn("SHA-256", response.json()["message"])
            self.assertNotIn("incorrect header", response.json()["message"])
        finally:
            os.environ.pop("OPERRA_GITHUB_CLIENT_ID", None)
            oauth.start_device_flow = original

    def test_full_connect_stores_token(self):
        os.environ["OPERRA_GITHUB_CLIENT_ID"] = "cid_test"
        _orig_start, _orig_poll = oauth.start_device_flow, oauth.poll_token
        import app.git.github as gh
        _orig_whoami = gh.whoami
        try:
            c = TestClient(build_app(":memory:", workspace_root=self.root))
            self.assertTrue(c.get("/api/settings/github/oauth_status").json()["client_id_set"])
            oauth.start_device_flow = lambda cid, scope="repo", opener=None: {
                "device_code": "dc", "user_code": "WXYZ-9999",
                "verification_uri": "https://github.com/login/device", "interval": 1, "expires_in": 900}
            start = c.post("/api/settings/github/connect/start").json()
            self.assertEqual(start["user_code"], "WXYZ-9999")
            self.assertNotIn("device_code", start)
            self.assertEqual(c.get("/api/settings/github/oauth_status").json()["pending"]["user_code"],
                             "WXYZ-9999")
            calls = {"n": 0}
            def fake_poll(cid, dc, opener=None):
                calls["n"] += 1
                return {"error": "authorization_pending"} if calls["n"] < 2 else {"access_token": "gho_REAL"}
            oauth.poll_token = fake_poll
            gh.whoami = lambda pat, opener=None: {"login": "testuser"}
            self.assertEqual(c.post("/api/settings/github/connect/poll", json={}).json()["status"], "pending")
            r = c.post("/api/settings/github/connect/poll", json={}).json()
            self.assertEqual(r["status"], "connected")
            self.assertEqual(r.get("login"), "testuser")
            # token 已落 workspace 配置
            self.assertTrue(c.get("/api/settings/github").json()["pat_set"])
            self.assertIsNone(c.get("/api/settings/github/oauth_status").json()["pending"])
        finally:
            os.environ.pop("OPERRA_GITHUB_CLIENT_ID", None)
            oauth.start_device_flow, oauth.poll_token = _orig_start, _orig_poll
            gh.whoami = _orig_whoami

    def test_pending_flow_survives_server_restart(self):
        os.environ["OPERRA_GITHUB_CLIENT_ID"] = "cid_test"
        os.environ["OPERRA_DISABLE_KEYCHAIN"] = "1"
        _orig_start, _orig_poll = oauth.start_device_flow, oauth.poll_token
        import app.git.github as gh
        _orig_whoami = gh.whoami
        try:
            db = os.path.join(self.root, "operra.db")
            oauth.start_device_flow = lambda cid, scope="repo", opener=None: {
                "device_code": "dc-restart", "user_code": "KEEP-1234",
                "verification_uri": "https://github.com/login/device", "interval": 1, "expires_in": 900}
            first = TestClient(build_app(db, workspace_root=self.root))
            started = first.post("/api/settings/github/connect/start", json={}).json()
            self.assertEqual(started["user_code"], "KEEP-1234")
            first.close()

            seen = []
            oauth.poll_token = lambda cid, dc, opener=None: (seen.append(dc) or {"access_token": "gho_AFTER_RESTART"})
            gh.whoami = lambda pat, opener=None: {"login": "restart-user"}
            second = TestClient(build_app(db, workspace_root=self.root))
            restored = second.get("/api/settings/github/oauth_status").json()["pending"]
            self.assertEqual(restored["user_code"], "KEEP-1234")
            self.assertNotIn("device_code", restored)
            done = second.post("/api/settings/github/connect/poll", json={}).json()
            self.assertEqual(done, {"status": "connected", "login": "restart-user"})
            self.assertEqual(seen, ["dc-restart"])
            self.assertIsNone(second.get("/api/settings/github/oauth_status").json()["pending"])
            second.close()
        finally:
            os.environ.pop("OPERRA_GITHUB_CLIENT_ID", None)
            os.environ.pop("OPERRA_DISABLE_KEYCHAIN", None)
            oauth.start_device_flow, oauth.poll_token = _orig_start, _orig_poll
            gh.whoami = _orig_whoami

    def test_frontend_recovers_from_server_not_session_storage(self):
        source = (Path(__file__).parents[1] / "app/api/static/app.js").read_text()
        self.assertIn("oauth_status?workspace_id=", source)
        self.assertIn("Operra 重启后会继续等待", source)
        self.assertNotIn("operra_gh_oauth_pending", source)
        self.assertNotIn("postJSON('/api/settings/github/connect/poll'", source)

    def test_server_monitor_completes_without_browser_poll(self):
        cfg = ConfigStore(":memory:")
        service = ConfigService(cfg, None)
        service.set_github_oauth_pending("ws", {
            "device_code": "dc-server", "user_code": "CODE-1234",
            "verification_uri": "https://github.com/login/device", "interval": 5,
            "expires_in": 900})
        connected = []
        monitor = GitHubOAuthMonitor(service, "cid", enabled=True,
                                     on_connected=lambda: connected.append("feedback-flush"))
        import app.git.github as gh
        original_poll, original_whoami = oauth.poll_token, gh.whoami
        try:
            oauth.poll_token = lambda cid, dc, opener=None: {"access_token": "gho_SERVER"}
            gh.whoami = lambda token, opener=None: {"login": "server-user"}
            assert monitor.poll_once("ws") == {"status": "connected", "login": "server-user"}
            assert monitor.public_status("ws")["status"] == "connected"
            assert service.get_github_oauth_pending("ws") == {}
            assert connected == ["feedback-flush"]
        finally:
            oauth.poll_token, gh.whoami = original_poll, original_whoami


if __name__ == "__main__":
    unittest.main()
