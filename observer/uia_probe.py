"""
uia_probe.py — 课题 5.2 观察层：桌面侧 Windows UI Automation（UIA）控件树采集探针

功能：
    通过 Windows UIA 读取目标窗口（默认当前前台窗口，或 --title 匹配）的控件树，
    压缩为与 dom_probe.py / ax_tree_probe.py 同构的紧凑界面描述 JSON，
    用于验证「桌面 + 浏览器」两端统一观察格式的可行性。

运行（Windows 10/11 / Python 3.10+）：
    pip install -r requirements.txt
    python observer/uia_probe.py                         # 采集当前前台窗口
    python observer/uia_probe.py --title "无标题 - Notepad"  # 按标题子串匹配窗口
    python observer/uia_probe.py --output results/uia_sample.json

说明：
    - 只读采集，不点击、不输入、不调用任何模型 API；
    - 用 Win32 EnumWindows 做窗口发现（避免 UIA 根枚举在复杂桌面上的 60s 超时），
      再用 ControlFromHandle 进入 UIA 控件树；
    - 为保护隐私，默认不把窗口标题写入输出文件（--include-title 才写）；
    - 控件树遍历设 max_nodes / max_depth 上限，避免大应用卡死。
"""

from __future__ import annotations

import argparse
import ctypes
import json
import sys
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any

import uiautomation as auto

_ENUM_WINDOWS_PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

INTERACTIVE_TYPES = {
    "ButtonControl", "EditControl", "ComboBoxControl", "CheckBoxControl",
    "RadioButtonControl", "ListItemControl", "MenuItemControl", "TabItemControl",
    "SliderControl", "HyperlinkControl", "TreeItemControl", "ScrollBarControl",
    "TextControl", "WindowControl", "ToolBarControl", "DocumentControl",
}


def enum_windows(title_substr: str) -> list[tuple[int, str]]:
    """用 Win32 EnumWindows 枚举可见顶层窗口，返回 (hwnd, title) 列表（毫秒级）。"""
    user32 = ctypes.windll.user32
    hits: list[tuple[int, str]] = []

    def _cb(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if not length:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        if title_substr.lower() in buf.value.lower():
            hits.append((int(hwnd), buf.value))
        return True

    user32.EnumWindows(_ENUM_WINDOWS_PROC(_cb), 0)
    return hits


def find_window(title_substr: str | None) -> Any:
    """返回目标窗口控件；title_substr 为空时用前台窗口。

    窗口发现走 Win32 EnumWindows + ControlFromHandle，避免直接遍历
    UIA 根控件树：在打开多个应用的桌面上 GetRootControl().GetChildren()
    可能触发单次 60s 的 UIA 超时，而 Win32 枚举通常 < 10 ms。
    """
    if not title_substr:
        hwnd = auto.GetForegroundWindow()
        if not hwnd:
            raise RuntimeError("未找到前台窗口，可改用 --title 指定窗口标题")
        win = auto.ControlFromHandle(hwnd)
        if win is None:
            raise RuntimeError("前台窗口无法转换为 UIA 控件，可改用 --title 指定窗口标题")
        return win
    hits = enum_windows(title_substr)
    if hits:
        # 多个匹配时优先标题最短者（如「无标题 - Notepad」优先于含长文件名的窗口）
        hwnd, _ = min(hits, key=lambda x: len(x[1]))
        win = auto.ControlFromHandle(hwnd)
        if win is not None:
            return win
        raise RuntimeError(f"窗口句柄 {hwnd} 无法转换为 UIA 控件")
    raise RuntimeError(f"未找到标题包含「{title_substr}」的可见窗口")


def compact_uia(ctrl: Any) -> dict[str, Any] | None:
    """把单个 UIA 控件压成紧凑描述；过滤屏幕外与无语义节点。"""
    try:
        if ctrl.IsOffscreen:
            return None
        ctype = ctrl.ControlTypeName
        name = (ctrl.Name or "").strip().replace("\r", " ").replace("\n", " ")[:120]
        aid = ctrl.AutomationId or ""
        enabled = ctrl.IsEnabled
        if ctype not in INTERACTIVE_TYPES:
            return None
        if not name and not aid:
            return None
        r = ctrl.BoundingRectangle
        # uiautomation.Rect 的 width/height 是方法（不是属性）
        w, h = r.width(), r.height()
        bbox = [round(r.left), round(r.top), round(w), round(h)] if w > 0 and h > 0 else None
        state: dict[str, Any] = {"enabled": enabled}
        try:
            state["focused"] = bool(ctrl.HasKeyboardFocus)
        except Exception:
            pass
        item: dict[str, Any] = {
            "role": ctype.replace("Control", "").lower(),
            "name": name,
        }
        if aid:
            item["automation_id"] = aid[:80]
        if bbox is not None:
            item["bbox"] = bbox
        item["state"] = state
        return item
    except Exception:
        return None


def probe(
    title_substr: str | None,
    include_title: bool,
    max_nodes: int = 300,
    max_depth: int = 12,
    exclude: tuple[str, ...] = (),
) -> dict[str, Any]:
    t0 = time.perf_counter()
    window = find_window(title_substr)
    window_title = window.Name or ""
    compact: list[dict[str, Any]] = []
    visited = 0
    filtered = 0
    # 广度优先遍历：避免深层空容器占满节点预算，先覆盖浅层可见控件
    queue: list[tuple[Any, int]] = [(window, 0)]
    while queue and visited < max_nodes:
        ctrl, depth = queue.pop(0)
        visited += 1
        item = compact_uia(ctrl)
        if item is not None:
            if exclude and any(k.lower() in item["name"].lower() for k in exclude):
                filtered += 1
            else:
                compact.append(item)
        if depth >= max_depth:
            continue
        try:
            queue.extend((child, depth + 1) for child in ctrl.GetChildren())
        except Exception:
            continue
    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    payload = json.dumps(compact, ensure_ascii=False, separators=(",", ":"))
    meta: dict[str, Any] = {
        "extractor": "uia-win-v1",
        "window_discovery": "win32-enum+control-from-handle" if title_substr else "foreground-handle",
        "elapsed_ms": elapsed_ms,
        "visited_nodes": visited,
        "compact_semantic_nodes": len(compact),
        "privacy_filtered_count": filtered,
        "json_chars": len(payload),
        "est_tokens_coarse": round(len(payload) / 3, 1),
        "max_nodes": max_nodes,
        "max_depth": max_depth,
        "note": "est_tokens_coarse 为粗略估算，仅用于 A/B 相对比较；默认不记录窗口标题以保护隐私",
    }
    if include_title:
        meta["window_title"] = window_title
    return {"meta": meta, "elements": compact}


def main() -> None:
    parser = argparse.ArgumentParser(description="5.2 观察层 Windows UIA 控件树采集探针")
    parser.add_argument("--title", default=None, help="目标窗口标题子串；不填则采集当前前台窗口")
    parser.add_argument("--include-title", action="store_true", help="输出中包含窗口标题（可能含隐私，谨慎使用）")
    parser.add_argument("--max-nodes", type=int, default=300, help="最大遍历节点数")
    parser.add_argument("--max-depth", type=int, default=12, help="最大遍历深度")
    parser.add_argument("--exclude", default="", help="按子串过滤控件名（逗号分隔），用于脱敏，如 --exclude '项目名,私人文件名'")
    parser.add_argument("--output", default=None, help="JSON 输出路径；不填则打印到标准输出")
    args = parser.parse_args()

    exclude = tuple(k.strip() for k in args.exclude.split(",") if k.strip())
    result = probe(args.title, args.include_title, args.max_nodes, args.max_depth, exclude)
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"[ok] 已写入 {out}；紧凑语义节点 {result['meta']['compact_semantic_nodes']} 个，"
              f"耗时 {result['meta']['elapsed_ms']} ms")
    else:
        print(text)


if __name__ == "__main__":
    main()
