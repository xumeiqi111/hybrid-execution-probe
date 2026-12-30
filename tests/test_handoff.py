"""handoff/controller.py 的单元测试（标准库 unittest，无外部依赖）。"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "handoff"))
from controller import (  # noqa: E402
    ControllerState,
    Decision,
    HandoffBlockingError,
    HandoffController,
    HandoffReason,
    StepResult,
)


class TestHandoffController(unittest.TestCase):
    def test_normal_steps_continue(self):
        c = HandoffController("t-normal")
        self.assertEqual(c.evaluate(StepResult(1, True), {"step": 2}), Decision.CONTINUE)
        self.assertEqual(c.evaluate(StepResult(2, False, observation_text="暂时无响应"), {"step": 3}), Decision.CONTINUE)
        self.assertEqual(c.state, ControllerState.RUNNING)

    def test_captcha_triggers_handoff(self):
        c = HandoffController("t-captcha")
        d = c.evaluate(StepResult(3, False, observation_text="页面出现验证码，需要人工输入"), {"step": 3})
        self.assertEqual(d, Decision.PAUSE_FOR_HANDOFF)
        self.assertEqual(c.state, ControllerState.PAUSED)
        self.assertEqual(c.handoff_reason_counts(), {HandoffReason.CAPTCHA.value: 1})

    def test_consecutive_failures_trigger_handoff(self):
        c = HandoffController("t-fail", max_consecutive_failures=2)
        self.assertEqual(c.evaluate(StepResult(1, False, "失败1"), {"step": 1}), Decision.CONTINUE)
        self.assertEqual(c.evaluate(StepResult(2, False, "失败2"), {"step": 2}), Decision.PAUSE_FOR_HANDOFF)
        self.assertEqual(c.handoff_reason_counts(), {HandoffReason.CONSECUTIVE_FAILURE.value: 1})

    def test_low_confidence_and_unknown_state(self):
        c1 = HandoffController("t-conf")
        self.assertEqual(c1.evaluate(StepResult(1, False, "模糊结果", confidence=0.3), {"s": 1}), Decision.PAUSE_FOR_HANDOFF)
        self.assertEqual(c1.handoff_reason_counts(), {HandoffReason.LOW_CONFIDENCE.value: 1})
        c2 = HandoffController("t-unknown")
        self.assertEqual(c2.evaluate(StepResult(1, False, "连接中断", unknown_state=True), {"s": 1}), Decision.PAUSE_FOR_HANDOFF)
        self.assertEqual(c2.handoff_reason_counts(), {HandoffReason.UNKNOWN_STATE.value: 1})

    def test_paused_channel_blocks_new_actions(self):
        c = HandoffController("t-block")
        c.evaluate(StepResult(4, False, "需要登录"), {"step": 4})
        with self.assertRaises(HandoffBlockingError):
            c.log_before_action("op-5", 5, {"step": 5})
        with self.assertRaises(HandoffBlockingError):
            c.evaluate(StepResult(5, True), {"step": 5})
        with self.assertRaises(HandoffBlockingError):
            c.resume()

    def test_resume_from_snapshot_without_replay(self):
        c = HandoffController("t-resume")
        c.log_before_action("op-3", 3, {"url": "demo://built-in", "step": 3})
        c.evaluate(StepResult(3, False, "支付确认"), {"url": "demo://built-in", "step": 3})
        c.resolve_handoff("人工已完成支付")
        state = c.resume()
        self.assertEqual(state["resume_step_index"], 3)
        self.assertEqual(state["snapshot"]["step"], 3)
        self.assertEqual(state["replayed_actions"], 0)
        self.assertEqual(c.state, ControllerState.RUNNING)
        self.assertEqual(c.evaluate(StepResult(4, True), {"step": 4}), Decision.CONTINUE)

    def test_action_log_is_idempotent(self):
        c = HandoffController("t-idempotent")
        e1 = c.log_before_action("op-1", 1, {"step": 1})
        e2 = c.log_before_action("op-1", 1, {"step": 1})
        self.assertEqual(e1.event_id, e2.event_id)
        self.assertEqual(len(c.events()), 1)
        logged = [e for e in c.events() if e["kind"] == "action_logged"]
        self.assertEqual(len(logged), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
