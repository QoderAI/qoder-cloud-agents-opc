"""Git 同步人话与 pull 分类（P0）。"""
import subprocess
import tempfile
import unittest
from pathlib import Path

from app.git import github, sync


class TestGitHumanize(unittest.TestCase):
    def test_humanize_auth(self):
        self.assertIn("权限", sync.humanize_git_error("remote: Permission to user/repo denied (403)"))

    def test_humanize_sso(self):
        msg = sync.humanize_git_error("remote: error: GH403: Resource protected by organization SAML enforcement")
        self.assertIn("SSO", msg)

    def test_humanize_conflict(self):
        self.assertIn("冲突", sync.humanize_git_error("Automatic merge failed; fix conflicts and then commit"))

    def test_humanize_non_ff(self):
        self.assertIn("远端", sync.humanize_git_error("! [rejected] main -> main (non-fast-forward)"))

    def test_humanize_strips_token_in_url(self):
        msg = sync.humanize_git_error("fatal: https://x-access-token:ghp_SECRET@github.com/a/b.git")
        self.assertNotIn("ghp_SECRET", msg)

    def test_humanize_giterror_prefix(self):
        self.assertIn("权限", sync.humanize_git_error("push: remote: Permission to user/repo denied (403)"))

    def test_pull_detailed_ok(self):
        bare = tempfile.mkdtemp(suffix=".git")
        subprocess.run(["git", "init", "--bare", "-q", bare], check=True)
        work = tempfile.mkdtemp()
        (Path(work) / "a.txt").write_text("1\n")
        sync.ensure_repo(work, bare)
        sync.commit_all(work, "init")
        sync.push(work, bare, token="", force=True)
        pr = sync.pull_detailed(work, bare)
        self.assertTrue(pr.ok)

    def test_classify_conflict(self):
        self.assertEqual(sync._classify_git_stderr("CONFLICT (content): merge conflict in foo"), "conflict")


class TestGithubHumanize(unittest.TestCase):
    def test_api_sso(self):
        self.assertIn("SSO", github.humanize_github_error("GitHub API 403: Resource protected by organization SAML"))

    def test_api_name_taken(self):
        self.assertIn("占用", github.humanize_github_error("GitHub API 422: name already exists on this account"))


if __name__ == "__main__":
    unittest.main()
