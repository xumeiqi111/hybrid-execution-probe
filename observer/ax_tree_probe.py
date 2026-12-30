"""
ax_tree_probe.py — 课题 5.2 观察层：浏览器无障碍树（AXTree）采集探针

功能：
    通过 Playwright 的 CDP 会话调用 Accessibility.getFullAXTree，
    把浏览器无障碍树压缩为统一的紧凑界面描述 JSON（与 dom_probe.py 同构），
    用于与 DOM 语义、纯截图视觉做 A/B 对照。

运行（Windows / Python 3.10+，在仓库根目录执行）：
    pip install -r requirements.txt
    python observer/ax_tree_probe.py
    python observer/ax_tree_probe.py --url https://example.com --output results/ax_tree_sample.json

说明：
    - 仅采集可访问性树，不执行任何动作、不调用任何模型 API；
    - est_tokens_coarse 为粗略估算（字符数 / 3），只用于 A/B 相对比较；
    - CDP 返回未必包含每个节点的 layout/bbox，缺失时记 null，不臆造坐标。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

# 复用 dom_probe 的内置离线测试页与浏览器启动逻辑，保证 A/B 同页同条件
sys.path.insert(0, str(Path(__file__).resolve().parent))
from dom_probe import DEMO_HTML, launch_browser  # noqa: E402

INTERACTIVE_ROLES = {
    "button", "link", "textbox", "combobox", "checkbox", "radio",
    "menuitem", "tab", "slider", "spinbutton", "switch", "searchbox",
    "listbox", "treeitem", "heading",
}


def compact_ax_node(node: dict[str, Any]) -> dict[str, Any] | None:
    """把单个 CDP AXNode 压成紧凑描述；过滤 ignored 与非可交互/无语义节点。"""
    if node.get("ignored"):
        return None
    role = (node.get("role") or {}).get("value") or ""
    name = (node.get("name") or {}).get("value") or ""
    value = (node.get("value") or {}).get("value") or ""
    props = {p["name"]: p.get("value", {}).get("value") for p in node.get("properties", [])}
    state = {
        "checked": props.get("checked"),
        "required": props.get("required"),
        "focusable": props.get("focusable"),
        "disabled": props.get("disabled"),
    }
    state = {k: v for k, v in state.items() if v is not None}

    # 保留「可交互角色」或「带名称且有状态的节点」，跳过纯容器
    if role not in INTERACTIVE_ROLES and not state:
        return None
    if not name and not value and not state:
        return None

    bbox = None
    layout = node.get("layout") or {}
    rect = layout.get("bounds") or layout.get("model") or {}
    if all(k in rect for k in ("x", "y", "width", "height")):
        bbox = [round(rect["x"]), round(rect["y"]), round(rect["width"]), round(rect["height"])]

    return {
        "role": role,
        "name": str(name)[:120],
        **({"value": str(value)[:120]} if value else {}),
        **({"bbox": bbox} if bbox is not None else {}),
        **({"state": state} if state else {}),
        **({"backend_dom_node_id": node["backendDOMNodeId"]} if "backendDOMNodeId" in node else {}),
    }


def probe(url: str | None, channel: str, headless: bool) -> dict[str, Any]:
    t0 = time.perf_counter()
    with sync_playwright() as p:
        browser = launch_browser(p, channel, headless)
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        target = url if url else "demo://built-in"
        if url:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
        else:
            page.set_content(DEMO_HTML, wait_until="domcontentloaded")
        cdp = page.context.new_cdp_session(page)
        raw = cdp.send("Accessibility.getFullAXTree")
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        browser.close()

    all_nodes = raw.get("nodes", [])
    compact = [c for n in all_nodes if (c := compact_ax_node(n)) is not None]
    payload = json.dumps(compact, ensure_ascii=False, separators=(",", ":"))
    return {
        "meta": {
            "target": target,
            "channel": channel,
            "extractor": "ax-tree-cdp-v0",
            "elapsed_ms_including_launch": elapsed_ms,
            "raw_ax_nodes": len(all_nodes),
            "compact_semantic_nodes": len(compact),
            "json_chars": len(payload),
            "est_tokens_coarse": round(len(payload) / 3, 1),
            "note": "est_tokens_coarse 为粗略估算，仅用于 A/B 相对比较；CDP layout 缺失时 bbox 为 null",
        },
        "elements": compact,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="5.2 观察层 CDP AXTree 采集探针")
    parser.add_argument("--url", default=None, help="目标网页 URL；不填则使用内置离线测试页")
    parser.add_argument("--channel", default="msedge", help="浏览器通道，默认 msedge")
    parser.add_argument("--headed", action="store_false", dest="headless", help="显示浏览器窗口")
    parser.add_argument("--output", default=None, help="JSON 输出路径；不填则打印到标准输出")
    args = parser.parse_args()

    result = probe(args.url, args.channel, args.headless)
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"[ok] 已写入 {out}；紧凑语义节点 {result['meta']['compact_semantic_nodes']} 个，"
              f"耗时 {result['meta']['elapsed_ms_including_launch']} ms")
    else:
        print(text)


if __name__ == "__main__":
    main()
