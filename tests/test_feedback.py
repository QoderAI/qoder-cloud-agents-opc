"""一键反馈端点（支柱②）：采集反馈 + 版本 + 日志（脱敏）本地落档；空文本拒绝；
版本端点；OPERRA_FEEDBACK_URL 未配时 forwarded=False。"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.api import server as srv
from app.api.server import build_app
from app.version import version


class TestFeedback(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="operra-fb-")
        self.fbdir = tempfile.mkdtemp(prefix="operra-fbdir-")
        os.environ["OPERRA_FEEDBACK_DIR"] = self.fbdir
        os.environ.pop("OPERRA_FEEDBACK_URL", None)
        self.app = build_app(":memory:", workspace_root=self.root)
        self.c = TestClient(self.app)

    def tearDown(self):
        os.environ.pop("OPERRA_FEEDBACK_DIR", None)

    def test_version_endpoints(self):
        self.assertEqual(self.c.get("/api/version").json()["version"], version())
        self.assertEqual(self.c.get("/api/info").json()["version"], version())

    def test_submit_writes_local_file(self):
        r = self.c.post("/api/feedback", json={"kind": "bug", "text": "点删除报错了", "include_logs": True})
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertFalse(body["forwarded"])           # 未配 URL → 不转发
        self.assertTrue(body["queued"])               # 无 GitHub 也由本机 outbox 接管
        self.assertFalse(body["delivery_ready"])
        f = Path(self.fbdir) / (body["id"] + ".json")
        self.assertTrue(f.exists())
        saved = json.loads(f.read_text(encoding="utf-8"))
        self.assertEqual(saved["kind"], "bug")
        self.assertEqual(saved["version"], version())
        self.assertIn("logs", saved)                  # 带了日志
        self.assertEqual(saved["_delivery"]["status"], "pending")

    def test_empty_text_rejected(self):
        r = self.c.post("/api/feedback", json={"kind": "idea", "text": "   "})
        self.assertEqual(r.status_code, 400)
        self.assertFalse(r.json()["ok"])

    def test_logs_are_scrubbed(self):
        leaked = "token=github_pat_ABC123DEF456 and Bearer sk-supersecretvalue"
        self.assertNotIn("github_pat_ABC123DEF456", srv._scrub_secrets(leaked))
        self.assertNotIn("sk-supersecretvalue", srv._scrub_secrets(leaked))
        self.assertIn("«redacted»", srv._scrub_secrets(leaked))

    def test_kind_normalized(self):
        r = self.c.post("/api/feedback", json={"kind": "garbage", "text": "x", "include_logs": False})
        fid = r.json()["id"]
        saved = json.loads((Path(self.fbdir) / (fid + ".json")).read_text(encoding="utf-8"))
        self.assertEqual(saved["kind"], "bug")        # 非法 kind 归一成 bug
        self.assertNotIn("logs", saved)               # include_logs=False → 不带日志

    def test_configured_cloud_delivery_is_queued_without_blocking_local_ack(self):
        with patch.dict(os.environ, {"OPERRA_FEEDBACK_REPO": "example/feedback"}):
            self.c.post("/api/settings/github", json={"pat": "github_pat_TEST1234567890"})
            with patch.object(srv.threading, "Thread") as thread:
                r = self.c.post("/api/feedback", json={"kind": "idea", "text": "更快一点"})
        self.assertTrue(r.json()["ok"])
        self.assertTrue(r.json()["queued"])
        self.assertTrue(r.json()["delivery_ready"])
        thread.assert_called_once()
        self.assertTrue(thread.call_args.kwargs["daemon"])
        thread.return_value.start.assert_called_once()

    def test_issue_body_has_meta_and_logs(self):
        body = srv._feedback_issue_body({"text": "崩了", "kind": "bug", "version": "9.9.9",
                                         "platform": "macOS", "context": "#/t/x", "id": "fb_1", "ts": 1,
                                         "logs": "some log line"})
        self.assertIn("崩了", body)
        self.assertIn("9.9.9", body)
        self.assertIn("some log line", body)
        self.assertIn("<details>", body)              # 日志折叠进 details


class TestGithubIssueRelay(unittest.TestCase):
    """中转仓建 issue：用用户 PAT POST /repos/{repo}/issues（mock opener，不打真网络）。"""
    def test_create_issue_posts_correctly(self):
        from app.git import github
        seen = {}

        class _Resp:
            def read(self): return json.dumps({"html_url": "u", "number": 7}).encode()
            def __enter__(self): return self
            def __exit__(self, *a): return False

        def opener(req):
            seen["url"] = req.full_url
            seen["method"] = req.method
            seen["auth"] = req.get_header("Authorization")
            seen["body"] = json.loads(req.data.decode())
            return _Resp()

        out = github.create_issue("PAT123", "owner/relay", "标题", "正文", labels=["fb:bug"], opener=opener)
        self.assertEqual(seen["url"], "https://api.github.com/repos/owner/relay/issues")
        self.assertEqual(seen["method"], "POST")
        self.assertEqual(seen["auth"], "Bearer PAT123")
        self.assertEqual(seen["body"]["labels"], ["fb:bug"])
        self.assertEqual(out["number"], 7)

    def test_public_relay_issue_contains_only_encrypted_envelope(self):
        bundle = {"id": "fb_secret", "kind": "bug", "text": "客户私密内容", "version": "1",
                  "platform": "mac", "context": "#/t/x", "ts": 1, "logs": "token=secret"}
        with patch.object(srv, "_feedback_public_key", return_value={"kty": "RSA"}), \
             patch("app.feedback_crypto.seal_json", return_value='{"version":1,"chunks":["cipher"]}') as seal, \
             patch("app.git.github.create_issue", return_value={"number": 1}) as create:
            self.assertTrue(srv._forward_feedback_issue("owner/relay", bundle, "user-pat"))
        args = create.call_args.args
        self.assertNotIn("客户私密内容", args[2])
        self.assertNotIn("客户私密内容", args[3])
        self.assertIn("Encrypted Operra feedback", args[2])
        self.assertIn("chunks", args[3])
        self.assertEqual(create.call_args.kwargs, {})  # 公共创建者无需 labels 权限
        self.assertIn("客户私密内容", seal.call_args.args[0]["body"])


if __name__ == "__main__":
    unittest.main()
