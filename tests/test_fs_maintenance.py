"""file-system-base §6：JOURNAL 归档 + MEMORY 压实。"""
import tempfile
import unittest
from pathlib import Path

from app.fs.maintenance import compact_memory, rotate_journal, maintain_project_brain


class TestFsMaintenance(unittest.TestCase):
    def test_rotate_journal_archives_old_month(self):
        pdir = Path(tempfile.mkdtemp())
        journal = pdir / "JOURNAL.md"
        journal.write_text(
            "# JOURNAL\n\n> intro\n\n"
            "## 2026-05-01 10:00 · 旧任务\n- 状态：done\n\n"
            "## 2026-07-10 12:00 · 本月任务\n- 状态：review\n",
            encoding="utf-8",
        )
        changed = rotate_journal(journal, pdir / "archive", keep_month="2026-07")
        self.assertTrue(changed)
        self.assertTrue((pdir / "archive" / "journal-2026-05.md").exists())
        txt = journal.read_text(encoding="utf-8")
        self.assertIn("2026-07-10", txt)
        self.assertNotIn("2026-05-01", txt)
        self.assertIn("archive/journal-2026-05.md", txt)

    def test_compact_memory_trims_long_body(self):
        pdir = Path(tempfile.mkdtemp())
        mem = pdir / "MEMORY.md"
        mem.write_text("# MEMORY\n\n> intro\n\n" + ("line\n" * 800), encoding="utf-8")
        self.assertTrue(compact_memory(mem, pdir / "archive", max_chars=2000))
        self.assertLess(len(mem.read_text(encoding="utf-8")), 2500)
        self.assertTrue((pdir / "archive").glob("memory-*.md"))

    def test_maintain_project_brain_on_store_dir(self):
        pdir = Path(tempfile.mkdtemp())
        (pdir / "JOURNAL.md").write_text(
            "# J\n\n## 2026-01-01 00:00 · x\n- s\n\n## 2026-07-12 00:00 · y\n- s\n",
            encoding="utf-8",
        )
        r = maintain_project_brain(pdir)
        self.assertTrue(r["journal"])


if __name__ == "__main__":
    unittest.main()
