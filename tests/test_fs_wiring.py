"""FsStore 接进 QCA Dispatcher：仓库挂载 + 项目上下文注入。"""
import tempfile
import time
import unittest

from app.fs.store import FsStore
from app.services.task_service import TaskService
from app.services.project_service import ProjectService
from app.dispatch.dispatcher import Dispatcher
from app.operator.operator import Operator
from tests.test_dispatcher import Ev, FakeAdapter, FakeRegistry, create_via_op
from tests.test_persona_resources import RecordingAdapter
from tests._repo_helper import bind_project_git


class TestDispatchInProjectDir(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="operra-fsw-")
        self.store = FsStore(self.root)
        self.tsvc = TaskService(self.store)
        self.psvc = ProjectService(self.store)
        self.adapter = RecordingAdapter()
        self.disp = Dispatcher(self.tsvc, registry=FakeRegistry(self.adapter), sleep=lambda _: None)
        self.op = Operator(self.tsvc, self.disp, project_service=self.psvc)

    def _wait_spec(self, tries=300):
        for _ in range(tries):
            if self.adapter.spec is not None:
                return
            time.sleep(0.01)

    def test_mounts_project_repo_with_spec_injected(self):
        p = self.psvc.create_project("ws", "咖啡电商", "做到月销 1000 单")
        remote = bind_project_git(self.store, p.id)
        create_via_op(self.op, "ws", "在咖啡电商项目下做一版单页落地页带支付详细需求")
        self._wait_spec()
        self.assertEqual(self.adapter.spec.engine_opts["github_repository"]["url"], remote)
        # SPEC.md + JOURNAL.md 注入（文件系统化：含项目名/目标 + 先读后写纪律）
        self.assertIn("咖啡电商", self.adapter.spec.instructions)
        self.assertIn("SPEC.md", self.adapter.spec.instructions)
        self.assertIn("file-system-base", self.adapter.spec.instructions)

    def test_no_project_goes_to_inbox(self):
        create_via_op(self.op, "ws", "随手记一个足够具体的小任务描述内容")
        names = [p.name for p in self.store.list_projects()]
        self.assertIn("收件箱", names)
        # 任务确实挂在收件箱项目下
        inbox = next(p for p in self.store.list_projects() if p.name == "收件箱")
        self.assertTrue(self.store.tasks_of_project(inbox.id))

    def test_completion_always_persists_explicit_learning(self):
        from pathlib import Path
        from app.services.learning_proposals import LearningProposalService
        p = self.psvc.create_project("ws", "知识项目")
        bind_project_git(self.store, p.id)
        result = "## 结论\n完成\n\n## 可复用经验\n- [MEMORY] 页面文案先给结论，再补证据"
        disp = Dispatcher(self.tsvc, registry=FakeRegistry(FakeAdapter([[Ev("done", result)]])),
                          sleep=lambda _: None)
        task = self.tsvc.create_task("ws", "完善页面文案规范", project_id=p.id)
        self.tsvc.submit(task.id)
        disp.run_task(task.id)
        memory = (Path(self.store.project_dir(p.id)) / "MEMORY.md").read_text()
        self.assertIn("页面文案先给结论", memory)
        rows = LearningProposalService(self.store.project_dir(p.id)).list(task_id=task.id)
        self.assertEqual(rows[0]["status"], "applied")
        visible = "\n".join(e.payload.get("text", "") for e in self.store.get_events(task.id)
                            if e.type == "task.activity")
        self.assertNotIn("[MEMORY]", visible)

if __name__ == "__main__":
    unittest.main()
