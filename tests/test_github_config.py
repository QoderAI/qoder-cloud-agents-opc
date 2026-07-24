"""QCA 默认模式 P1：GitHub 配置（workspace PAT）+ 项目仓库绑定（链接已有 / Operra 帮建）。"""
import tempfile
import unittest

from tests._repo_helper import create_project_via_api, bare_repo

from fastapi.testclient import TestClient

from app.api.server import build_app, _repo_slug
from app.config.store import ConfigStore
from app.config.service import ConfigService
from app.fs.store import FsStore
from app.services.project_service import ProjectService


class TestUploadAllowlistSync(unittest.TestCase):
    """前端 NT_ACCEPT 与后端 _ALLOWED_UPLOAD_EXT 必须一致，否则用户会撞上"前端放行/后端拒"或反之。"""
    def test_client_and_server_allowlists_match(self):
        import re
        from pathlib import Path
        from app.api.server import _ALLOWED_UPLOAD_EXT
        appjs = Path(__file__).resolve().parents[1] / "app" / "api" / "static" / "app.js"
        m = re.search(r"const NT_ACCEPT\s*=\s*'([^']+)'", appjs.read_text(encoding="utf-8"))
        self.assertIsNotNone(m, "app.js 里未找到 NT_ACCEPT")
        client = {e.strip() for e in m.group(1).split(",") if e.strip()}
        self.assertEqual(client, set(_ALLOWED_UPLOAD_EXT))


class TestSlug(unittest.TestCase):
    def test_ascii_and_chinese(self):
        self.assertEqual(_repo_slug("My Coffee Shop"), "My-Coffee-Shop")
        self.assertTrue(_repo_slug("我的咖啡店").startswith("operra-"))   # 中文退化
        self.assertTrue(_repo_slug("café 店 99").endswith("99") or "99" in _repo_slug("café 店 99"))


class TestConfigPat(unittest.TestCase):
    def test_set_get_mask(self):
        c = ConfigService(ConfigStore(":memory:"), None)
        self.assertEqual(c.get_github_pat("ws"), "")
        c.set_github_pat("ws", "github_pat_ABCDEFGHIJ1234567890")
        self.assertEqual(c.get_github_pat("ws"), "github_pat_ABCDEFGHIJ1234567890")
        m = c.mask_secret(c.get_github_pat("ws"))
        self.assertIn("•", m); self.assertTrue(m.startswith("gith")); self.assertTrue(m.endswith("7890"))


class TestProjectGit(unittest.TestCase):
    def test_fs_set_get(self):
        root = tempfile.mkdtemp(prefix="operra-git-")
        store = FsStore(root); psvc = ProjectService(store)
        p = psvc.create_project("ws", "咖啡店", "卖手冲")
        self.assertEqual(store.get_project_git(p.id).get("remote"), "")
        self.assertEqual(store.get_project_git(p.id).get("pat"), "")
        store.set_project_git(p.id, remote="https://github.com/me/coffee.git", pat="ghp_x")
        g = store.get_project_git(p.id)
        self.assertEqual(g["remote"], "https://github.com/me/coffee.git")
        self.assertEqual(g["pat"], "ghp_x")


class TestEndpoints(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="operra-gh-")
        self.app = build_app(":memory:", workspace_root=self.root)
        self.c = TestClient(self.app)

    def test_settings_github_roundtrip_masked(self):
        r = self.c.get("/api/settings/github").json()
        self.assertFalse(r["pat_set"])
        self.c.post("/api/settings/github", json={"pat": "github_pat_ABCDEFGH1234"})
        r = self.c.get("/api/settings/github").json()
        self.assertTrue(r["pat_set"]); self.assertIn("•", r["pat_masked"])  # 不回传明文

    def test_create_project_link_existing(self):
        remote = bare_repo()
        r = self.c.post("/api/projects", json={
            "name": "咖啡店", "goal": "卖手冲", "remote": remote}).json()
        self.assertEqual(r["remote"], remote)
        g = self.c.get(f"/api/projects/{r['id']}/git").json()
        self.assertEqual(g["remote"], remote)

    def test_unreachable_remote_is_not_reported_as_bound_and_leaves_no_project(self):
        missing = tempfile.mkdtemp(prefix="operra-missing-") + "/does-not-exist.git"
        r = self.c.post("/api/projects", json={"name": "坏绑定", "goal": "g", "remote": missing})
        self.assertEqual(r.status_code, 502)
        self.assertEqual(r.json()["error"], "repo_unreachable")
        names = [p["name"] for p in self.c.get("/api/projects").json()]
        self.assertNotIn("坏绑定", names)

    def test_create_repo_requires_pat(self):
        import os as _os
        old = _os.environ.pop("GITHUB_PAT", None)
        try:
            r = self.c.post("/api/projects", json={"name": "x", "goal": "y", "create_repo": True})
            self.assertEqual(r.status_code, 400)
            self.assertEqual(r.json()["error"], "no_pat")
        finally:
            if old:
                _os.environ["GITHUB_PAT"] = old

    def test_create_repo_uses_env_github_pat_fallback(self):
        """开发/部署兜底：DB 无 token 时可用 GITHUB_PAT 环境变量建仓（与 /api/info github_connected 一致）。"""
        import os as _os
        import app.git.github as gh
        old = _os.environ.get("GITHUB_PAT")
        _os.environ["GITHUB_PAT"] = "github_pat_ENVFALLBACK999"
        orig = gh.create_repo
        remote = bare_repo()
        gh.create_repo = lambda pat, name, desc="", private=True: {
            "clone_url": remote, "html_url": "", "full_name": "me/" + name,
            "default_branch": "main"}
        try:
            r = self.c.post("/api/projects", json={"name": "EnvCoffee", "goal": "z", "create_repo": True}).json()
            self.assertEqual(r["remote"], remote)
            info = self.c.get("/api/info").json()
            self.assertTrue(info["github_connected"])
            self.assertFalse(info["github_pat_set"])
            gs = self.c.get("/api/settings/github").json()
            self.assertTrue(gs["connected"])
            self.assertTrue(gs["via_env"])
        finally:
            gh.create_repo = orig
            if old:
                _os.environ["GITHUB_PAT"] = old
            else:
                _os.environ.pop("GITHUB_PAT", None)

    def test_create_without_repo_refused_no_orphan(self):
        """ADR-116：项目必绑仓库——没 remote 没 PAT → 400 引导去连 GitHub，且**不留孤儿项目**。"""
        import os as _os
        old = _os.environ.pop("GITHUB_PAT", None)
        try:
            r = self.c.post("/api/projects", json={"name": "裸项目", "goal": "g"})
            self.assertEqual(r.status_code, 400)
            d = r.json()
            self.assertEqual(d["error"], "no_pat")
            self.assertIn("GitHub", d["message"])                          # 人话引导
            names = [p["name"] for p in self.c.get("/api/projects").json()]
            self.assertNotIn("裸项目", names)                              # 校验先于创建，无孤儿
        finally:
            if old:
                _os.environ["GITHUB_PAT"] = old

    def test_create_repo_uses_github(self):
        self.c.post("/api/settings/github", json={"pat": "github_pat_TESTTOKEN999"})
        import app.git.github as gh
        orig = gh.create_repo
        remote = bare_repo()
        gh.create_repo = lambda pat, name, desc="", private=True: {
            "clone_url": remote, "html_url": "", "full_name": "me/" + name,
            "default_branch": "main"}
        try:
            r = self.c.post("/api/projects", json={"name": "Coffee", "goal": "z", "create_repo": True}).json()
        finally:
            gh.create_repo = orig
        self.assertEqual(r["remote"], remote)
        self.assertEqual(r["repo"]["full_name"], "me/Coffee")

    def test_git_api_hides_stale_sync_when_disconnected(self):
        import os as _os
        old = _os.environ.pop("GITHUB_PAT", None)
        try:
            pid = create_project_via_api(self.c, "P", "g", remote=bare_repo())["id"]
            from app.fs.store import FsStore
            FsStore(self.root).set_project_sync_meta(pid, ok=True, message="已与远端同步")
            g = self.c.get(f"/api/projects/{pid}/git").json()
            self.assertFalse(g["github_connected"])
            self.assertFalse(g["sync_ok"])
            self.assertEqual(g["sync_message"], "")
        finally:
            if old:
                _os.environ["GITHUB_PAT"] = old

    def test_set_project_git_endpoint(self):
        pid = create_project_via_api(self.c, "p", "g")["id"]
        remote = bare_repo()
        r = self.c.post(f"/api/projects/{pid}/git", json={"remote": remote}).json()
        self.assertEqual(r["remote"], remote)

    def test_failed_rebind_preserves_previous_binding(self):
        pid = create_project_via_api(self.c, "p-safe", "g")["id"]
        before = self.c.get(f"/api/projects/{pid}/git").json()["remote"]
        missing = tempfile.mkdtemp(prefix="operra-missing-") + "/no.git"
        r = self.c.post(f"/api/projects/{pid}/git", json={"remote": missing})
        self.assertEqual(r.status_code, 502)
        after = self.c.get(f"/api/projects/{pid}/git").json()["remote"]
        self.assertEqual(after, before)


if __name__ == "__main__":
    unittest.main()


class TestQcaAndBindCreate(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="operra-qca-")
        self.c = TestClient(build_app(":memory:", workspace_root=self.root))

    def test_qca_pat_roundtrip_masked(self):
        import os as _os
        _os.environ.pop("QODER_PAT", None)
        self.assertFalse(self.c.get("/api/settings/qca").json()["pat_set"])
        self.c.post("/api/settings/qca", json={"pat": "pt-ABCDEFGH1234"})
        r = self.c.get("/api/settings/qca").json()
        self.assertTrue(r["pat_set"]); self.assertIn("•", r["pat_masked"])
        self.assertEqual(_os.environ.get("QODER_PAT"), "pt-ABCDEFGH1234")   # 注入运行时

    def test_bind_create_repo_uses_github(self):
        self.c.post("/api/settings/github", json={"pat": "github_pat_X"})
        pid = create_project_via_api(self.c, "Coffee", "z")["id"]
        import app.git.github as gh
        orig = gh.create_repo
        remote = bare_repo()
        gh.create_repo = lambda pat, name, desc="", private=True: {
            "clone_url": remote, "html_url": "", "full_name": "me/" + name, "default_branch": "main"}
        try:
            r = self.c.post(f"/api/projects/{pid}/git", json={"create_repo": True}).json()
        finally:
            gh.create_repo = orig
        self.assertEqual(r["remote"], remote)
        self.assertIsNotNone(r["repo"])

    def test_skill_zip_upload_requires_pat(self):
        import os as _os
        _os.environ.pop("QODER_PAT", None)
        import base64
        zb = base64.b64encode(b"PK\x03\x04xx").decode()
        r = self.c.post("/api/skills/upload", json={"zip_b64": zb})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["error"], "no_pat")

    def test_skill_zip_upload_rejects_non_zip(self):
        import base64
        self.c.post("/api/settings/qca", json={"pat": "pt-ABCDEFGH1234"})
        r = self.c.post("/api/skills/upload",
                        json={"zip_b64": base64.b64encode(b"not a zip").decode()})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["error"], "not_zip")
        import os as _os
        _os.environ.pop("QODER_PAT", None)

    def test_skill_register_upserts_by_name(self):
        # 无 PAT → 降级为纯内联（不报错）；同名再 register → 更新而非重复
        import os as _os
        _os.environ.pop("QODER_PAT", None)
        pid = create_project_via_api(self.c, "P", "g")["id"]
        r1 = self.c.post("/api/skills/register",
                         json={"name": "周报", "instructions": "v1", "project_id": pid}).json()
        self.assertIsNone(r1["skill_id"])               # 无 PAT → 纯内联
        self.assertEqual(r1["payload"]["instructions"], "v1")
        r2 = self.c.post("/api/skills/register",
                         json={"name": "周报", "instructions": "v2", "project_id": pid}).json()
        # 同名更新：id 不变、内容更新
        self.assertEqual(r2["id"], r1["id"])
        self.assertEqual(r2["payload"]["instructions"], "v2")
        listed = self.c.get("/api/resources?type=skill&project_id=" + pid).json()
        self.assertEqual(len([x for x in listed if x["name"] == "周报"]), 1)  # 不重复

    def test_file_only_skill_shows_in_resources(self):
        """UX-8：agent 直接丢进仓库 skills/*.md（未登记 DB）的技能也进列表，且可删。"""
        from pathlib import Path
        pid = create_project_via_api(self.c, "P2", "g")["id"]
        app = self.c.app
        pdir = Path(app.state.store.project_dir(pid))
        (pdir / "skills").mkdir(parents=True, exist_ok=True)
        (pdir / "skills" / "diaocha.md").write_text("---\nname: 调查方法\n---\n\n先查资料再写报告\n", encoding="utf-8")
        listed = self.c.get("/api/resources?type=skill&project_id=" + pid).json()
        got = [x for x in listed if x["name"] == "调查方法"]
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["source"], "file")
        self.assertIn("先查资料", got[0]["payload"]["instructions"])
        # 通过资源端点删除 → 文件被删、列表移除
        r = self.c.delete("/api/resources/" + got[0]["id"]).json()
        self.assertTrue(r["deleted"])
        self.assertFalse((pdir / "skills" / "diaocha.md").exists())
        listed = self.c.get("/api/resources?type=skill&project_id=" + pid).json()
        self.assertEqual([x for x in listed if x["name"] == "调查方法"], [])

    def test_delete_registered_skill_syncs_cloud_delete(self):
        """删本地技能时，云端登记过的（有 skill_id）也同步删除，不留 orphan。"""
        import os as _os
        self.c.post("/api/settings/qca", json={"pat": "pt-ABCDEFGH1234"})
        pid = create_project_via_api(self.c, "P3", "g")["id"]
        r = self.c.post("/api/resources", json={
            "type": "skill", "name": "周报",
            "payload": {"skill_id": "sk_cloud_9", "qca_type": "custom", "instructions": "x"},
            "project_id": pid}).json()
        deleted_ids = []

        class _FakeAdapter:
            def delete_skill(self, sid):
                deleted_ids.append(sid); return True

        class _FakeReg:
            def get(self, *a, **k):
                return _FakeAdapter()

        self.c.app.state.dispatcher.registry = _FakeReg()
        resp = self.c.delete("/api/resources/" + r["id"]).json()
        self.assertTrue(resp["deleted"])
        self.assertEqual(deleted_ids, ["sk_cloud_9"])
        _os.environ.pop("QODER_PAT", None)

    def test_delete_inline_skill_skips_cloud(self):
        """纯内联技能（无 skill_id）删除时不发云端请求。"""
        import os as _os
        _os.environ.pop("QODER_PAT", None)
        pid = create_project_via_api(self.c, "P4", "g")["id"]
        r = self.c.post("/api/skills/register",
                        json={"name": "暗号", "instructions": "v1", "project_id": pid}).json()
        called = []

        class _FakeReg:
            def get(self, *a, **k):
                called.append(True)
                raise AssertionError("不应触达云端")

        self.c.app.state.dispatcher.registry = _FakeReg()
        resp = self.c.delete("/api/resources/" + r["id"]).json()
        self.assertTrue(resp["deleted"])
        self.assertEqual(called, [])


class TestTaskUploadAndClarify(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="operra-nt-")
        self.c = TestClient(build_app(":memory:", workspace_root=self.root))
        self.pid = create_project_via_api(self.c, "P", "g")["id"]

    def test_clarify_no_clarifier_returns_empty(self):
        # 规则版 LUI 无 clarifier → 返回空问题（默认已是 cloud，此处显式切 rules）
        import os
        old = os.environ.get("OPERRA_LUI_AGENT")
        os.environ["OPERRA_LUI_AGENT"] = "0"
        try:
            c = TestClient(build_app(":memory:", workspace_root=self.root))
            self.assertEqual(c.post("/api/tasks/clarify", json={"goal": "做个东西"}).json()["question"], "")
        finally:
            if old is None:
                os.environ.pop("OPERRA_LUI_AGENT", None)
            else:
                os.environ["OPERRA_LUI_AGENT"] = old

    def test_create_task_with_text_file_writes_into_repo(self):
        from app.fs.store import FsStore
        r = self.c.post("/api/tasks", json={"goal": "参考文件做事", "project_id": self.pid,
                                            "file_name": "spec.md", "file_content": "# 需求\n要点1"}).json()
        self.assertIn("id", r)
        pdir = FsStore(self.root).project_dir(self.pid)
        self.assertTrue((__import__("pathlib").Path(pdir) / "inputs" / "spec.md").exists())

    def test_reject_binary_extension(self):
        r = self.c.post("/api/tasks", json={"goal": "x", "project_id": self.pid,
                                            "file_name": "a.png", "file_content": "xx"})
        self.assertEqual(r.status_code, 400); self.assertEqual(r.json()["error"], "bad_type")

    def test_reject_sensitive_reference_file(self):
        r = self.c.post("/api/tasks", json={"goal": "x", "project_id": self.pid,
                                            "file_name": ".env", "file_content": "API_KEY=secret"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["error"], "sensitive_file")

    def test_reject_token_hidden_in_text_file(self):
        r = self.c.post("/api/tasks", json={"goal": "x", "project_id": self.pid,
                                            "file_name": "notes.txt",
                                            "file_content": "github_pat_ABCDEFGHIJKLMNOP123456"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["error"], "sensitive_file")

    def test_reject_oversize(self):
        r = self.c.post("/api/tasks", json={"goal": "x", "project_id": self.pid,
                                            "file_name": "big.txt", "file_content": "a" * 1_100_000})
        self.assertEqual(r.status_code, 400); self.assertEqual(r.json()["error"], "too_big")

    def test_file_upload_without_valid_project_errors(self):
        # 文件需写进项目仓库；project_id 指向不存在的项目时应明确报错，而不是静默丢掉文件
        r = self.c.post("/api/tasks", json={"goal": "x", "project_id": "proj_nope",
                                            "file_name": "a.txt", "file_content": "hi"})
        self.assertEqual(r.status_code, 400); self.assertEqual(r.json()["error"], "no_project")

    def test_clarification_appended_to_goal(self):
        r = self.c.post("/api/tasks", json={"goal": "做个落地页", "project_id": self.pid,
                                            "clarification": "面向咖啡店老板，走简洁风"}).json()
        self.assertIn("id", r)
        goal = self.c.get(f"/api/tasks/{r['id']}").json()["goal"]
        self.assertIn("做个落地页", goal)          # 原始目标保留
        self.assertIn("用户补充", goal)            # 澄清以"用户补充"形式并入
        self.assertIn("面向咖啡店老板", goal)

    def test_no_clarification_keeps_goal_clean(self):
        r = self.c.post("/api/tasks", json={"goal": "做个落地页", "project_id": self.pid}).json()
        goal = self.c.get(f"/api/tasks/{r['id']}").json()["goal"]
        self.assertNotIn("用户补充", goal)         # 没澄清就不该加这段


class TestFailReason(unittest.TestCase):
    def test_detail_surfaces_fail_reason(self):
        from app.fs.store import FsStore
        from app.services.task_service import TaskService
        root = tempfile.mkdtemp(prefix="operra-fail-")
        c = TestClient(build_app(":memory:", workspace_root=root))
        store = FsStore(root); ps = ProjectService(store); ts = TaskService(store)
        p = ps.create_project("ws_default", "P", "g")
        t = ts.create_task("ws_default", "do", project_id=p.id)
        ts.submit(t.id); ts.mark_running(t.id, "e", "r")
        ts.fail(t.id, "QCA 会话超时，未产出结果")
        d = c.get(f"/api/tasks/{t.id}").json()
        self.assertEqual(d["bucket"], "error")
        self.assertEqual(d["fail_reason"], "QCA 会话超时，未产出结果")

    def test_detail_empty_fail_reason_when_not_failed(self):
        from app.fs.store import FsStore
        from app.services.task_service import TaskService
        root = tempfile.mkdtemp(prefix="operra-fail2-")
        c = TestClient(build_app(":memory:", workspace_root=root))
        store = FsStore(root); ps = ProjectService(store); ts = TaskService(store)
        p = ps.create_project("ws_default", "P", "g")
        t = ts.create_task("ws_default", "do", project_id=p.id)
        self.assertEqual(c.get(f"/api/tasks/{t.id}").json()["fail_reason"], "")

    def test_project_file_blocks_traversal(self):
        import os
        from pathlib import Path
        from app.fs.store import FsStore
        root = tempfile.mkdtemp(prefix="operra-trav-")
        c = TestClient(build_app(":memory:", workspace_root=root))
        store = FsStore(root); ps = ProjectService(store)
        p = ps.create_project("ws_default", "P", "g")
        d = Path(store.project_dir(p.id)).resolve()
        (d / "ok.txt").write_text("inside", encoding="utf-8")
        # 正常读取
        self.assertEqual(c.get(f"/api/projects/{p.id}/file", params={"path": "ok.txt"}).json()["content"], "inside")
        # 普通穿越
        self.assertEqual(c.get(f"/api/projects/{p.id}/file", params={"path": "../../../etc/hosts"}).status_code, 400)
        # 同前缀兄弟目录绕过（旧 startswith 检查会漏）
        sib = d.parent / (d.name + "_evil"); sib.mkdir(parents=True, exist_ok=True)
        (sib / "secret.txt").write_text("LEAK", encoding="utf-8")
        r = c.get(f"/api/projects/{p.id}/file", params={"path": f"../{d.name}_evil/secret.txt"})
        self.assertEqual(r.status_code, 400)
        self.assertNotIn("LEAK", r.text)

    def test_info_reports_qca_pat_set(self):
        import os
        root = tempfile.mkdtemp(prefix="operra-info-")
        prev = os.environ.get("QODER_PAT")
        os.environ.pop("QODER_PAT", None)
        try:
            c = TestClient(build_app(":memory:", workspace_root=root))
            info = c.get("/api/info").json()
            self.assertFalse(info["qca_pat_set"])
            self.assertFalse(info.get("qca_connected"))
            c.post("/api/settings/qca", json={"workspace_id": "ws_default", "pat": "pt-test-123"})
            info = c.get("/api/info").json()
            self.assertTrue(info["qca_pat_set"])
            self.assertTrue(info["qca_connected"])
            self.assertFalse(info.get("qca_via_env"))
        finally:
            if prev is None:
                os.environ.pop("QODER_PAT", None)
            else:
                os.environ["QODER_PAT"] = prev

    def test_info_reports_github_oauth_available(self):
        import os
        root = tempfile.mkdtemp(prefix="operra-oauth-info-")
        prev = os.environ.get("OPERRA_GITHUB_CLIENT_ID")
        try:
            os.environ["OPERRA_GITHUB_CLIENT_ID"] = "test-client"
            c = TestClient(build_app(":memory:", workspace_root=root))
            self.assertTrue(c.get("/api/info").json()["github_oauth_available"])
            os.environ.pop("OPERRA_GITHUB_CLIENT_ID", None)
            c2 = TestClient(build_app(":memory:", workspace_root=root))
            self.assertFalse(c2.get("/api/info").json()["github_oauth_available"])
        finally:
            if prev is None:
                os.environ.pop("OPERRA_GITHUB_CLIENT_ID", None)
            else:
                os.environ["OPERRA_GITHUB_CLIENT_ID"] = prev
