"""文件系统化（ADR-023）：建项目写 SPEC/JOURNAL；任务完成回写 JOURNAL；小O 可写 SPEC。"""
import tempfile
import unittest
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict

from app.fs.store import FsStore
from app.services.task_service import TaskService
from app.services.project_service import ProjectService
from app.dispatch.dispatcher import Dispatcher
from app.domain.task import TaskStatus
from tests._repo_helper import bind_project_git


@dataclass
class Ev:
    kind: str
    text: str = ""
    data: Dict[str, Any] = field(default_factory=dict)


class FakeRegistry:
    def __init__(self, a): self.a = a
    def get(self, hitl=False, qca_model=None): return self.a


class FakeAdapter:
    def __init__(self): self.calls = 0
    def start_run(self, spec): self.calls += 1; return "r1"
    def stream_events(self, run_id):
        yield Ev("status", "running"); yield Ev("done", "已写好首页 index.html")



class TestFsJournal(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="operra-journal-")
        self.store = FsStore(self.root)
        self.psvc = ProjectService(self.store)
        self.svc = TaskService(self.store)

    def test_scaffold_has_spec_and_journal(self):
        p = self.psvc.create_project("ws", "咖啡店", "线上卖手冲")
        pdir = Path(self.store.project_dir(p.id))
        self.assertTrue((pdir / "SPEC.md").exists())
        self.assertTrue((pdir / "JOURNAL.md").exists())
        self.assertTrue((pdir / "INDEX.md").exists())
        self.assertIn("单一事实来源", self.store.read_spec(p.id))
        self.assertIn("持续迭代规范", self.store.read_spec(p.id))

    def test_task_completion_appends_journal(self):
        import subprocess
        p = self.psvc.create_project("ws", "咖啡店", "线上卖手冲")
        bind_project_git(self.store, p.id)
        t = self.svc.create_task("ws", "做一版落地页", project_id=p.id); self.svc.submit(t.id)
        disp = Dispatcher(self.svc, registry=FakeRegistry(FakeAdapter()), sleep=lambda _: None)
        final = disp.run_task(t.id)
        self.assertEqual(final, TaskStatus.REVIEW.value)
        journal = self.store.read_journal(p.id)
        self.assertIn("做一版落地页", journal)         # 任务标题入日志
        self.assertIn("状态：review", journal)          # 系统保底写了状态
        self.assertIn("已写好首页", journal)            # 摘要来自最终输出

    def test_write_and_read_spec(self):
        p = self.psvc.create_project("ws", "咖啡店", "线上卖手冲")
        self.store.write_spec(p.id, "# 新 SPEC\n这个项目改方向了。")
        self.assertIn("改方向了", self.store.read_spec(p.id))
        self.assertIn("改方向了", (Path(self.store.project_dir(p.id)) / "SPEC.md").read_text())


if __name__ == "__main__":
    unittest.main()
