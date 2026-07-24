import subprocess
import tempfile
import unittest
from pathlib import Path

from app.services.artifact_history import ArtifactHistoryError, ArtifactHistoryService


class TestArtifactHistory(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="operra-history-"))
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(["git", "config", "user.email", "operra@example.test"], cwd=self.root, check=True)
        subprocess.run(["git", "config", "user.name", "Operra Test"], cwd=self.root, check=True)
        (self.root / "reports").mkdir()
        self.file = self.root / "reports" / "final.md"
        self.file.write_text("first\n", encoding="utf-8")
        self._commit("first version")
        self.file.write_text("second\n", encoding="utf-8")
        self._commit("second version")
        self.file.write_text("working copy\n", encoding="utf-8")
        self.service = ArtifactHistoryService(self.root)

    def _commit(self, message):
        subprocess.run(["git", "add", "reports/final.md"], cwd=self.root, check=True)
        subprocess.run(["git", "commit", "-q", "-m", message], cwd=self.root, check=True)

    def test_lists_working_copy_then_commits(self):
        rows = self.service.list("reports/final.md")
        self.assertEqual(rows[0]["revision"], "current")
        self.assertTrue(rows[0]["current"])
        self.assertEqual([row["message"] for row in rows[1:3]], ["second version", "first version"])

    def test_reads_current_and_historical_content(self):
        rows = self.service.list("reports/final.md")
        self.assertEqual(self.service.read("reports/final.md", "current")["content"], "working copy\n")
        self.assertEqual(self.service.read("reports/final.md", rows[2]["revision"])["content"], "first\n")

    def test_rejects_traversal_and_unknown_revision(self):
        with self.assertRaises(ArtifactHistoryError):
            self.service.list("../secret.txt")
        with self.assertRaises(ArtifactHistoryError):
            self.service.read("reports/final.md", "HEAD")


if __name__ == "__main__":
    unittest.main()
