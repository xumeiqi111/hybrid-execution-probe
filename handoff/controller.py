"""
controller.py — 课题 5.2 人工接管最小状态机（报名阶段可验证原型）

设计对齐 Linger 公开架构文档中提到的三条工程原则：
    1. 输入/动作执行前先写事件日志（append-only ledger），保证可追溯；
    2. 未知结果或需要人工介入时阻塞通道，暂停而非崩溃重试；
    3. 人工确认后从保存的状态快照继续，不重放已执行动作；同一 op_id 幂等。

本模块为纯逻辑层，不依赖浏览器、GUI 或模型 API，可用标准库独立测试。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class HandoffReason(str, Enum):
    LOGIN = "login"
    CAPTCHA = "captcha"
    PAYMENT = "payment"
    CONSECUTIVE_FAILURE = "consecutive_failure"
    LOW_CONFIDENCE = "low_confidence"
    UNKNOWN_STATE = "unknown_state"


class Decision(str, Enum):
    CONTINUE = "continue"
    PAUSE_FOR_HANDOFF = "pause_for_handoff"
    ABORT = "abort"


class ControllerState(str, Enum):
    RUNNING = "running"
    PAUSED = "paused"                 # 等待人工处理
    AWAITING_RESUME = "awaiting_resume"  # 人工已确认，等待显式恢复
    DONE = "done"


class HandoffBlockingError(RuntimeError):
    """接管未解除时试图继续执行动作，抛出此异常。"""


@dataclass
class StepResult:
    step_index: int
    succeeded: bool
    observation_text: str = ""
    action_type: str = ""
    confidence: float = 1.0
    unknown_state: bool = False


@dataclass
class Event:
    event_id: str
    op_id: str
    task_id: str
    step_index: int
    kind: str
    reason: str | None = None
    snapshot: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "op_id": self.op_id,
            "task_id": self.task_id,
            "step_index": self.step_index,
            "kind": self.kind,
            "reason": self.reason,
            "snapshot": self.snapshot,
        }


def snapshot_hash(snapshot: dict[str, Any]) -> str:
    raw = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


class HandoffController:
    """单任务的人工接管状态机与事件账本。"""

    def __init__(
        self,
        task_id: str,
        max_consecutive_failures: int = 2,
        low_confidence_threshold: float = 0.6,
        sensitive_keywords: tuple[str, ...] = ("登录", "验证码", "支付", "密码", "付款", "captcha", "login", "payment"),
    ) -> None:
        self.task_id = task_id
        self.max_consecutive_failures = max_consecutive_failures
        self.low_confidence_threshold = low_confidence_threshold
        self.sensitive_keywords = sensitive_keywords
        self.state = ControllerState.RUNNING
        self._events: list[Event] = []
        self._seen_op_ids: dict[str, Event] = {}
        self._consecutive_failures = 0
        self._paused_snapshot: dict[str, Any] | None = None
        self._paused_step: int | None = None
        self._paused_reason: HandoffReason | None = None

    def _append(self, event: Event) -> Event:
        self._events.append(event)
        return event

    def _next_event_id(self) -> str:
        return f"{self.task_id}-e{len(self._events) + 1:04d}"

    def events(self) -> list[dict[str, Any]]:
        return [e.to_dict() for e in self._events]

    def handoff_reason_counts(self) -> dict[str, int]:
        """对应 5.2 指标中的「接管原因分布」。"""
        counts: dict[str, int] = {}
        for e in self._events:
            if e.kind == "handoff_requested" and e.reason:
                counts[e.reason] = counts.get(e.reason, 0) + 1
        return counts

    def log_before_action(self, op_id: str, step_index: int, snapshot: dict[str, Any]) -> Event:
        """动作执行前先写日志；同一 op_id 幂等，暂停期间禁止新动作。"""
        if self.state in (ControllerState.PAUSED, ControllerState.AWAITING_RESUME):
            raise HandoffBlockingError("人工接管尚未恢复，禁止执行新动作")
        if self.state == ControllerState.DONE:
            raise HandoffBlockingError("任务已结束，不能再写入动作")
        if op_id in self._seen_op_ids:
            return self._seen_op_ids[op_id]
        event = self._append(Event(
            event_id=self._next_event_id(),
            op_id=op_id,
            task_id=self.task_id,
            step_index=step_index,
            kind="action_logged",
            snapshot={"hash": snapshot_hash(snapshot), "state": snapshot},
        ))
        self._seen_op_ids[op_id] = event
        return event

    def _detect_reason(self, result: StepResult) -> HandoffReason | None:
        obs = result.observation_text.lower()
        for kw in self.sensitive_keywords:
            if kw.lower() in obs:
                if kw in ("验证码", "captcha"):
                    return HandoffReason.CAPTCHA
                if kw in ("登录", "login", "密码"):
                    return HandoffReason.LOGIN
                return HandoffReason.PAYMENT
        if result.unknown_state:
            return HandoffReason.UNKNOWN_STATE
        if result.confidence < self.low_confidence_threshold:
            return HandoffReason.LOW_CONFIDENCE
        if self._consecutive_failures >= self.max_consecutive_failures:
            return HandoffReason.CONSECUTIVE_FAILURE
        return None

    def evaluate(self, result: StepResult, snapshot: dict[str, Any]) -> Decision:
        """根据单步结果决定继续或暂停交人。"""
        if self.state in (ControllerState.PAUSED, ControllerState.AWAITING_RESUME):
            raise HandoffBlockingError("人工接管尚未恢复，不能评估新步骤")
        if self.state == ControllerState.DONE:
            return Decision.ABORT

        if result.succeeded:
            self._consecutive_failures = 0
            return Decision.CONTINUE

        self._consecutive_failures += 1
        reason = self._detect_reason(result)
        if reason is None:
            return Decision.CONTINUE

        self.state = ControllerState.PAUSED
        self._paused_step = result.step_index
        self._paused_snapshot = dict(snapshot)
        self._paused_reason = reason
        self._append(Event(
            event_id=self._next_event_id(),
            op_id=f"handoff@{result.step_index}",
            task_id=self.task_id,
            step_index=result.step_index,
            kind="handoff_requested",
            reason=reason.value,
            snapshot={"hash": snapshot_hash(snapshot), "state": snapshot},
        ))
        return Decision.PAUSE_FOR_HANDOFF

    def resolve_handoff(self, human_note: str = "") -> Event:
        """人工处理完毕后确认，记录接管解除事件；不自动重放任何动作。"""
        if self.state != ControllerState.PAUSED:
            raise HandoffBlockingError("当前不在暂停状态，无需解除接管")
        self.state = ControllerState.AWAITING_RESUME
        return self._append(Event(
            event_id=self._next_event_id(),
            op_id=f"resolve@{self._paused_step}",
            task_id=self.task_id,
            step_index=self._paused_step or 0,
            kind="handoff_resolved",
            reason=self._paused_reason.value if self._paused_reason else None,
            snapshot={"human_note": human_note[:200], "hash": snapshot_hash(self._paused_snapshot or {})},
        ))

    def resume(self) -> dict[str, Any]:
        """从接管点恢复，返回原 step_index 与快照，不重放已执行动作。"""
        if self.state != ControllerState.AWAITING_RESUME:
            raise HandoffBlockingError("必须先调用 resolve_handoff（人工确认）再恢复")
        self.state = ControllerState.RUNNING
        self._consecutive_failures = 0
        return {
            "task_id": self.task_id,
            "resume_step_index": self._paused_step,
            "snapshot": dict(self._paused_snapshot or {}),
            "replayed_actions": 0,
        }

    def mark_done(self) -> None:
        self.state = ControllerState.DONE
