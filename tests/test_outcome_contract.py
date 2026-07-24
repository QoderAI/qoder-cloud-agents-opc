"""P0 结果契约：历史聚合消息读取时清洗，原始事件与 Trace 保持可审计。"""
import tempfile
import unittest

from fastapi.testclient import TestClient

from app.api.server import build_app
from app.fs.store import FsStore
from app.services.project_service import ProjectService
from app.services.task_service import TaskService


class TestOutcomeContract(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="operra-outcome-")
        self.app = build_app(":memory:", workspace_root=self.root)
        self.client = TestClient(self.app)
        self.store = FsStore(self.root)
        project = ProjectService(self.store).create_project("ws_default", "审计项目", "检查交付")
        self.task = TaskService(self.store).create_task(
            "ws_default", "整理报告", project_id=project.id)

    def test_historical_mixed_activity_is_clean_only_in_projection(self):
        raw = ("先检查一下现有文件。\n\nNow I need to rewrite the final section.\n\n"
               "## 结论\n报告已经整理完成。\n\n## 交付物\n- `reports/audit.md`")
        svc = TaskService(self.store)
        svc.activity(self.task.id, raw, deliverable=True)
        svc.record_run_event(self.task.id, "step", raw)

        detail = self.client.get(f"/api/tasks/{self.task.id}").json()
        self.assertEqual(len(detail["conversation"]), 1)
        visible = detail["conversation"][0]
        self.assertTrue(visible["cleaned"])
        self.assertNotIn("先检查", visible["text"])
        self.assertNotIn("Now I need", visible["text"])
        self.assertIn("reports/audit.md", visible["text"])
        # 原始活动与 Trace 不改写，排障/审计仍能看到完整事实。
        self.assertIn("Now I need", detail["activities"][0]["text"])
        self.assertIn("Now I need", detail["trace"][0]["text"])


if __name__ == "__main__":
    unittest.main()
