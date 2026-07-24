"""File-System-Base 契约：scaffold、Dispatcher 注入、QCA 续传前缀。"""
import subprocess
import tempfile
import unittest
from pathlib import Path

from app.config.store import ConfigStore
from app.config.service import ConfigService
from app.dispatch.dispatcher import Dispatcher
from app.domain.task import TaskStatus
from app.fs.contract import qca_agent_system_prompt
from app.fs.store import FsStore
from app.services.project_service import ProjectService
from app.services.task_service import TaskService
from app.engine.qca_provision import _TASK_SYS
from tests._repo_helper import bind_project_git


class RecordingAdapter:
    def __init__(self):
        self.spec = None

    def start_run(self, spec):
        self.spec = spec
        return "r1"

    def stream_events(self, run_id):
        from tests.test_dispatcher import Ev
        yield Ev("done", "ok")


class RecordingQca:
    def __init__(self):
        self.resumed = []

    def start_run(self, spec):
        return "sess_1"

    def resume_run(self, sid, spec):
        self.resumed.append(spec.goal)
        return sid

    def stream_events(self, run_id):
        from tests.test_dispatcher import Ev
        yield Ev("done", "ok")


class FakeRegistry:
    def __init__(self, a):
        self.a = a

    def get(self, hitl=False, qca_model=None):
        return self.a



class TestFsContract(unittest.TestCase):
    def test_scaffold_has_index_and_rigid_spec(self):
        root = tempfile.mkdtemp(prefix="operra-fsc-")
        store = FsStore(root)
        psvc = ProjectService(store)
        p = psvc.create_project("ws", "调研仓", "做竞品分析")
        pdir = Path(store.project_dir(p.id))
        self.assertTrue((pdir / "INDEX.md").exists())
        spec = store.read_spec(p.id)
        self.assertIn("持续迭代规范", spec)
        self.assertIn("命名规范", spec)
        agents = store.read_agents(p.id)
        self.assertIn("INDEX.md", agents)

    def test_first_dispatch_injects_fs_discipline(self):
        root = tempfile.mkdtemp(prefix="operra-fsc-d-")
        store = FsStore(root)
        svc = TaskService(store)
        psvc = ProjectService(store)
        p = psvc.create_project("ws", "咖啡", "卖手冲")
        bind_project_git(store, p.id)
        t = svc.create_task("ws", "写菜单", project_id=p.id)
        svc.submit(t.id)
        adapter = RecordingAdapter()
        disp = Dispatcher(svc, registry=FakeRegistry(adapter), sleep=lambda _: None)
        disp.run_task(t.id)
        ins = adapter.spec.instructions
        self.assertIn("file-system-base", ins)
        self.assertIn("INDEX.md", ins)
        self.assertIn("AGENTS.md", ins)
        self.assertIn("git push", ins)

    def test_qca_resume_injects_fs_prefix(self):
        root = tempfile.mkdtemp(prefix="operra-fsc-r-")
        store = FsStore(root)
        svc = TaskService(store)
        psvc = ProjectService(store)
        cfg = ConfigService(ConfigStore(":memory:"), None)
        p = psvc.create_project("ws", "P", "g")
        bind_project_git(store, p.id, pat="tok")
        t = svc.create_task("ws", "做报告", project_id=p.id)
        svc.submit(t.id)
        adapter = RecordingQca()
        disp = Dispatcher(svc, registry=FakeRegistry(adapter),
                          config_service=cfg, sleep=lambda _: None)
        disp.run_task(t.id)
        svc.revise(t.id, "补一节竞品对比")
        disp.run_task(t.id)
        goal = adapter.resumed[0]
        self.assertIn("续传轮", goal)
        self.assertIn("AGENTS.md", goal)
        self.assertIn("INDEX.md", goal)
        self.assertIn("git push", goal)
        self.assertIn("最终交付格式", goal)
        self.assertIn("过程独白", goal)
        self.assertIn("补一节竞品对比", goal)

    def test_qca_agent_system_has_fs_contract(self):
        sys = qca_agent_system_prompt()
        self.assertIn("AGENTS.md", sys)
        self.assertIn("INDEX.md", sys)
        self.assertIn("## 验证", sys)
        self.assertIn("最终回复是给终端用户的工作回执", sys)
        self.assertEqual(_TASK_SYS, sys)


if __name__ == "__main__":
    unittest.main()
