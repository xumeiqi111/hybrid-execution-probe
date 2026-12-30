"""
end_to_end_demo.py — 课题 5.2「观察 → 决策 → 执行 → 接管」最小闭环真实演示

跨端任务（全离线，无真实账号/网络请求）：
    1. 浏览器侧：在内置离线登记页填写姓名/邮箱、勾选同意、提交，等待「提交成功」状态；
    2. 桌面侧：打开全新空白记事本，把提交结果写入文本编辑器，通过窗口标题回读验证；
    3. 全过程每个动作先写 op_id 事件账本（HandoffController），再路由到统一动作接口执行。

运行：
    python demo/end_to_end_demo.py

输出：
    results/end_to_end_demo.json

说明：
    - 浏览器页使用 observer/dom_probe.py 的 DEMO_HTML，并注入本地 submit 处理器以避免表单刷新；
    - 桌面侧只操作本脚本自己启动的记事本进程，脚本结束即关闭；
    - 不调用任何模型 API，动作序列预先给定，仅用于验证执行层与接管层的工程闭环。
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from executor.unified import Action, BrowserExecutor, DesktopExecutor, HybridExecutor
from handoff.controller import HandoffController
from observer import uia_probe
from observer.dom_probe import DEMO_HTML, EXTRACT_JS, launch_browser
from playwright.sync_api import sync_playwright

DEMO_TOKEN = "AIHT2027-DEMO-OK"


def main() -> None:
    report: dict = {
        "task_id": "e2e-hybrid-demo-001",
        "environment": "Windows 11 / Python 3.10+ / Edge / Notepad",
        "actions": [],
        "events": [],
        "browser_observation": {},
        "desktop_observation": {},
    }
    controller = HandoffController(task_id=report["task_id"])
    notepad: subprocess.Popen | None = None

    try:
        with sync_playwright() as p:
            browser = launch_browser(p, "msedge", True)
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page.set_content(DEMO_HTML, wait_until="domcontentloaded")
            # 本地离线测试页注入提交处理器，避免表单默认刷新
            page.evaluate("""() => {
                document.getElementById('reg-form').addEventListener('submit', e => {
                    e.preventDefault();
                    const n = document.getElementById('notice');
                    n.hidden = false;
                    n.textContent = '提交成功 ' + document.getElementById('name').value;
                });
            }""")
            nodes = page.evaluate(EXTRACT_JS)
            report["browser_observation"] = {
                "raw_nodes": len(nodes),
                "visible_interactive_nodes": sum(1 for n in nodes if n["visible"] and n["role"] != "hidden"),
            }
            hybrid = HybridExecutor(controller, browser=BrowserExecutor(page), desktop=DesktopExecutor())
            browser_actions = [
                Action("op-b1", "browser", "fill", "#name", DEMO_TOKEN),
                Action("op-b2", "browser", "fill", "#email", "demo@example.com"),
                Action("op-b3", "browser", "check", "#agree"),
                Action("op-b4", "browser", "click", "#submit"),
                Action("op-b5", "browser", "wait_for_text", "#notice", "提交成功"),
            ]
            for action in browser_actions:
                res = hybrid.execute(action, {"surface": "browser", "step": action.op_id})
                report["actions"].append(res.to_dict())
                print(f"[browser] {res.op_id} ok={res.ok} {res.elapsed_ms}ms {res.detail}")
            browser.close()

        # 桌面侧：启动全新空白记事本，输入合成标记并从窗口标题回读
        notepad = subprocess.Popen(["notepad.exe"])
        for _ in range(30):
            hits = uia_probe.enum_windows("无标题 - Notepad")
            if hits:
                break
            time.sleep(0.1)
        desk_obs = uia_probe.probe("无标题 - Notepad", False)
        report["desktop_observation"] = {
            "compact_semantic_nodes": desk_obs["meta"]["compact_semantic_nodes"],
            "elapsed_ms": desk_obs["meta"]["elapsed_ms"],
            "has_document_editor": any(e["role"] == "document" for e in desk_obs["elements"]),
        }
        desktop_actions = [
            Action("op-d1", "desktop", "type", "无标题 - Notepad::文本编辑器", DEMO_TOKEN),
            Action("op-d2", "desktop", "wait_for_window_title", "", DEMO_TOKEN),
        ]
        for action in desktop_actions:
            res = hybrid.execute(action, {"surface": "desktop", "step": action.op_id})
            report["actions"].append(res.to_dict())
            print(f"[desktop] {res.op_id} ok={res.ok} {res.elapsed_ms}ms {res.detail}")
    finally:
        if notepad is not None:
            notepad.terminate()
            try:
                notepad.wait(timeout=3)
            except Exception:
                notepad.kill()

    controller.mark_done()
    report["events"] = controller.events()
    report["summary"] = {
        "total_actions": len(report["actions"]),
        "passed_actions": sum(1 for a in report["actions"] if a["ok"]),
        "handoff_requests": sum(1 for e in report["events"] if e["kind"] == "handoff_requested"),
        "replayed_actions": 0,
        "all_ok": all(a["ok"] for a in report["actions"]),
    }
    out = ROOT / "results" / "end_to_end_demo.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[ok] 已写入 {out}；{report['summary']['passed_actions']}/{report['summary']['total_actions']} 动作通过")


if __name__ == "__main__":
    main()
