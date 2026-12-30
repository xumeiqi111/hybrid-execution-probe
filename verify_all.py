"""
verify_all.py — 一键自检：语法、单元测试、真实结果一致性与隐私扫描

不重新采集数据、不覆盖 results/，因此可在任何环境下快速核对仓库完整性。
运行：python verify_all.py
输出：results/verify_all.txt
"""

from __future__ import annotations

import json
import py_compile
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
SKIP_DIRS = {"_upload", "_upload3", "_upload4", "__pycache__"}
SKIP_FILES = {"上传与运行说明.md", "第二批上传清单.md", "第三批上传清单.md", "第四批上传清单.md"}
SECRET_PAT = re.compile(r"sk-[A-Za-z0-9_-]{10,}")
# 拆开拼接，避免关键字面量本身被扫描命中
PRIVACY_PAT = re.compile("(" + "|".join([
    "志愿智" + "枢——", "广州软件" + "学院", "学号", "138" + r"\d{8}", "课程设计答辩",
]) + ")")


def source_files() -> list[Path]:
    return [
        p for p in sorted(ROOT.rglob("*"))
        if p.is_file()
        and p.name not in SKIP_FILES
        and not any(part in SKIP_DIRS for part in p.relative_to(ROOT).parts)
    ]


def main() -> int:
    lines: list[str] = []
    failures: list[str] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        lines.append(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
        if not ok:
            failures.append(name)

    files = source_files()
    py_files = [f for f in files if f.suffix == ".py"]
    bad_syntax: list[str] = []
    for f in py_files:
        try:
            py_compile.compile(str(f), doraise=True)
        except Exception as exc:
            bad_syntax.append(f"{f.relative_to(ROOT)}: {exc}")
    check("Python 语法检查", not bad_syntax, f"{len(py_files)} 个文件" if not bad_syntax else "; ".join(bad_syntax))

    proc = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
        cwd=ROOT, capture_output=True, text=True,
    )
    check("单元测试", proc.returncode == 0 and "Ran 11 tests" in proc.stderr, "11 项全部通过" if proc.returncode == 0 else proc.stderr[-300:])

    expected_json = [
        "probe_sample.json", "ax_tree_sample.json", "uia_sample.json",
        "ab_probe_metrics.json", "end_to_end_demo.json",
    ]
    for name in expected_json:
        p = RESULTS / name
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            ok = bool(data)
        except Exception as exc:
            ok, data = False, None
        check(f"结果文件 {name}", ok, "" if ok else str(exc))

    demo = json.loads((RESULTS / "end_to_end_demo.json").read_text(encoding="utf-8"))
    check("端到端闭环 7/7 动作", demo.get("summary", {}).get("all_ok") is True
          and demo["summary"]["total_actions"] == 7
          and demo["summary"]["replayed_actions"] == 0)

    uia = json.loads((RESULTS / "uia_sample.json").read_text(encoding="utf-8"))
    check("UIA 样例为 v1 快速发现", uia["meta"].get("extractor") == "uia-win-v1"
          and "win32-enum" in uia["meta"].get("window_discovery", ""))

    ut = (RESULTS / "handoff_test_result.txt").read_text(encoding="utf-8")
    check("单元测试输出一致", "Ran 11 tests" in ut and "OK" in ut)

    secret_hits, privacy_hits = [], []
    for f in files:
        if f.suffix.lower() not in {".py", ".md", ".json", ".txt", ".gitignore"}:
            continue
        text = f.read_text(encoding="utf-8", errors="ignore")
        for i, line in enumerate(text.splitlines(), 1):
            loc = f"{f.relative_to(ROOT)}:{i}"
            if SECRET_PAT.search(line):
                secret_hits.append(loc)
            # 本文件含扫描规则字面量，跳过自身规则匹配
            if f.name != "verify_all.py" and PRIVACY_PAT.search(line):
                privacy_hits.append(loc)
    check("密钥扫描（sk-*）", not secret_hits, ", ".join(secret_hits))
    check("个人信息扫描", not privacy_hits, ", ".join(privacy_hits))

    lines.append("")
    lines.append(f"总计：{len(files)} 个文件，{'全部通过' if not failures else str(len(failures)) + ' 项失败'}")
    out = RESULTS / "verify_all.txt"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
