"""
unified.py — 课题 5.2 执行层：浏览器 + 桌面统一动作接口（最小可运行原型）

设计目标：
    用同一套 Action(op_id, surface, kind, target, value) 描述两端动作，
    由 HybridExecutor 统一路由，并在每个动作执行前写入 HandoffController 的事件账本，
    验证「观察 → 决策 → 执行 → 接管」闭环中执行层与接管层的衔接。

当前范围（报名阶段可验证）：
    - 浏览器侧：基于 Playwright Page，支持 fill / select / check / click / wait_for_text
    - 桌面侧：基于 Win32 窗口发现 + UIA 控件定位，支持 click / type / wait_for_window_title
    - 不含模型决策：动作序列由离线演示脚本给定，不调用任何外部模型 API

安全边界：
    - 仅作用于脚本自己启动的离线测试页与临时记事本窗口，不操作真实用户账号/支付/登录界面；
    - 所有动作先写 op_id 日志，同一 op_id 幂等；暂停期间拒绝执行新动作。
"""

from __future__ import annotations

import ctypes
import json
import time
from dataclasses import dataclass
from typing import Any

from handoff.controller import Decision, HandoffController, StepResult

try:
    from observer import uia_probe
except ImportError:  # 允许直接以 python executor/unified.py 方式调试
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from observer import uia_probe


@dataclass(frozen=True)
class Action:
    op_id: str
    surface: str          # "browser" | "desktop"
    kind: str             # fill | select | check | click | type | wait_for_text | wait_for_window_title
    target: str           # 浏览器 CSS 选择器；桌面侧为窗口标题子串（可用 "::" 追加控件名子串）
    value: str = ""


@dataclass
class ActionResult:
    op_id: str
    ok: bool
    elapsed_ms: float
    detail: str = ""
    decision: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "op_id": self.op_id,
            "ok": self.ok,
            "elapsed_ms": self.elapsed_ms,
            "detail": self.detail[:200],
            "decision": self.decision,
        }


class BrowserExecutor:
    """浏览器侧适配器：直接驱动已创建的 Playwright Page。"""

    def __init__(self, page: Any) -> None:
        self.page = page

    def execute(self, action: Action) -> tuple[bool, str]:
        loc = self.page.locator(action.target)
        if action.kind == "fill":
            loc.fill(action.value)
            return True, f"browser.fill({action.target}) ok"
        if action.kind == "select":
            loc.select_option(action.value)
            return True, f"browser.select({action.target}={action.value}) ok"
        if action.kind == "check":
            loc.check()
            return True, f"browser.check({action.target}) ok"
        if action.kind == "click":
            loc.click()
            return True, f"browser.click({action.target}) ok"
        if action.kind == "wait_for_text":
            expect = action.value
            self.page.wait_for_function(
                """([sel, text]) => {
                    const el = document.querySelector(sel);
                    return el && !el.hidden && el.innerText.includes(text);
                }""",
                arg=[action.target, expect],
                timeout=5000,
            )
            return True, f"browser.wait_for_text({action.target} contains {expect}) ok"
        raise ValueError(f"不支持的浏览器动作: {action.kind}")


class DesktopExecutor:
    """桌面侧适配器：Win32 窗口发现 + UIA 控件定位 + 点击/输入。"""

    def __init__(self, max_nodes: int = 300, max_depth: int = 12) -> None:
        self.max_nodes = max_nodes
        self.max_depth = max_depth

    @staticmethod
    def _activate(hwnd: int) -> None:
        user32 = ctypes.windll.user32
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)

    def find_control(self, title_substr: str, name_substr: str = "") -> Any:
        hits = uia_probe.enum_windows(title_substr)
        if not hits:
            raise RuntimeError(f"未找到窗口: {title_substr}")
        hwnd, title = min(hits, key=lambda x: len(x[1]))
        self._activate(hwnd)
        import uiautomation as auto

        win = auto.ControlFromHandle(hwnd)
        if win is None:
            raise RuntimeError(f"窗口无法转换为 UIA 控件: {title}")

        # 返回 (匹配优先级, 控件)；精确名匹配优先于子串匹配
        q: list[tuple[Any, int]] = [(win, 0)]
        visited = 0
        best: tuple[int, Any] | None = None
        while q and visited < self.max_nodes:
            ctrl, depth = q.pop(0)
            visited += 1
            if name_substr:
                try:
                    name = ctrl.Name or ""
                    aid = ctrl.AutomationId or ""
                    if name_substr.lower() in name.lower() or name_substr.lower() in aid.lower():
                        score = 0 if name.strip().lower() == name_substr.lower() else 1
                        if best is None or score < best[0]:
                            best = (score, ctrl)
                except Exception:
                    pass
            if depth >= self.max_depth:
                continue
            try:
                q.extend((child, depth + 1) for child in ctrl.GetChildren())
            except Exception:
                continue
        if best is not None:
            return best[1]
        if not name_substr:
            return win
        raise RuntimeError(f"在窗口「{title}」中未找到控件: {name_substr}")

    def execute(self, action: Action) -> tuple[bool, str]:
        import uiautomation as auto

        if action.kind == "wait_for_window_title":
            hits = uia_probe.enum_windows(action.value)
            if hits:
                return True, f"desktop.wait_for_window_title({action.value}) ok"
            return False, f"未找到标题含「{action.value}」的窗口"

        parts = action.target.split("::", 1)
        title_substr = parts[0]
        name_substr = parts[1] if len(parts) > 1 else ""
        ctrl = self.find_control(title_substr, name_substr)
        if action.kind == "click":
            ctrl.Click()
            return True, f"desktop.click({action.target}) ok"
        if action.kind == "type":
            ctrl.SetFocus()
            time.sleep(0.1)
            auto.SendKeys(action.value)
            return True, f"desktop.type({action.target}, len={len(action.value)}) ok"
        raise ValueError(f"不支持的桌面动作: {action.kind}")


class HybridExecutor:
    """统一入口：动作前写账本 → 路由执行 → 评估是否触发人工接管。"""

    def __init__(
        self,
        controller: HandoffController,
        browser: BrowserExecutor | None = None,
        desktop: DesktopExecutor | None = None,
    ) -> None:
        self.controller = controller
        self.browser = browser
        self.desktop = desktop
        self._step = 0
        self._results_by_op: dict[str, ActionResult] = {}

    def execute(self, action: Action, snapshot: dict[str, Any] | None = None) -> ActionResult:
        # 与事件账本一致的 op_id 幂等：同一动作不重复下发到真实界面
        if action.op_id in self._results_by_op:
            return self._results_by_op[action.op_id]
        snap = snapshot or {}
        self.controller.log_before_action(action.op_id, self._step, snap)
        adapter = self.browser if action.surface == "browser" else self.desktop
        if adapter is None:
            raise RuntimeError(f"未配置 {action.surface} 适配器")
        t0 = time.perf_counter()
        try:
            ok, detail = adapter.execute(action)
        except Exception as exc:
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        decision = self.controller.evaluate(
            StepResult(
                step_index=self._step,
                succeeded=ok,
                observation_text=detail,
                confidence=1.0 if ok else 0.3,
            ),
            snap,
        )
        self._step += 1
        result = ActionResult(
            op_id=action.op_id,
            ok=ok,
            elapsed_ms=elapsed_ms,
            detail=detail,
            decision=decision.value,
        )
        self._results_by_op[action.op_id] = result
        return result
