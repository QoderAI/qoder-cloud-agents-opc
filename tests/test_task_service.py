"""TaskService + EventStore 集成测试（事件溯源 happy path 与不变量）。"""
import unittest

from app.domain.events import EventType
from app.domain.task import TaskStatus, VisibleBucket
from app.domain.task import InvalidTransition
from app.store.event_store import EventStore
from app.services.task_service import TaskService

WS = "ws_test"


class TestHappyPath(unittest.TestCase):
    def setUp(self):
        self.store = EventStore(":memory:")
        self.svc = TaskService(self.store)

    def test_create_submit_run_review_accept(self):
        t = self.svc.create_task(WS, "做一版落地页。参考某风格")
        self.assertEqual(t.status, TaskStatus.DRAFT)
        self.assertEqual(t.title, "做一版落地页")

        self.svc.submit(t.id)
        self.assertEqual(self.store.get_task(t.id).status, TaskStatus.QUEUED)

        self.svc.mark_running(t.id, engine="cloud_qca", run_id="sess_x")
        self.assertEqual(self.store.get_task(t.id).status, TaskStatus.RUNNING)

        self.svc.add_artifact(t.id, kind="file", ref="files/landing.html", name="landing.html")
        self.svc.to_review(t.id)
        self.assertEqual(self.store.get_task(t.id).status, TaskStatus.REVIEW)
        self.assertEqual(self.store.get_task(t.id).bucket, VisibleBucket.READY)

        self.svc.accept(t.id)
        self.assertEqual(self.store.get_task(t.id).status, TaskStatus.DONE)

        # 事件溯源：重放重建的状态应与投影一致
        rebuilt = self.store.rebuild_task(t.id)
        self.assertEqual(rebuilt.status, TaskStatus.DONE)

        # 事件序列含关键里程碑
        types = [e.type for e in self.store.get_events(t.id)]
        self.assertEqual(types[0], EventType.TASK_CREATED)
        self.assertIn(EventType.RUN_DISPATCHED, types)
        self.assertIn(EventType.ARTIFACT, types)
        self.assertEqual(types[-1], EventType.STATUS_CHANGED)  # →DONE

    def test_seq_is_monotonic(self):
        t = self.svc.create_task(WS, "x")
        self.svc.submit(t.id)
        seqs = [e.seq for e in self.store.get_events(t.id)]
        self.assertEqual(seqs, list(range(1, len(seqs) + 1)))


class TestInvariants(unittest.TestCase):
    def setUp(self):
        self.store = EventStore(":memory:")
        self.svc = TaskService(self.store)

    def test_cannot_accept_from_running(self):
        # 不变量 #3：必须经 Review
        t = self.svc.create_task(WS, "x")
        self.svc.submit(t.id)
        self.svc.mark_running(t.id, "cloud_qca", "r1")
        with self.assertRaises(InvalidTransition):
            self.svc.accept(t.id)

    def test_needs_input_requires_question(self):
        t = self.svc.create_task(WS, "x")
        self.svc.submit(t.id)
        self.svc.mark_running(t.id, "cloud_qca", "r1")
        with self.assertRaises(ValueError):
            self.svc.request_input(t.id, "")

    def test_fail_requires_reason(self):
        t = self.svc.create_task(WS, "x")
        self.svc.submit(t.id)
        with self.assertRaises(ValueError):
            self.svc.fail(t.id, "")

    def test_fail_has_human_reason(self):
        t = self.svc.create_task(WS, "x")
        self.svc.submit(t.id)
        self.svc.fail(t.id, "云端执行后端暂时不可用，已多次重试未果")
        ft = self.store.get_task(t.id)
        self.assertEqual(ft.status, TaskStatus.FAILED)
        failed = [e for e in self.store.get_events(t.id) if e.type == EventType.FAILED]
        self.assertTrue(failed[0].payload["reason"])

    def test_needs_input_loop_and_resume(self):
        t = self.svc.create_task(WS, "x")
        self.svc.submit(t.id)
        self.svc.mark_running(t.id, "cloud_qca", "r1")
        self.svc.request_input(t.id, "主色调用什么？", options=["品牌蓝", "暖色"])
        self.assertEqual(self.store.get_task(t.id).bucket, VisibleBucket.ACTION_REQUIRED)
        self.svc.provide_input(t.id, "品牌蓝")
        self.assertEqual(self.store.get_task(t.id).status, TaskStatus.RUNNING)


class TestListing(unittest.TestCase):
    def test_list_and_filter_by_bucket(self):
        store = EventStore(":memory:")
        svc = TaskService(store)
        a = svc.create_task(WS, "任务A")
        svc.submit(a.id); svc.mark_running(a.id, "cloud_qca", "r")  # RUNNING bucket
        b = svc.create_task(WS, "任务B")
        svc.submit(b.id); svc.mark_running(b.id, "cloud_qca", "r")
        svc.to_review(b.id)  # READY bucket

        all_tasks = store.list_tasks(WS)
        self.assertEqual(len(all_tasks), 2)
        ready = store.list_tasks(WS, buckets=[VisibleBucket.READY])
        self.assertEqual([t.id for t in ready], [b.id])


if __name__ == "__main__":
    unittest.main()
