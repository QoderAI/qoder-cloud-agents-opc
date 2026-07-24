"""计划预览（调研 #3）。"""
import unittest

from app.operator.plan import PlanPreview, rule_plan


class TestPlanPreview(unittest.TestCase):
    def test_rule_plan_has_steps(self):
        steps = rule_plan("帮我调研竞品并写报告")
        self.assertGreaterEqual(len(steps), 2)
        self.assertTrue(any("调研" in s or "reports" in s for s in steps))

    def test_preview_uses_deterministic_plan(self):
        steps = PlanPreview().steps("做落地页")
        self.assertIn("实现", steps[1])


if __name__ == "__main__":
    unittest.main()
