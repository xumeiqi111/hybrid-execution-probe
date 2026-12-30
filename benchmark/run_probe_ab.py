"""
run_probe_ab.py — 课题 5.2 观察通道 A/B 对照实验（报名阶段最小可复现基准）

比较同一离线测试页上的四种观察通道：
    A. 全屏截图视觉（screenshot-only）
    B. DOM 语义结构化（dom-semantic）
    C. 浏览器 AXTree（ax-tree-cdp）
    D. DOM + AXTree 融合（dom+ax）

记录：采集延迟（不含浏览器启动）、输出体积、估算 token、语义节点数。
运行（Windows / Python 3.10+，在仓库根目录执行）：
    python benchmark/run_probe_ab.py --repeat 5

产出：
    results/ab_probe_metrics.json   # 每轮原始明细与汇总统计
    results/ab_probe_report.md      # 自动生成的对照报告（含口径与局限）

重要口径说明（诚实标注，不可当作真实模型 API 计费）：
    - est_tokens_coarse 对结构化文本按「字符数 / 3」估算，仅用于 A/B 相对比较；
    - 全屏截图的 token 按「512×512 分块 × 1000 token/块」的常见视觉模型粗略口径估算；
    - 本实验测量「观察层采集成本与输入体积」，不测模型决策准确率（需立项后接真实模型评测）。
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "observer"))
from dom_probe import DEMO_HTML, EXTRACT_JS, launch_browser  # noqa: E402
from ax_tree_probe import compact_ax_node  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

VIEWPORT = {"width": 1280, "height": 800}
TILE = 512
TOKENS_PER_TILE = 1000  # 视觉模型常见粗略口径，仅作相对比较


def measure(fn):
    t0 = time.perf_counter()
    result = fn()
    return result, round((time.perf_counter() - t0) * 1000, 3)


def screenshot_tokens(width: int, height: int) -> int:
    tiles = math.ceil(width / TILE) * math.ceil(height / TILE)
    return tiles * TOKENS_PER_TILE


def run(channel: str, repeat: int) -> dict[str, Any]:
    with sync_playwright() as p:
        t0 = time.perf_counter()
        browser = launch_browser(p, channel, True)
        page = browser.new_page(viewport=VIEWPORT)
        page.set_content(DEMO_HTML, wait_until="domcontentloaded")
        cdp = page.context.new_cdp_session(page)
        launch_ms = round((time.perf_counter() - t0) * 1000, 1)

        rounds: list[dict[str, Any]] = []
        for i in range(1, repeat + 1):
            # A：全屏截图视觉
            (png_bytes, w, h), a_ms = measure(lambda: (
                (lambda b: (len(b), VIEWPORT["width"], VIEWPORT["height"]))(page.screenshot(type="png"))
            ))
            a = {
                "channel": "A_screenshot_full",
                "latency_ms": a_ms,
                "payload_bytes": png_bytes,
                "json_chars": None,
                "semantic_nodes": None,
                "est_tokens_coarse": screenshot_tokens(w, h),
            }

            # B：DOM 语义结构化
            dom_nodes, b_ms = measure(lambda: page.evaluate(EXTRACT_JS))
            dom_compact = [e for e in dom_nodes if e["visible"] and e["role"] != "hidden"]
            b_payload = json.dumps(dom_compact, ensure_ascii=False, separators=(",", ":"))
            b = {
                "channel": "B_dom_semantic",
                "latency_ms": b_ms,
                "payload_bytes": None,
                "json_chars": len(b_payload),
                "semantic_nodes": len(dom_compact),
                "est_tokens_coarse": round(len(b_payload) / 3, 1),
            }

            # C：CDP AXTree
            raw_ax, c_ms = measure(lambda: cdp.send("Accessibility.getFullAXTree"))
            ax_compact = [c for n in raw_ax.get("nodes", []) if (c := compact_ax_node(n)) is not None]
            c_payload = json.dumps(ax_compact, ensure_ascii=False, separators=(",", ":"))
            c = {
                "channel": "C_ax_tree_cdp",
                "latency_ms": c_ms,
                "payload_bytes": None,
                "json_chars": len(c_payload),
                "semantic_nodes": len(ax_compact),
                "est_tokens_coarse": round(len(c_payload) / 3, 1),
            }

            # D：DOM + AXTree 融合（按 role+name 去重，保留 DOM 的 bbox 与路径）
            def fuse() -> list[dict[str, Any]]:
                seen = {(e.get("role"), e.get("name")) for e in dom_compact}
                return dom_compact + [n for n in ax_compact if (n.get("role"), n.get("name")) not in seen]

            fused, d_ms = measure(fuse)
            d_payload = json.dumps(fused, ensure_ascii=False, separators=(",", ":"))
            d = {
                "channel": "D_dom_plus_ax",
                "latency_ms": d_ms,
                "payload_bytes": None,
                "json_chars": len(d_payload),
                "semantic_nodes": len(fused),
                "est_tokens_coarse": round(len(d_payload) / 3, 1),
            }
            rounds.append({"round": i, "results": [a, b, c, d]})
        browser.close()

    # 汇总
    channels = ["A_screenshot_full", "B_dom_semantic", "C_ax_tree_cdp", "D_dom_plus_ax"]
    summary = {}
    for ch in channels:
        vals = [r["results"][i] for r in rounds for i in range(4) if r["results"][i]["channel"] == ch]
        summary[ch] = {
            "latency_ms_mean": round(statistics.mean(v["latency_ms"] for v in vals), 2),
            "latency_ms_median": round(statistics.median(v["latency_ms"] for v in vals), 2),
            "est_tokens_coarse_mean": round(statistics.mean(v["est_tokens_coarse"] for v in vals), 1),
            "semantic_nodes_mean": round(statistics.mean(v["semantic_nodes"] for v in vals), 1)
            if vals[0]["semantic_nodes"] is not None else None,
            "json_chars_mean": round(statistics.mean(v["json_chars"] for v in vals), 1)
            if vals[0]["json_chars"] is not None else None,
            "payload_bytes_mean": round(statistics.mean(v["payload_bytes"] for v in vals), 1)
            if vals[0]["payload_bytes"] is not None else None,
        }

    return {
        "meta": {
            "experiment": "5.2 observation-channel A/B/C/D",
            "generated_at": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds"),
            "browser_channel": channel,
            "viewport": VIEWPORT,
            "repeat": repeat,
            "browser_launch_ms": launch_ms,
            "token_estimation_note": (
                "结构化文本按 JSON 字符数/3 估算；全屏截图按 512x512 分块 x 1000 token/块估算。"
                "两者均为粗略估算，仅用于相对比较，不代表真实模型 API 计数。"
            ),
            "scope": "仅测观察层采集延迟与输入体积；不含模型决策、动作执行与真实准确率评测。",
        },
        "summary": summary,
        "rounds": rounds,
    }


def write_report(data: dict[str, Any], path: Path) -> None:
    s = data["summary"]
    m = data["meta"]
    a_tok = s["A_screenshot_full"]["est_tokens_coarse_mean"]
    rows = []
    for ch, label in [
        ("A_screenshot_full", "A 全屏截图视觉"),
        ("B_dom_semantic", "B DOM 语义"),
        ("C_ax_tree_cdp", "C AXTree(CDP)"),
        ("D_dom_plus_ax", "D DOM+AXTree 融合"),
    ]:
        v = s[ch]
        ratio = f"{a_tok / v['est_tokens_coarse_mean']:.1f}×" if v["est_tokens_coarse_mean"] else "—"
        lat = f"{v['latency_ms_mean']:.3f}" if v["latency_ms_mean"] > 0 else "<0.001（纯内存去重）"
        rows.append(
            f"| {label} | {lat} | {v['est_tokens_coarse_mean']} | "
            f"{ratio} | {v['semantic_nodes_mean'] if v['semantic_nodes_mean'] is not None else '—'} |"
        )
    text = f"""# 观察通道对照实验报告（自动生成）

- 生成时间：{m['generated_at']}
- 环境：Windows 11 / Playwright `{m['browser_channel']}` / 视口 {m['viewport']['width']}×{m['viewport']['height']}
- 每通道重复 {m['repeat']} 轮，下表取均值；浏览器启动耗时 {m['browser_launch_ms']} ms 单独记录，不计入单轮延迟。

| 通道 | 采集延迟均值 (ms) | 估算 token 均值 | 相对 A 的 token 节省 | 语义节点均值 |
|---|---:|---:|---:|---:|
{chr(10).join(rows)}

## 口径与局限（必须连同数据一起阅读）

1. {m['token_estimation_note']}
2. {m['scope']}
3. 测试页为内置离线表单页（模拟「网页填表」的浏览器侧），不含桌面应用与跨端链路；
4. 本实验支持「结构化信息比全屏截图显著更省 token」这一设计假设，但**不能据此推断真实任务准确率**，准确率需立项后接入模型与 10–20 个跨端任务评测。

## 复现命令

```
pip install -r requirements.txt
python benchmark/run_probe_ab.py --repeat {m['repeat']}
```
"""
    path.write_text(text, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="5.2 观察通道 A/B 对照实验")
    parser.add_argument("--repeat", type=int, default=5, help="每通道重复轮数，默认 5")
    parser.add_argument("--channel", default="msedge", help="浏览器通道，默认 msedge")
    args = parser.parse_args()

    data = run(args.channel, args.repeat)
    out_dir = ROOT / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "ab_probe_metrics.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    write_report(data, out_dir / "ab_probe_report.md")
    print("[ok] 已写入 results/ab_probe_metrics.json 与 results/ab_probe_report.md")
    for ch, v in data["summary"].items():
        print(f"  {ch:20s} latency={v['latency_ms_mean']:6.2f}ms  est_tokens={v['est_tokens_coarse_mean']:7.1f}")


if __name__ == "__main__":
    main()
