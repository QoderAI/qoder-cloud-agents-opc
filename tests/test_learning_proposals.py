import tempfile
import unittest
from pathlib import Path

from app.services.learning_proposals import LearningProposalService, strip_learning_section


class TestLearningProposals(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="operra-learn-"))
        (self.root / ".operra").mkdir()
        (self.root / "MEMORY.md").write_text("# 记忆\n")
        (self.root / "SPEC.md").write_text("# 规格\n")
        self.svc = LearningProposalService(self.root)

    def test_preview_apply_and_rollback_memory(self):
        p = self.svc.create(target="memory", title="写作偏好", content="- 结论先行", task_id="task_1")
        self.assertEqual(p["status"], "pending")
        self.assertIn("+## 写作偏好", p["diff"])
        self.assertNotIn("before", p)
        self.assertNotIn("写作偏好", (self.root / "MEMORY.md").read_text())
        applied = self.svc.apply(p["id"])
        self.assertEqual(applied["status"], "applied")
        self.assertIn("来源 Task：`task_1`", (self.root / "MEMORY.md").read_text())
        rolled = self.svc.rollback(p["id"])
        self.assertEqual(rolled["status"], "rolled_back")
        self.assertEqual((self.root / "MEMORY.md").read_text(), "# 记忆\n")

    def test_skill_is_new_file_and_rollback_removes_it(self):
        p = self.svc.create(target="skill", title="Weekly Research", content="1. 搜集\n2. 复核")
        self.assertEqual(p["path"], "skills/weekly-research.md")
        self.svc.apply(p["id"])
        self.assertIn("name: Weekly Research", (self.root / p["path"]).read_text())
        self.svc.rollback(p["id"])
        self.assertFalse((self.root / p["path"]).exists())

    def test_apply_refuses_concurrent_change(self):
        p = self.svc.create(target="spec", title="命名规则", content="统一 kebab-case")
        (self.root / "SPEC.md").write_text("# 规格\n外部新增\n")
        with self.assertRaisesRegex(RuntimeError, "已变化"):
            self.svc.apply(p["id"])

    def test_rollback_refuses_to_overwrite_later_change(self):
        p = self.svc.create(target="memory", title="偏好", content="用中文")
        self.svc.apply(p["id"])
        (self.root / "MEMORY.md").write_text((self.root / "MEMORY.md").read_text() + "新事实\n")
        with self.assertRaisesRegex(RuntimeError, "停止撤销"):
            self.svc.rollback(p["id"])

    def test_generate_extracts_marked_learning_and_is_idempotent(self):
        text = ("## 结论\n完成。\n\n## 可复用经验\n"
                "- [MEMORY] 对外文案先给结论\n"
                "- [MEMORY] 数据结论附来源\n"
                "- [SKILL:周报复核] 先核对日期，再发布")
        rows = self.svc.generate(text=text, task_id="task_2", task_title="官网文案")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["target"], "memory")
        self.assertIn("数据结论附来源", rows[0]["content"])
        self.assertEqual(rows[1]["title"], "周报复核")
        self.assertEqual(self.svc.generate(text=text, task_id="task_2", task_title="官网文案"), rows)
        english = self.svc.candidates("## Reusable learning\n- [SPEC] Cite every data claim", "Research")
        self.assertEqual(english[0]["target"], "spec")
        self.assertEqual(strip_learning_section(text), "## 结论\n完成。")

    def test_generated_proposal_can_be_edited_before_apply(self):
        p = self.svc.create(target="memory", title="旧标题", content="- 旧内容", task_id="task_3")
        edited = self.svc.update(p["id"], target="spec", title="交付规范", content="- 必须附验证")
        self.assertEqual(edited["target"], "spec")
        self.assertIn("必须附验证", edited["diff"])
        self.svc.apply(p["id"])
        self.assertIn("必须附验证", (self.root / "SPEC.md").read_text())

    def test_generate_can_apply_explicit_learning_immediately(self):
        rows = self.svc.generate(
            text="## 可复用经验\n- [MEMORY] 所有结论附证据",
            task_id="task_auto", task_title="研究规范", auto_apply=True,
        )
        self.assertEqual(rows[0]["status"], "applied")
        self.assertIn("所有结论附证据", (self.root / "MEMORY.md").read_text())


if __name__ == "__main__":
    unittest.main()
