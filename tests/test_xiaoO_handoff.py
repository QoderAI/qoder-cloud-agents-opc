"""ADR-118：Oopz get_task 快照 + revise_task 显式代投。"""
import unittest

from app.api.server import _task_snapshot
from app.domain.events import EventType
from app.domain.task import TaskStatus
from app.store.event_store import EventStore
from app.services.task_service import TaskService


class TestXiaoOHandoff(unittest.TestCase):
    def setUp(self):
        self.store = EventStore(":memory:")
        self.svc = TaskService(self.store)
        self.ws = "ws_test"
        t = self.svc.create_task(self.ws, "写 landing page")
        self.svc.submit(t.id)
        self.svc.mark_running(t.id, "cloud_qca", "run1")
        self.svc.activity(t.id, "已读完 SPEC，正在写 index.html")
        self.tid = t.id

    def test_task_snapshot_shape(self):
        t = self.store.get_task(self.tid)
        snap = _task_snapshot(self.store, t)
        self.assertTrue(snap.get("snapshot"))
        self.assertEqual(snap["id"], self.tid)
        self.assertIn("index.html", snap["one_liner"])
        self.assertIn("status_label", snap)
        self.assertNotIn("activities", snap)

    def test_handoff_marks_via_on_followup(self):
        fb = "背景改成深蓝"
        self.store.append_event(self.tid, EventType.INPUT_PROVIDED,
                                {"answer": fb, "kind": "followup", "via": "oopz_handoff"})
        evs = [e for e in self.store.get_events(self.tid) if e.type == EventType.INPUT_PROVIDED]
        self.assertEqual(evs[-1].payload.get("via"), "oopz_handoff")
        self.assertEqual(evs[-1].payload.get("answer"), fb)

    def test_revise_via_on_review(self):
        self.svc.to_review(self.tid)
        self.svc.revise(self.tid, "标题再大点", via="oopz_handoff")
        evs = [e for e in self.store.get_events(self.tid) if e.type == EventType.INPUT_PROVIDED]
        self.assertEqual(evs[-1].payload.get("via"), "oopz_handoff")
        self.assertEqual(self.store.get_task(self.tid).status, TaskStatus.RUNNING)


if __name__ == "__main__":
    unittest.main()
