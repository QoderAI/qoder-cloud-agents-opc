"""Task 状态机单元测试（docs/02 §2 的不变量）。"""
import unittest

from app.domain.task import (
    TaskStatus, VisibleBucket, bucket_of, can_transition, assert_transition,
    InvalidTransition, TERMINAL, title_from_goal,
)


class TestTransitions(unittest.TestCase):
    def test_happy_path_legal(self):
        path = [
            (TaskStatus.DRAFT, TaskStatus.TRIAGE),
            (TaskStatus.TRIAGE, TaskStatus.QUEUED),
            (TaskStatus.QUEUED, TaskStatus.RUNNING),
            (TaskStatus.RUNNING, TaskStatus.REVIEW),
            (TaskStatus.REVIEW, TaskStatus.DONE),
        ]
        for frm, to in path:
            self.assertTrue(can_transition(frm, to), f"{frm}->{to} 应合法")

    def test_running_to_done_forbidden(self):
        # 不变量 #3：Running→Done 不允许直连，必须经 Review
        self.assertFalse(can_transition(TaskStatus.RUNNING, TaskStatus.DONE))
        with self.assertRaises(InvalidTransition):
            assert_transition(TaskStatus.RUNNING, TaskStatus.DONE)

    def test_terminal_states_only_reopen_to_running(self):
        # ADR-075：任务永远可追加——「终态」唯一出边是被追加指令重新打开 →RUNNING
        for s in TERMINAL:
            outs = {t for t in TaskStatus if can_transition(s, t)}
            self.assertEqual(outs, {TaskStatus.RUNNING},
                             f"{s} 只应能重新打开到 RUNNING，实得 {outs}")

    def test_needs_input_loop(self):
        self.assertTrue(can_transition(TaskStatus.RUNNING, TaskStatus.NEEDS_INPUT))
        self.assertTrue(can_transition(TaskStatus.NEEDS_INPUT, TaskStatus.RUNNING))

    def test_review_can_revise_back_to_running(self):
        self.assertTrue(can_transition(TaskStatus.REVIEW, TaskStatus.RUNNING))


class TestBuckets(unittest.TestCase):
    def test_bucket_mapping(self):
        self.assertEqual(bucket_of(TaskStatus.TRIAGE), VisibleBucket.RUNNING)
        self.assertEqual(bucket_of(TaskStatus.QUEUED), VisibleBucket.RUNNING)
        self.assertEqual(bucket_of(TaskStatus.RUNNING), VisibleBucket.RUNNING)
        self.assertEqual(bucket_of(TaskStatus.NEEDS_INPUT), VisibleBucket.ACTION_REQUIRED)
        self.assertEqual(bucket_of(TaskStatus.CLARIFYING), VisibleBucket.ACTION_REQUIRED)
        self.assertEqual(bucket_of(TaskStatus.REVIEW), VisibleBucket.READY)
        self.assertEqual(bucket_of(TaskStatus.DONE), VisibleBucket.DONE)
        self.assertEqual(bucket_of(TaskStatus.FAILED), VisibleBucket.ERROR)

    def test_every_status_has_a_bucket(self):
        for s in TaskStatus:
            self.assertIsInstance(bucket_of(s), VisibleBucket)

    # 注：前端不再展示桶状态（ADR-075 改为红点模型），原「BUCKET 映射覆盖」测试随之移除。


class TestTitle(unittest.TestCase):
    def test_title_from_goal(self):
        self.assertEqual(title_from_goal("做一版产品落地页。参考某风格"), "做一版产品落地页")
        self.assertEqual(title_from_goal(""), "未命名任务")
        long = title_from_goal("x" * 100)
        self.assertTrue(long.endswith("…"))           # 超长加省略号
        self.assertEqual(len(long), 41)               # 40 字符 + 省略号
        self.assertEqual(title_from_goal("x" * 40), "x" * 40)   # 恰好不超 → 不加省略号


if __name__ == "__main__":
    unittest.main()
