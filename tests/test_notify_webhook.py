"""NEEDS_INPUT webhook 通知（调研 #11）。"""
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from app.domain.task import TaskStatus
from app.fs.store import FsStore
from app.services.project_service import ProjectService
from app.services.task_service import TaskService


class TestNotifyWebhook(unittest.TestCase):
    def tearDown(self):
        os.environ.pop("OPERRA_NOTIFY_WEBHOOK", None)
        os.environ.pop("OPERRA_APP_URL", None)

    @patch("app.notify.webhook.urllib.request.urlopen")
    def test_request_input_fires_webhook(self, mock_urlopen):
        os.environ["OPERRA_NOTIFY_WEBHOOK"] = "https://hooks.example/operra"
        os.environ["OPERRA_APP_URL"] = "http://127.0.0.1:8848"
        mock_urlopen.return_value.__enter__.return_value.status = 200
        root = tempfile.mkdtemp(prefix="operra-notify-")
        store = FsStore(root)
        psvc = ProjectService(store)
        p = psvc.create_project("ws", "P", "g")
        svc = TaskService(store)
        t = svc.create_task("ws", "测试任务", project_id=p.id)
        svc.submit(t.id)
        svc.mark_running(t.id, "cloud_qca", "r1")
        svc.request_input(t.id, "要发这封邮件吗？")
        self.assertEqual(store.get_task(t.id).status, TaskStatus.NEEDS_INPUT.value)
        self.assertTrue(mock_urlopen.called)
        body = mock_urlopen.call_args[0][0].data.decode("utf-8")
        payload = json.loads(body)
        self.assertEqual(payload["event"], "task.action_required")
        self.assertIn("邮件", payload["question"])


if __name__ == "__main__":
    unittest.main()
