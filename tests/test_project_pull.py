"""POST /api/projects/{id}/pull：任务后从远端拉回文件。"""
import subprocess
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from app.api.server import build_app
from app.fs.store import FsStore
from app.services.project_service import ProjectService


class TestProjectPull(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="operra-pull-")
        self.store = FsStore(self.root)
        self.psvc = ProjectService(self.store)
        self.app = build_app(":memory:", workspace_root=self.root)
        self.c = TestClient(self.app)
        self.bare = tempfile.mkdtemp(suffix=".git")
        subprocess.run(["git", "init", "--bare", "-q", self.bare], check=True)
        self.p = self.psvc.create_project("ws", "P", "g")
        self.store.set_project_git(self.p.id, remote=self.bare, pat="tok_test")

    def test_pull_brings_remote_file(self):
        from app.git import sync as gs
        pdir = self.store.project_dir(self.p.id)
        gs.ensure_repo(pdir, self.bare)
        gs.commit_all(pdir, "local scaffold")
        gs.push(pdir, self.bare, force=True)
        agent = tempfile.mkdtemp()
        gs.clone(self.bare, agent)
        (Path(agent) / "report.html").write_text("<html>cloud</html>\n", encoding="utf-8")
        gs.commit_all(agent, "agent push")
        gs.push(agent, self.bare)
        r = self.c.post(f"/api/projects/{self.p.id}/pull")
        self.assertEqual(r.status_code, 200, r.json())
        self.assertTrue(r.json().get("pulled"))
        self.assertTrue((Path(pdir) / "report.html").exists())
        self.assertIn("cloud", (Path(pdir) / "report.html").read_text())


if __name__ == "__main__":
    unittest.main()
