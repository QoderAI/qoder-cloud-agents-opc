import unittest

from app.services.deliverable_inbox import build_file_inbox, file_bucket, normalize_artifact_ref


class TestDeliverableInbox(unittest.TestCase):
    def test_classifies_explicit_conventional_and_brain_files(self):
        files = [
            {"path": "custom/final.html", "size": 10},
            {"path": "reports/research.md", "size": 20},
            {"path": "src/app.py", "size": 30},
            {"path": "AGENTS.md", "size": 40},
            {"path": "tasks/task_1/brief.md", "size": 50},
            {"path": "artifacts/manifest.json", "size": 60},
        ]
        artifacts = [{"kind": "file", "ref": "custom/final.html", "task_id": "task_1",
                      "task_title": "制作页面", "preview": "最终页面"}]
        got = {item["path"]: item for item in build_file_inbox(files, artifacts)}
        self.assertEqual(got["custom/final.html"]["bucket"], "deliverable")
        self.assertEqual(got["custom/final.html"]["source"]["task_id"], "task_1")
        self.assertEqual(got["custom/final.html"]["verification"]["state"], "registered")
        self.assertEqual(got["reports/research.md"]["bucket"], "deliverable")
        self.assertEqual(got["src/app.py"]["bucket"], "project")
        self.assertEqual(got["AGENTS.md"]["bucket"], "brain")
        self.assertEqual(got["tasks/task_1/brief.md"]["bucket"], "brain")
        self.assertEqual(got["artifacts/manifest.json"]["bucket"], "brain")

    def test_rejects_unsafe_or_external_artifact_refs(self):
        self.assertEqual(normalize_artifact_ref("../secret"), "")
        self.assertEqual(normalize_artifact_ref("https://example.com/a"), "")
        self.assertEqual(normalize_artifact_ref("./reports/a.md"), "reports/a.md")
        self.assertEqual(file_bucket("inputs/brief.md", set()), "project")

    def test_marks_historical_path_mentions_without_claiming_registration(self):
        got = build_file_inbox(
            [{"path": "reports/old.md", "size": 5}],
            [{"kind": "file", "ref": "reports/old.md", "task_id": "task_old",
              "task_title": "旧任务", "provenance": "mentioned"}],
        )[0]
        self.assertEqual(got["source"]["task_id"], "task_old")
        self.assertEqual(got["verification"], {"state": "mentioned", "label": "任务结果中提及"})


if __name__ == "__main__":
    unittest.main()
