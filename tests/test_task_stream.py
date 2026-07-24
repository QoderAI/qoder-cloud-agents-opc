"""任务 SSE /stream：after_seq 续传、stream.end、keepalive、project.files_changed（P0 长任务连接）。"""
import json
import tempfile
import threading
import time
import unittest

from fastapi.testclient import TestClient

from app.api.server import build_app
from app.domain.events import EventType
from app.domain.task import TaskStatus
from app.fs.store import FsStore
from app.services.project_service import ProjectService
from app.services.task_service import TaskService


def _parse_sse(body: str):
    frames = []
    for block in body.split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data: "):
                frames.append(json.loads(line[6:]))
    return frames


class TestTaskStream(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="operra-stream-")
        self.app = build_app(":memory:", workspace_root=self.root)
        self.c = TestClient(self.app)
        self.store = FsStore(self.root)
        psvc = ProjectService(self.store)
        self.svc = TaskService(self.store)
        p = psvc.create_project("ws_default", "测试项目", "目标")
        self.t = self.svc.create_task("ws_default", "写报告", project_id=p.id)
        self.svc.submit(self.t.id)
        self.svc.mark_running(self.t.id, "cloud_qca", "run1")
        self.svc.to_review(self.t.id)

    def test_stream_end_on_review(self):
        with self.c.stream("GET", f"/api/tasks/{self.t.id}/stream") as r:
            self.assertEqual(r.status_code, 200)
            frames = _parse_sse(r.read().decode())
        self.assertTrue(any(f.get("type") == "stream.end" for f in frames))

    def test_after_seq_skips_replay(self):
        self.store.append_event(self.t.id, EventType.ACTIVITY, {"text": "第一步"})
        evs = self.store.get_events(self.t.id)
        first_act_seq = next(e.seq for e in evs if e.type == EventType.ACTIVITY and e.payload.get("text") == "第一步")
        self.store.append_event(self.t.id, EventType.ACTIVITY, {"text": "第二步"})
        with self.c.stream("GET", f"/api/tasks/{self.t.id}/stream?after_seq={first_act_seq}") as r:
            frames = _parse_sse(r.read().decode())
        acts = [f for f in frames if f.get("type") == EventType.ACTIVITY]
        texts = [a["payload"]["text"] for a in acts]
        self.assertNotIn("第一步", texts)
        self.assertIn("第二步", texts)

    def test_files_changed_on_revision_bump(self):
        """文件树 revision 变更时，运行中任务的 SSE 应推送 project.files_changed。"""
        pid = self.t.project_id
        self.svc.revise(self.t.id, "继续")   # setUp 已 REVIEW，拉回 RUNNING 才能长连 stream

        def upload_and_end():
            time.sleep(0.2)
            self.c.post(f"/api/projects/{pid}/files", json={"name": "note.txt", "content": "hi"})
            time.sleep(0.3)
            self.svc.to_review(self.t.id)   # 收口 stream，避免 read() 挂到 2h 上限

        threading.Thread(target=upload_and_end, daemon=True).start()
        with self.c.stream("GET", f"/api/tasks/{self.t.id}/stream") as r:
            body = r.read().decode()
        frames = _parse_sse(body)
        changed = [f for f in frames if f.get("type") == "project.files_changed"]
        self.assertEqual(len(changed), 1)
        self.assertEqual(changed[0]["project_id"], pid)
        self.assertEqual(changed[0]["reason"], "upload")
        self.assertEqual(changed[0]["rev"], 1)
