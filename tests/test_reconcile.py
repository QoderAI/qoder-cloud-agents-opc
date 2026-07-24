"""启动对账：重启/断流后，仍 RUNNING/TRIAGE 的「孤儿」云端任务要被重新接管收口。

只测「挑哪些任务」的纯逻辑（_reconcile_targets）——重驱动本身复用 run_task 的 resume 路径（ADR-080 已验）。
"""
import unittest
from types import SimpleNamespace

from app.api.server import _reconcile_targets, _reconnect_info
from app.domain.task import TaskStatus
from app.domain.events import Event, EventType


def _t(tid, status):
    return SimpleNamespace(id=tid, status=status)


class TestReconcileTargets(unittest.TestCase):
    def test_picks_running_only(self):
        # 只收口 RUNNING（RUNNING→REVIEW 合法）；TRIAGE→REVIEW 非法、QUEUED 有 worker 兜，都不在列
        tasks = [
            _t("a", TaskStatus.RUNNING),
            _t("b", TaskStatus.TRIAGE),
            _t("c", TaskStatus.QUEUED),
            _t("d", TaskStatus.REVIEW),
            _t("e", TaskStatus.DONE),
            _t("f", TaskStatus.FAILED),
            _t("g", TaskStatus.NEEDS_INPUT),
            _t("h", TaskStatus.RUNNING),
        ]
        self.assertEqual(_reconcile_targets(tasks), ["a", "h"])

    def test_empty(self):
        self.assertEqual(_reconcile_targets([]), [])

    def test_no_orphans(self):
        self.assertEqual(_reconcile_targets([_t("x", TaskStatus.DONE), _t("y", TaskStatus.REVIEW)]), [])

    def test_recovers_cloud_session_cursor_and_done(self):
        events = [
            Event("t", EventType.RUN_DISPATCHED,
                  {"engine": "cloud_qca", "run_id": "sess_abc"}, seq=4),
            Event("t", EventType.RUN_EVENT,
                  {"kind": "step", "text": "working",
                   "data": {"run_id": "sess_abc", "event_id": "e8"}}, seq=5),
            Event("t", EventType.RUN_EVENT,
                  {"kind": "done", "text": "完成",
                   "data": {"run_id": "sess_abc", "event_id": "e9", "stop_reason": "end_turn"}}, seq=6),
        ]
        info = _reconnect_info(events, {"run_id": "sess_abc", "event_id": "e10"})
        self.assertEqual(info["run_id"], "sess_abc")
        self.assertEqual(info["after_id"], "e10")
        self.assertTrue(info["completed"])
        self.assertEqual(info["completed_text"], "完成")

    def test_unknown_legacy_run_is_not_remote_reconnectable(self):
        events = [Event("t", EventType.RUN_DISPATCHED,
                        {"engine": "retired_runtime", "run_id": "run1"}, seq=1)]
        self.assertIsNone(_reconnect_info(events))


if __name__ == "__main__":
    unittest.main()
