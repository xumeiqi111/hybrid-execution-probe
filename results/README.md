# 实验结果目录

本目录只存放**真实运行输出**，不接受手工编造的样例数据。所有结果均可在 Windows 11 / Python 3.10+ / 已装 Edge 环境下按根目录 README 的命令一键复现。

| 文件                      | 来源                                      | 说明                                                         |
| ------------------------- | ----------------------------------------- | ------------------------------------------------------------ |
| `probe_sample.json`       | `observer/dom_probe.py`                   | 内置离线测试页 DOM 语义采集输出（7 节点、1169 字符、估算 389.7 token） |
| `ax_tree_sample.json`     | `observer/ax_tree_probe.py`               | CDP AXTree 采集输出（38 原始节点 → 11 紧凑语义节点、1022 字符、估算 340.7 token） |
| `uia_sample.json`         | `observer/uia_probe.py`                   | 全新空白记事本窗口 UIA 控件树采集输出（46 紧凑控件含 `document` 文本编辑器、143.7 ms、隐私过滤 0 条、默认不含窗口标题） |
| `ab_probe_metrics.json`   | `benchmark/run_probe_ab.py`               | 观察通道 A/B/C/D 对照实验每轮明细与均值汇总（每通道 5 轮）   |
| `ab_probe_report.md`      | `benchmark/run_probe_ab.py`               | 自动生成的对照报告，含口径与局限说明                         |
| `end_to_end_demo.json`    | `demo/end_to_end_demo.py`                 | 跨端最小闭环真实运行记录：7/7 动作通过，含每步耗时与事件账本 |
| `handoff_test_result.txt` | `python -m unittest discover -s tests -v` | 接管状态机 + 执行层共 11 项单元测试真实运行输出              |

> token 估算说明：结构化文本按 JSON 字符数 / 3、全屏截图按 512×512 分块 × 1000 token/块估算，均为粗略估算，仅用于相对比较，不代表真实模型 API 计数。
