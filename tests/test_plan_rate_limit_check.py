import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from plan_rate_limit_check import check_plan  # noqa: E402

BOUNDED_STEP = {
    "id": "fetch",
    "action": "fetch from the API",
    "external": True,
    "risk": "medium",
    "irreversible": False,
    "requests": 20,
    "rate_limit": {"max_requests": 100, "window_seconds": 60},
    "retry": {"max_attempts": 3, "backoff_seconds": 2, "jitter": True},
    "on_rate_limited": "backoff",
    "circuit_breaker": {"failure_threshold": 5, "cooldown_seconds": 60},
    "concurrency": 2,
}


def plan_with(**overrides):
    step = copy.deepcopy(BOUNDED_STEP)
    for key, value in overrides.items():
        if value is None:
            step.pop(key, None)
        else:
            step[key] = value
    return {"plan_id": "t", "steps": [step]}


class TestRateLimitCheck(unittest.TestCase):
    def test_bounded_step_passes(self):
        verdict, findings = check_plan(plan_with())
        self.assertEqual(verdict, "BOUNDED")
        self.assertEqual(findings, [])

    def test_internal_step_skipped(self):
        verdict, _ = check_plan({"steps": [{"id": "local", "external": False}]})
        self.assertEqual(verdict, "BOUNDED")

    def test_missing_rate_limit_blocks(self):
        verdict, findings = check_plan(plan_with(rate_limit=None))
        self.assertEqual(verdict, "UNBOUNDED")
        self.assertTrue(any("rate_limit" in m for _, _, m in findings))

    def test_nonpositive_rate_limit_blocks(self):
        verdict, _ = check_plan(plan_with(rate_limit={"max_requests": 0, "window_seconds": 60}))
        self.assertEqual(verdict, "UNBOUNDED")

    def test_worst_case_over_budget_blocks(self):
        # 40 requests x 3 attempts = 120 > 100 budget
        verdict, findings = check_plan(plan_with(requests=40))
        self.assertEqual(verdict, "UNBOUNDED")
        self.assertTrue(any("worst-case" in m for _, _, m in findings))

    def test_headroom_warning(self):
        # 30 x 3 = 90, over 80% of 100 but within budget
        verdict, findings = check_plan(plan_with(requests=30))
        self.assertEqual(verdict, "REVIEW")
        self.assertTrue(any("80%" in m for _, _, m in findings))

    def test_retries_without_backoff_block(self):
        verdict, _ = check_plan(plan_with(retry={"max_attempts": 3}))
        self.assertEqual(verdict, "UNBOUNDED")

    def test_retries_without_jitter_warn(self):
        verdict, findings = check_plan(
            plan_with(retry={"max_attempts": 3, "backoff_seconds": 2}))
        self.assertEqual(verdict, "REVIEW")
        self.assertTrue(any("jitter" in m for _, _, m in findings))

    def test_retry_immediately_blocks(self):
        verdict, _ = check_plan(plan_with(on_rate_limited="retry_immediately"))
        self.assertEqual(verdict, "UNBOUNDED")

    def test_missing_429_strategy_blocks(self):
        verdict, _ = check_plan(plan_with(on_rate_limited=None))
        self.assertEqual(verdict, "UNBOUNDED")

    def test_high_risk_without_breaker_blocks(self):
        verdict, _ = check_plan(plan_with(risk="high", circuit_breaker=None))
        self.assertEqual(verdict, "UNBOUNDED")

    def test_irreversible_without_breaker_blocks(self):
        verdict, _ = check_plan(plan_with(irreversible=True, circuit_breaker=None))
        self.assertEqual(verdict, "UNBOUNDED")

    def test_medium_risk_without_breaker_warns(self):
        verdict, _ = check_plan(plan_with(circuit_breaker=None))
        self.assertEqual(verdict, "REVIEW")

    def test_concurrency_without_limit_blocks(self):
        verdict, findings = check_plan(plan_with(rate_limit=None, concurrency=4))
        self.assertEqual(verdict, "UNBOUNDED")
        self.assertTrue(any("concurrency" in m for _, _, m in findings))

    def test_high_concurrency_warns(self):
        verdict, _ = check_plan(plan_with(concurrency=16))
        self.assertEqual(verdict, "REVIEW")

    def test_invalid_plan_raises(self):
        with self.assertRaises(ValueError):
            check_plan({"no_steps": True})


if __name__ == "__main__":
    unittest.main()
