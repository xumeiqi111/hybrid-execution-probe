"""
dom_probe.py — 课题 5.2 观察层最小可复现探针（报名阶段前期调研）

功能：
    用 Playwright 驱动本机 Edge（无需下载 Chromium），读取页面的结构化界面信息，
    输出紧凑 JSON，并统计耗时、元素数与估算 token 数，作为后续 A/B 评测的基线。

运行（Windows / Python 3.10+）：
    pip install playwright
    python observer/dom_probe.py                      # 使用内置离线测试页
    python observer/dom_probe.py --url https://example.com
    python observer/dom_probe.py --output results/probe_sample.json

说明：
    当前版本提取 DOM 语义与可交互元素，作为结构化界面信息的第一版近似；
    正式的浏览器无障碍树（AXTree）接入留待立项后通过 CDP Accessibility.getFullAXTree 实现。
    桌面侧 Windows UIA 采集同样留待立项后实现。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

# 内置离线测试页：模拟「网页填表 → 提交」的最小跨端任务中的浏览器侧
DEMO_HTML = """<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>5.2 观察层测试页</title></head>
<body>
  <h1>报名信息登记</h1>
  <form id="reg-form">
    <label for="name">姓名</label>
    <input id="name" name="name" type="text" placeholder="请输入姓名" required>
    <label for="email">邮箱</label>
    <input id="email" name="email" type="email" placeholder="name@example.com">
    <label for="track">意向方向</label>
    <select id="track" name="track">
      <option value="5.2">5.2 桌面与浏览器混合执行</option>
      <option value="5.1">5.1 事件驱动 Personal Agent</option>
    </select>
    <label><input id="agree" type="checkbox"> 我已阅读并同意提交规则</label>
    <button id="submit" type="submit">提交登记</button>
    <button id="cancel" type="button" aria-label="取消并返回">取消</button>
  </form>
  <a href="#help" role="link" aria-label="查看帮助文档">帮助</a>
  <div id="notice" role="status" hidden>提交成功</div>
</body>
</html>"""

# 在页面内执行的 DOM 结构化提取脚本
EXTRACT_JS = r"""() => {
  const INTERACTIVE = 'a[href], button, input, select, textarea, summary, [role], [tabindex], [contenteditable="true"]';
  const nodes = Array.from(document.querySelectorAll(INTERACTIVE));
  const visible = (el) => {
    const s = getComputedStyle(el);
    if (s.display === 'none' || s.visibility === 'hidden' || s.opacity === '0') return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const textOf = (el) => (el.innerText || el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 120);
  const simplePath = (el) => {
    const parts = [];
    let cur = el;
    while (cur && cur.nodeType === 1 && parts.length < 6) {
      let seg = cur.tagName.toLowerCase();
      if (cur.id) { parts.unshift(seg + '#' + cur.id); break; }
      const same = cur.parentElement
        ? Array.from(cur.parentElement.children).filter(c => c.tagName === cur.tagName).indexOf(cur)
        : 0;
      if (same > 0) seg += ':' + (same + 1);
      parts.unshift(seg);
      cur = cur.parentElement;
    }
    return parts.join('/');
  };
  return nodes.map(el => {
    const explicitRole = el.getAttribute('role');
    let role = explicitRole;
    if (!role) {
      const tag = el.tagName.toLowerCase();
      if (tag === 'a') role = 'link';
      else if (tag === 'button' || tag === 'summary') role = 'button';
      else if (tag === 'select') role = 'combobox';
      else if (tag === 'textarea') role = 'textbox';
      else if (tag === 'input') {
        const t = (el.getAttribute('type') || 'text').toLowerCase();
        role = t === 'checkbox' ? 'checkbox' : t === 'radio' ? 'radio' :
               t === 'submit' ? 'button' : t === 'hidden' ? 'hidden' : 'textbox';
      }
    }
    const name = el.getAttribute('aria-label')
      || el.getAttribute('title')
      || el.getAttribute('placeholder')
      || (el.labels && el.labels.length ? textOf(el.labels[0]) : '')
      || textOf(el)
      || el.getAttribute('name')
      || '';
    const r = el.getBoundingClientRect();
    return {
      tag: el.tagName.toLowerCase(),
      role,
      name: name.slice(0, 120),
      type: el.getAttribute('type') || '',
      id: el.id || '',
      visible: visible(el),
      enabled: !el.disabled,
      required: !!el.required,
      bbox: [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)],
      path: simplePath(el)
    };
  });
}"""


def launch_browser(playwright: Any, channel: str, headless: bool) -> Any:
    """优先用本机已装浏览器（如 msedge），失败时回退到 Playwright 自带 Chromium。"""
    try:
        return playwright.chromium.launch(channel=channel, headless=headless)
    except Exception as exc:
        if channel == "chromium":
            raise
        print(f"[warn] 启动 {channel} 失败（{exc}），回退 chromium；若未安装请运行 playwright install chromium", file=sys.stderr)
        return playwright.chromium.launch(headless=headless)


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
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        elements = page.evaluate(EXTRACT_JS)
        browser.close()

    compact = [e for e in elements if e["visible"] and e["role"] != "hidden"]
    payload = json.dumps(compact, ensure_ascii=False, separators=(",", ":"))
    return {
        "meta": {
            "target": target,
            "channel": channel,
            "extractor": "dom-semantic-v0",
            "elapsed_ms_including_launch": elapsed_ms,
            "raw_nodes": len(elements),
            "visible_interactive_nodes": len(compact),
            "json_chars": len(payload),
            "est_tokens_coarse": round(len(payload) / 3, 1),
            "note": "est_tokens_coarse 为粗略估算，仅用于 A/B 相对比较；AXTree/UIA 与局部视觉留待立项后接入",
        },
        "elements": compact,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="5.2 观察层 DOM 结构化信息采集探针")
    parser.add_argument("--url", default=None, help="目标网页 URL；不填则使用内置离线测试页")
    parser.add_argument("--channel", default="msedge", help="浏览器通道，默认 msedge（使用本机 Edge）")
    parser.add_argument("--headless", action="store_true", default=True, help="无头模式（默认开启）")
    parser.add_argument("--headed", action="store_false", dest="headless", help="显示浏览器窗口")
    parser.add_argument("--output", default=None, help="JSON 输出路径；不填则打印到标准输出")
    args = parser.parse_args()

    result = probe(args.url, args.channel, args.headless)
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"[ok] 已写入 {out}；可见可交互节点 {result['meta']['visible_interactive_nodes']} 个，"
              f"耗时 {result['meta']['elapsed_ms_including_launch']} ms")
    else:
        print(text)


if __name__ == "__main__":
    main()
