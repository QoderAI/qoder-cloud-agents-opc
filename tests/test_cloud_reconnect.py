import tempfile
import unittest

from app.dispatch.dispatcher import Dispatcher
from app.domain.task import TaskStatus
from app.fs.store import FsStore
from app.services.project_service import ProjectService
from app.services.task_service import TaskService


class Event:
    def __init__(self, kind, text="", data=None):
        self.kind, self.text, self.data = kind, text, data or {}


class ReconnectAdapter:
    def __init__(self, fail=False):
        self.fail = fail
        self.calls = []
        self.started = False

    def start_run(self, _spec):
        self.started = True
        raise AssertionError("重连不得创建新 Run")

    def stream_events(self, run_id, after_id=None):
        self.calls.append((run_id, after_id))
        if self.fail:
            raise RuntimeError("network unavailable")
        yield Event("step", "继续处理", {"event_id": "e10"})
        yield Event("done", "已经完成", {"event_id": "e11", "stop_reason": "end_turn"})


class Registry:
    def __init__(self, adapter):
        self.adapter = adapter

    def get(self, hitl=False, qca_model=None):
        return self.adapter


class TestCloudReconnect(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="operra-reconnect-")
        self.store = FsStore(self.root)
        project = ProjectService(self.store).create_project("ws", "重连项目", "验证重连")
        self.svc = TaskService(self.store)
        self.task = self.svc.create_task("ws", "等待云端完成的任务", project_id=project.id)
        self.svc.submit(self.task.id)
        self.svc.mark_running(self.task.id, "cloud_qca", "sess_existing")

    def test_reconnect_uses_existing_session_and_cursor(self):
        adapter = ReconnectAdapter()
        dispatcher = Dispatcher(self.svc, registry=Registry(adapter))
        status = dispatcher.reconnect_task(self.task.id, "sess_existing", after_id="e9")

        self.assertEqual(status, TaskStatus.REVIEW.value)
        self.assertEqual(adapter.calls, [("sess_existing", "e9")])
        self.assertFalse(adapter.started)
        self.assertEqual(self.store.get_run_cursor(self.task.id)["event_id"], "e11")
        self.assertEqual(self.store.get_task(self.task.id).status, TaskStatus.REVIEW)

    def test_failed_reconnect_stays_running(self):
        adapter = ReconnectAdapter(fail=True)
        dispatcher = Dispatcher(self.svc, registry=Registry(adapter))
        status = dispatcher.reconnect_task(self.task.id, "sess_existing", after_id="e9")

        self.assertEqual(status, TaskStatus.RUNNING.value)
        self.assertEqual(self.store.get_task(self.task.id).status, TaskStatus.RUNNING)


if __name__ == "__main__":
    unittest.main()
