"""Git 同步模块（ADR-025 P2）：init/commit/push/clone/pull against a local bare repo（离线）。"""
import subprocess
import tempfile
import unittest
from pathlib import Path

from app.git import sync


class TestGitSync(unittest.TestCase):
    def test_roundtrip(self):
        bare = tempfile.mkdtemp(suffix=".git")
        subprocess.run(["git", "init", "--bare", "-q", bare])
        work = tempfile.mkdtemp()
        (Path(work) / "SPEC.md").write_text("# spec\n")
        sync.ensure_repo(work, bare)
        self.assertTrue(sync.commit_all(work, "init"))
        self.assertFalse(sync.commit_all(work, "noop"))      # 无改动返回 False
        sync.push(work, bare, token="", force=True)

        dest = tempfile.mkdtemp()
        sync.clone(bare, dest)
        self.assertTrue((Path(dest) / "SPEC.md").exists())   # push 落地

        (Path(dest) / "new.txt").write_text("x")
        sync.commit_all(dest, "add"); sync.push(dest, bare)
        self.assertTrue(sync.pull(work, bare))
        self.assertTrue((Path(work) / "new.txt").exists())   # pull 拿回

    def test_adopt_empty_seeds_and_ignores_operra(self):
        bare = tempfile.mkdtemp(suffix=".git"); subprocess.run(["git", "init", "--bare", "-q", bare])
        work = tempfile.mkdtemp()
        (Path(work) / "SPEC.md").write_text("# spec\n")
        (Path(work) / ".operra").mkdir(); (Path(work) / ".operra" / "project.json").write_text("{}")
        status = sync.adopt_remote(work, bare)
        self.assertEqual(status, "seeded")
        self.assertIn(".operra", (Path(work) / ".gitignore").read_text())
        dest = tempfile.mkdtemp(); sync.clone(bare, dest)
        self.assertTrue((Path(dest) / "SPEC.md").exists())
        self.assertFalse((Path(dest) / ".operra").exists())   # 机器状态没泄漏到仓库

    def test_adopt_nonempty_pulls_remote_content(self):
        bare = tempfile.mkdtemp(suffix=".git"); subprocess.run(["git", "init", "--bare", "-q", bare])
        seed = tempfile.mkdtemp()
        (Path(seed) / "app.py").write_text("print('hi')\n")
        sync.ensure_repo(seed, bare); sync.commit_all(seed, "seed"); sync.push(seed, bare, force=True)
        # 新项目目录带自己的 scaffold，adopt 已有非空 remote
        work = tempfile.mkdtemp()
        (Path(work) / "SPEC.md").write_text("# local scaffold\n")
        status = sync.adopt_remote(work, bare)
        self.assertEqual(status, "adopted")
        self.assertTrue((Path(work) / "app.py").exists())     # 取到了远端内容

    def test_auth_url_injects_token_only_for_https(self):
        self.assertEqual(
            sync._auth_url("https://github.com/me/r.git", "tok"),
            "https://x-access-token:tok@github.com/me/r.git")
        self.assertEqual(sync._auth_url("/local/bare.git", "tok"), "/local/bare.git")  # 本地不改
        self.assertEqual(sync._auth_url("https://github.com/me/r.git", ""), "https://github.com/me/r.git")

    def test_sync_push_detailed_conflict(self):
        bare = tempfile.mkdtemp(suffix=".git")
        subprocess.run(["git", "init", "--bare", "-q", bare])
        work = tempfile.mkdtemp()
        (Path(work) / "f.txt").write_text("local-v1\n")
        sync.ensure_repo(work, bare)
        sync.commit_all(work, "local init")
        sync.push(work, bare, force=True)
        other = tempfile.mkdtemp()
        sync.clone(bare, other)
        (Path(other) / "f.txt").write_text("remote-v2\n")
        sync.commit_all(other, "remote change")
        sync.push(other, bare)
        (Path(work) / "f.txt").write_text("local-v3\n")
        sync.commit_all(work, "local diverge")
        sr = sync.sync_push_detailed(work, bare, "")
        self.assertFalse(sr.ok)
        self.assertEqual(sr.code, "conflict")

    def test_sync_push_detailed_ok_roundtrip(self):
        bare = tempfile.mkdtemp(suffix=".git")
        subprocess.run(["git", "init", "--bare", "-q", bare])
        work = tempfile.mkdtemp()
        (Path(work) / "a.txt").write_text("1\n")
        sync.ensure_repo(work, bare)
        sr = sync.sync_push_detailed(work, bare, "seed")
        self.assertTrue(sr.ok)
        dest = tempfile.mkdtemp()
        sync.clone(bare, dest)
        self.assertTrue((Path(dest) / "a.txt").exists())


if __name__ == "__main__":
    unittest.main()
