"""Dispatcher 失败原因人话（P0 hollow_success 等）。"""
import unittest

from app.dispatch.dispatcher import Dispatcher
from app.engine.resilience import TRANSIENT_INFRA


class _Err:
    def __init__(self, category, raw):
        self.category = category
        self.raw = raw


class TestFailReason(unittest.TestCase):
    def test_hollow_success(self):
        r = Dispatcher._fail_reason(_Err(TRANSIENT_INFRA, "hollow_success: empty"))
        self.assertIn("没有产出", r)

    def test_corrupt(self):
        r = Dispatcher._fail_reason(_Err(TRANSIENT_INFRA, "corrupt_output: xml"))
        self.assertIn("污染", r)

    def test_turn_cancelled(self):
        r = Dispatcher._fail_reason(_Err(TRANSIENT_INFRA, "turn_cancelled: QCA turn was cancelled"))
        self.assertIn("意外中断", r)
        self.assertIn("追加指令", r)


if __name__ == "__main__":
    unittest.main()
