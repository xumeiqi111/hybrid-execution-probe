"""执行层单元测试：统一路由、动作前写账本、op_id 幂等、暂停阻塞。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from executor.unified import Action, HybridExecutor
from handoff.controller import ControllerState, HandoffBlockingError, HandoffController


class StubAdapter:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[Action] = []

    def execute(self, action: Action) -> tuple[bool, str]:
        self.calls.append(action)
        if self.fail:
            return False, "stub failure"
        return True, "stub ok"


class HybridExecutorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.controller = HandoffController("exec-test")
        self.browser = StubAdapter()
        self.desktop = StubAdapter()
        self.hybrid = HybridExecutor(self.controller, browser=self.browser, desktop=self.desktop)

    def test_routes_by_surface(self) -> None:
        r1 = self.hybrid.execute(Action("b1", "browser", "fill", "#name", "demo"))
        r2 = self.hybrid.execute(Action("d1", "desktop", "type", "Notepad::文本编辑器", "demo"))
        self.assertTrue(r1.ok and r2.ok)
        self.assertEqual(len(self.browser.calls), 1)
        self.assertEqual(len(self.desktop.calls), 1)
        self.assertEqual(self.controller.state, ControllerState.RUNNING)

    def test_logs_before_action(self) -> None:
        self.hybrid.execute(Action("b1", "browser", "click", "#submit"))
        events = self.controller.events()
        self.assertEqual(events[0]["kind"], "action_logged")
        self.assertEqual(events[0]["op_id"], "b1")

    def test_duplicate_op_id_is_idempotent(self) -> None:
        r1 = self.hybrid.execute(Action("same-op", "browser", "click", "#submit"))
        r2 = self.hybrid.execute(Action("same-op", "browser", "click", "#submit"))
        self.assertTrue(r1.ok and r2.ok)
        self.assertEqual(len(self.browser.calls), 1)
        self.assertEqual(len(self.controller.events()), 1)

    def test_blocks_execution_during_handoff(self) -> None:
        self.controller.state = ControllerState.PAUSED
        with self.assertRaises(HandoffBlockingError):
            self.hybrid.execute(Action("b2", "browser", "click", "#submit"))
        self.assertEqual(len(self.browser.calls), 0)


if __name__ == "__main__":
    unittest.main()
