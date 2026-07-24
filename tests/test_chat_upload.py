"""浮窗对话上传文件 + 工作区级隐藏项目（ADR-096）。"""
import tempfile
import unittest

from fastapi.testclient import TestClient

from app.api.server import build_app


class TestWorkspaceAndUpload(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="operra-up-")
        self.c = TestClient(build_app(":memory:", workspace_root=self.root))

    def _persisted_task(self, project_id, goal):
        """Create fixture state without starting an unrelated dispatcher thread."""
        from app.services.task_service import TaskService
        return TaskService(self.c.app.state.store).create_task(
            "ws_default", goal, project_id=project_id,
        )

    def test_workspace_project_hidden(self):
        wid = self.c.get("/api/workspace").json()["project_id"]
        self.assertTrue(wid)
        self.assertEqual(self.c.get("/api/workspace").json()["project_id"], wid)   # 稳定
        # 不出现在首页项目列表
        self.assertNotIn(wid, [p["id"] for p in self.c.get("/api/projects").json()])

    def test_project_list_includes_home_pulse_without_detail_fanout(self):
        from tests._repo_helper import create_project_via_api
        from app.services.task_service import TaskService
        pid = create_project_via_api(self.c, "有成果的项目")["id"]
        service = TaskService(self.c.app.state.store)
        task = service.create_task("ws_default", "交付一份首页成果", project_id=pid)
        service.submit(task.id)
        service.mark_running(task.id, "e", "r")
        service.activity(task.id, "首页成果已经完成。", deliverable=True)
        service.to_review(task.id)

        listed = {p["id"]: p for p in self.c.get("/api/projects").json()}
        self.assertEqual(listed[pid]["pulse"]["task_id"], task.id)
        self.assertIn("首页成果", listed[pid]["pulse"]["result"])

    def test_upload_text_file_into_project(self):
        from tests._repo_helper import create_project_via_api
        pid = create_project_via_api(self.c, "P")["id"]
        r = self.c.post(f"/api/projects/{pid}/files", json={"name": "note.md", "content": "# hi"}).json()
        self.assertTrue(r["ok"])
        self.assertEqual(r["path"], "inputs/note.md")
        files = [f["path"] for f in self.c.get(f"/api/projects/{pid}/files").json()]
        self.assertIn("inputs/note.md", files)
        self.assertEqual(self.c.get(f"/api/projects/{pid}/file?path=inputs/note.md").json()["content"], "# hi")

    def test_files_endpoint_exposes_deliverable_source_and_brain_bucket(self):
        from pathlib import Path
        from tests._repo_helper import create_project_via_api
        pid = create_project_via_api(self.c, "P")["id"]
        task = self._persisted_task(pid, "制作页面")
        store = self.c.app.state.store
        pdir = Path(store.project_dir(pid))
        (pdir / "reports").mkdir(exist_ok=True)
        (pdir / "reports" / "final.html").write_text("<h1>done</h1>")
        store.append_event(task.id, "task.artifact", {"kind": "file", "ref": "reports/final.html",
                                                        "name": "final.html", "preview": "最终页面"})
        files = {f["path"]: f for f in self.c.get(f"/api/projects/{pid}/files").json()}
        self.assertEqual(files["reports/final.html"]["bucket"], "deliverable")
        self.assertEqual(files["reports/final.html"]["source"]["task_id"], task.id)
        self.assertEqual(files["reports/final.html"]["verification"]["state"], "registered")
        self.assertEqual(files["AGENTS.md"]["bucket"], "brain")

    def test_historical_deliverable_path_mention_recovers_task_provenance(self):
        from pathlib import Path
        from tests._repo_helper import create_project_via_api
        pid = create_project_via_api(self.c, "P")["id"]
        task = self._persisted_task(pid, "输出 reports/history.md")
        pdir = Path(self.c.app.state.store.project_dir(pid))
        (pdir / "reports").mkdir(exist_ok=True)
        (pdir / "reports" / "history.md").write_text("done")
        files = {f["path"]: f for f in self.c.get(f"/api/projects/{pid}/files").json()}
        self.assertEqual(files["reports/history.md"]["source"]["task_id"], task.id)
        self.assertEqual(files["reports/history.md"]["verification"]["state"], "mentioned")

    def test_learning_proposal_api_is_not_user_facing(self):
        from tests._repo_helper import create_project_via_api
        pid = create_project_via_api(self.c, "P")["id"]
        task = self._persisted_task(pid, "确认写作偏好")
        response = self.c.post(f"/api/projects/{pid}/learning-proposals", json={
            "target": "memory", "title": "写作偏好", "content": "- 结论先行", "task_id": task.id,
        })
        self.assertEqual(response.status_code, 404)

    def test_project_has_no_learning_settings_api(self):
        from tests._repo_helper import create_project_via_api
        pid = create_project_via_api(self.c, "Learning")['id']
        self.assertEqual(self.c.get(f"/api/projects/{pid}/learning-settings").status_code, 404)
        self.assertNotIn("learning", self.c.get(f"/api/projects/{pid}").json())

    def test_learning_audit_is_read_only_except_safe_rollback(self):
        from pathlib import Path
        from app.services.learning_proposals import LearningProposalService
        from app.services.task_service import TaskService
        from tests._repo_helper import create_project_via_api
        pid = create_project_via_api(self.c, "Learning audit")["id"]
        store = self.c.app.state.store
        # 这是 learning audit 的同步读写测试，不应启动真实后台派发；否则
        # dispatcher 可能在 rollback 同时重建项目 index，造成 Linux CI 偶发 404。
        task = TaskService(store).create_task("ws_default", "确认写作偏好", project_id=pid)
        project_dir = Path(store.project_dir(pid))
        service = LearningProposalService(project_dir)
        row = service.create(target="memory", title="写作偏好", content="- 结论先行", task_id=task.id)
        service.apply(row["id"])

        audit = self.c.get(f"/api/projects/{pid}/learning-audit").json()
        self.assertEqual(audit[0]["id"], row["id"])
        self.assertEqual(audit[0]["status"], "applied")
        self.assertEqual(audit[0]["task_title"], task.title)
        rolled = self.c.post(f"/api/projects/{pid}/learning-audit/{row['id']}/rollback")
        self.assertEqual(rolled.status_code, 200)
        self.assertEqual(rolled.json()["status"], "rolled_back")
        self.assertNotIn("写作偏好", (project_dir / "MEMORY.md").read_text(encoding="utf-8"))

    def test_artifact_history_api_exposes_current_version(self):
        from pathlib import Path
        from tests._repo_helper import create_project_via_api
        pid = create_project_via_api(self.c, "History")["id"]
        project_dir = Path(self.c.app.state.store.project_dir(pid))
        (project_dir / "reports").mkdir(exist_ok=True)
        (project_dir / "reports" / "final.md").write_text("current result", encoding="utf-8")

        rows = self.c.get(f"/api/projects/{pid}/files/history?path=reports/final.md").json()
        self.assertEqual(rows[0]["revision"], "current")
        version = self.c.get(
            f"/api/projects/{pid}/file/version?path=reports/final.md&revision=current"
        ).json()
        self.assertEqual(version["content"], "current result")
        self.assertEqual(self.c.get(
            f"/api/projects/{pid}/files/history?path=../secret.txt"
        ).status_code, 400)

    def test_upload_rejects_binary_ext(self):
        from tests._repo_helper import create_project_via_api
        pid = create_project_via_api(self.c, "P")["id"]
        r = self.c.post(f"/api/projects/{pid}/files", json={"name": "x.exe", "content": "x"})
        self.assertEqual(r.status_code, 400)

    def test_upload_rejects_private_key_content(self):
        from tests._repo_helper import create_project_via_api
        pid = create_project_via_api(self.c, "P")['id']
        r = self.c.post(f"/api/projects/{pid}/files", json={
            "name": "reference.txt", "content": "-----BEGIN OPENSSH PRIVATE KEY-----\nabc"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["error"], "sensitive_file")

    def test_upload_to_workspace_project(self):
        wid = self.c.get("/api/workspace").json()["project_id"]
        r = self.c.post(f"/api/projects/{wid}/files", json={"name": "pref.txt", "content": "dark mode"}).json()
        self.assertTrue(r["ok"])   # 工作台上下文的文件落隐藏工作区项目

    def test_download_returns_attachment(self):
        from tests._repo_helper import create_project_via_api
        pid = create_project_via_api(self.c, "P")["id"]
        self.c.post(f"/api/projects/{pid}/files", json={"name": "report.md", "content": "# 结论"})
        r = self.c.get(f"/api/projects/{pid}/download?path=inputs/report.md")
        self.assertEqual(r.status_code, 200)
        self.assertIn("attachment", r.headers.get("content-disposition", ""))
        self.assertIn("report.md", r.headers.get("content-disposition", ""))
        self.assertEqual(r.content.decode("utf-8"), "# 结论")

    def test_html_preview_is_untrusted_but_keeps_selection_bridge(self):
        from pathlib import Path
        from tests._repo_helper import create_project_via_api
        pid = create_project_via_api(self.c, "P")["id"]
        pdir = Path(self.c.app.state.store.project_dir(pid))
        (pdir / "preview.html").write_text(
            "<!doctype html><head><meta http-equiv='Content-Security-Policy' content=\"script-src 'none'\"></head>"
            "<h1>结果</h1><script>fetch('/api/projects')</script>")
        r = self.c.get(f"/api/projects/{pid}/browse/preview.html")
        self.assertEqual(r.status_code, 200)
        self.assertIn("operra.preview.selection", r.text)
        self.assertLess(r.text.index("operra.preview.selection"), r.text.index("Content-Security-Policy"))
        self.assertIn("connect-src 'none'", r.headers["content-security-policy"])
        self.assertIn("form-action 'none'", r.headers["content-security-policy"])
        self.assertEqual(r.headers["cache-control"], "no-store")

    def test_skill_zip_upload_to_workspace_project(self):
        """Oopz 工作台上传 zip 技能包走 /api/skills/upload，落到隐藏工作区项目。"""
        import base64
        import os as _os
        wid = self.c.get("/api/workspace").json()["project_id"]
        self.c.post("/api/settings/qca", json={"pat": "pt-ABCDEFGH1234"})
        zb = base64.b64encode(b"PK\x03\x04skillzip").decode()

        class _FakeAdapter:
            def upload_skill_zip(self, _bytes):
                return {"id": "sk-1", "name": "周报技能"}

        class _FakeReg:
            def get(self, *a, **k):
                return _FakeAdapter()

        self.c.app.state.dispatcher.registry = _FakeReg()
        r = self.c.post("/api/skills/upload", json={"zip_b64": zb, "project_id": wid}).json()
        self.assertEqual(r.get("name"), "周报技能")
        skills = [s["name"] for s in self.c.get(f"/api/resources?type=skill&project_id={wid}").json()]
        self.assertIn("周报技能", skills)
        _os.environ.pop("QODER_PAT", None)

    def test_download_blocks_traversal_and_internal(self):
        from tests._repo_helper import create_project_via_api
        pid = create_project_via_api(self.c, "P")["id"]
        self.assertEqual(self.c.get(f"/api/projects/{pid}/download?path=../../etc/passwd").status_code, 400)
        self.assertEqual(self.c.get(f"/api/projects/{pid}/download?path=.operra/task.json").status_code, 400)
        self.assertEqual(self.c.get(f"/api/projects/{pid}/download?path=nope.txt").status_code, 404)


if __name__ == "__main__":
    unittest.main()
