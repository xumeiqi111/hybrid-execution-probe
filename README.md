# Hybrid Execution Probe：桌面与浏览器混合执行引擎前期调研与最小可复现原型

> 本仓库为「魔搭 AI 公开赛 2027（AI Hackathon Tour 2027）」课题 **5.2 高速高精度桌面与浏览器混合执行引擎（Computer / Browser Use）** 的报名阶段前期调研与工程验证。当前状态：**观察层三通道、统一动作执行层、人工接管状态机已连通为可运行的跨端最小闭环（7/7 动作真实通过），观察通道 A/B 对照已产出真实数据，11 项单元测试全部通过**；将在通过初筛、正式立项后继续接入真实模型决策、10–20 个任务级准确率评测与魔搭/GitHub 双平台交付。

## 当前进展（2026-12-29）

- [x] 阅读课题 5.2 要求与 Linger 公开架构文档/基准说明，整理 [Linger 调研笔记](docs/linger-notes.md)（执行链路、输入通道与幂等机制、Guardrail 人工接管、Linger 自带四层评测体系；尚未逐文件审读实现代码，待核对项已列出）
- [x] 实现并本地真实运行观察层三通道：`observer/dom_probe.py`（DOM 语义）、`observer/ax_tree_probe.py`（CDP AXTree）、`observer/uia_probe.py`（Windows UIA 桌面控件树，v1 用 Win32 枚举修复窗口发现 60s 阻塞，见 [工程发现](docs/uia-window-discovery-finding.md)），统一输出紧凑 JSON
- [x] 编写 [评测协议草案](docs/evaluation-protocol.md) 与 [18 个跨端任务集草案](benchmark/task-set-draft.md)
- [x] 真实运行 [观察通道 A/B 对照实验](benchmark/run_probe_ab.py)，产出 [指标明细](results/ab_probe_metrics.json) 与 [对照报告](results/ab_probe_report.md)
- [x] 实现 [人工接管最小状态机](handoff/controller.py)（触发条件、暂停阻塞、人工确认、从快照恢复不重放、op_id 幂等），与执行层合计 [11 项单元测试](tests/) 全部通过（[真实运行输出](results/handoff_test_result.txt)）
- [x] 实现 [统一动作接口](executor/unified.py)（浏览器 Playwright 适配器 + 桌面 Win32/UIA 适配器 + 动作前写账本与 op_id 幂等路由）
- [x] 真实运行 [跨端端到端最小闭环演示](demo/end_to_end_demo.py)：网页填表提交 → 记事本写入与回读，7/7 动作通过（[运行记录](results/end_to_end_demo.json)）
- [x] 添加 `.gitignore` 规范缓存与密钥排除
- [ ] 接入真实模型决策，替换演示中的预定义动作序列（立项后）
- [ ] 执行 10–20 个跨端任务的准确率评测（立项后）
- [ ] 实现局部视觉裁剪兜底（立项后）
- [ ] 同步开源至魔搭社区与 GitHub，互附链接（立项后最终交付）

## 已验证结果速览

### 1. 观察层三通道真实输出

| 探针               | 来源                              | 真实运行结果                                                 |
| ------------------ | --------------------------------- | ------------------------------------------------------------ |
| `dom_probe.py`     | 浏览器 DOM 语义                   | 7 个可见可交互节点、1169 JSON 字符、估算 389.7 token、含启动 1542.1 ms（[样例](results/probe_sample.json)） |
| `ax_tree_probe.py` | CDP `Accessibility.getFullAXTree` | 38 个原始 AX 节点 → 11 个紧凑语义节点、1022 JSON 字符、估算 340.7 token（[样例](results/ax_tree_sample.json)） |
| `uia_probe.py`     | Windows UIA 控件树                | 全新空白记事本窗口：BFS 61 节点 → 46 个紧凑语义控件（含 `document` 文本编辑器）、143.7 ms、估算 1640.0 token、隐私过滤 0 条（[样例](results/uia_sample.json)）；窗口发现由 UIA 根枚举改为 Win32 枚举，见 [工程发现](docs/uia-window-discovery-finding.md) |

### 2. 观察通道 A/B/C/D 对照（每通道 5 轮，取均值）

| 通道              |    采集延迟均值 (ms) | 估算 token 均值 | 相对 A 的 token 节省 |
| ----------------- | -------------------: | --------------: | -------------------: |
| A 全屏截图视觉    |               69.890 |          6000.0 |                 1.0× |
| B DOM 语义        |                2.150 |           389.7 |                15.4× |
| C AXTree (CDP)    |                2.280 |           340.7 |                17.6× |
| D DOM+AXTree 融合 | <0.001（纯内存去重） |           572.3 |                10.5× |

**口径与局限（不可省略）**：结构化文本按 JSON 字符数 / 3 估算，全屏截图按 512×512 分块 × 1000 token/块估算；两者均为粗略估算，仅用于相对比较，**不代表真实模型 API 计数**。本实验只测观察层采集延迟与输入体积，**不含模型决策与真实任务准确率**；准确率需立项后接入模型与 10–20 个跨端任务评测。

### 3. 人工接管状态机与统一执行层

11 项单元测试覆盖：敏感环节（验证码/登录/支付）、连续失败阈值、低置信度、未知状态、暂停期间通道阻塞、人工确认后从快照恢复且不重放、动作日志 op_id 幂等、两端适配器路由、执行前写账本、重复 op_id 不重复下发、接管期拒绝执行。状态迁移为 `running → paused → awaiting_resume → running`，对齐 Linger「先写日志、未知结果阻塞、永不重放」的工程原则。

### 4. 跨端端到端最小闭环（真实运行）

[`demo/end_to_end_demo.py`](demo/end_to_end_demo.py) 在离线环境下完成「浏览器填表提交 → 记事本写入提交结果并回读验证」，全部动作经 `HybridExecutor` 写事件账本后路由执行，7/7 通过（[明细](results/end_to_end_demo.json)）：

| 动作                            | 端      | 耗时 (ms) | 结果 |
| ------------------------------- | ------- | --------: | ---- |
| `op-b1` fill `#name`            | browser |      19.2 | ok   |
| `op-b2` fill `#email`           | browser |       6.6 | ok   |
| `op-b3` check `#agree`          | browser |      63.2 | ok   |
| `op-b4` click `#submit`         | browser |     118.6 | ok   |
| `op-b5` wait_for_text `#notice` | browser |      10.1 | ok   |
| `op-d1` type `文本编辑器`       | desktop |     875.6 | ok   |
| `op-d2` wait_for_window_title   | desktop |       1.8 | ok   |

**口径与局限**：动作序列由演示脚本预定义，不含模型决策与任务级成功率；单次运行耗时仅反映本机环境，用于证明工程闭环可跑通，不作为性能基准。

## 课题理解

真实任务通常跨越浏览器与桌面两端：在网页中查询、填表、提交，再回到本地应用整理结果。要让 Agent 稳定完成这类任务，需要一套统一的「观察—决策—执行—接管」循环，并同时优化三项指标：

1. **操作准确性**：任务完成率、单步动作正确率、重复动作次数；
2. **响应速度**：单步延迟、端到端耗时、Token 开销，以及等待浏览器连接/审批卡的排队时间；
3. **人工接管**：登录、验证码、支付等敏感环节的暂停与断点恢复，以及接管率、触发原因与恢复成功率。

核心思路是**结构化界面信息为主 + 局部视觉兜底**：浏览器侧读取 DOM / 无障碍树（AXTree），桌面侧读取控件树（Windows UIA）；仅在结构信息不足（画布、图标、动态渲染）时裁剪目标区域截图，避免全屏截图带来的延迟与 Token 浪费。

## 最小可复现原型设计（单人可交付）

| 模块   | 设计                                                         | 当前实现                                                     |
| ------ | ------------------------------------------------------------ | ------------------------------------------------------------ |
| 观察层 | 浏览器与桌面统一输出紧凑的界面描述；必要时局部视觉裁剪       | DOM / CDP AXTree / Windows UIA 三探针已实现并验证；局部视觉裁剪待立项后 |
| 执行层 | 统一动作接口：click / type / fill / check / select / wait    | 浏览器与桌面双适配器已实现并跑通端到端闭环；scroll / hotkey 与局部视觉兜底待立项后 |
| 接管层 | 触发条件（验证码、登录、支付、连续失败 N 次）→ 暂停 → 人工确认 → 从原状态恢复 | 状态机已实现并通过 11 项单元测试；已与执行层账本联动，真实敏感场景触发待立项后 |
| 评测层 | 10–20 个跨端任务，A/B 对照「纯截图视觉」vs「结构化 + 局部视觉」 | 观察通道 A/B 对照已跑通；任务级准确率评测待立项后            |

## 一键复现

环境：Windows 11 / Python 3.10+ / 已安装 Microsoft Edge（无需下载 Chromium）。

```bash
pip install -r requirements.txt

# 观察层三通道
python observer/dom_probe.py --output results/probe_sample.json
python observer/ax_tree_probe.py --output results/ax_tree_sample.json
python observer/uia_probe.py --title "无标题 - Notepad" --exclude "<你的项目名或私人文件名>" --output results/uia_sample.json

# 观察通道 A/B 对照实验（自动写 results/ab_probe_metrics.json 与 ab_probe_report.md）
python benchmark/run_probe_ab.py --repeat 5

# 统一执行层 + 人工接管状态机单元测试（11 项）
python -m unittest discover -s tests -v

# 跨端端到端最小闭环（会短暂启动并关闭一个空白记事本窗口）
python demo/end_to_end_demo.py

# 一键自检：语法、11 项单测、结果一致性、密钥与隐私扫描（不覆盖已有结果）
python verify_all.py
```

> `uia_probe.py` 默认采集当前前台窗口、不输出窗口标题；如需指定窗口用 `--title "窗口标题子串"`。上传公开样例前请用 `--exclude` 过滤含个人/项目信息的控件名，脚本会在 `meta.privacy_filtered_count` 记录过滤条数。

## 目录结构

```
.
├── README.md                       # 本说明
├── .gitignore                      # 缓存与密钥排除
├── requirements.txt                # 依赖清单
├── verify_all.py                   # 一键自检（语法/单测/结果一致性/隐私扫描）
├── docs/                           # 调研与协议文档
│   ├── linger-notes.md             # Linger 架构与评测体系调研笔记
│   ├── evaluation-protocol.md      # 评测协议草案 v0
│   └── uia-window-discovery-finding.md  # 桌面窗口发现 60s 阻塞的工程发现与修复
├── observer/                       # 结构化界面信息采集
│   ├── dom_probe.py                # DOM 语义采集探针（已验证）
│   ├── ax_tree_probe.py            # CDP AXTree 采集探针（已验证）
│   └── uia_probe.py                # Windows UIA 控件树采集探针（已验证）
├── executor/                       # 统一动作接口（已验证）
│   └── unified.py                  # Action / 浏览器与桌面适配器 / 账本式路由
├── handoff/                        # 人工接管触发与断点恢复
│   └── controller.py               # 状态机与事件账本（已验证）
├── demo/                           # 最小闭环演示
│   └── end_to_end_demo.py          # 网页填表 → 记事本写入回读（已验证）
├── tests/
│   ├── test_handoff.py             # 接管状态机 7 项单元测试
│   └── test_executor.py            # 执行层 4 项单元测试（合计 11 项全部通过）
├── benchmark/                      # 跨端任务集与评测脚本
│   ├── task-set-draft.md           # 18 个跨端任务草案 v0
│   └── run_probe_ab.py             # 观察通道 A/B 对照实验（已验证）
└── results/                        # 真实运行输出
    ├── README.md
    ├── probe_sample.json
    ├── ax_tree_sample.json
    ├── uia_sample.json
    ├── ab_probe_metrics.json
    ├── ab_probe_report.md
    ├── end_to_end_demo.json
    ├── handoff_test_result.txt
    └── verify_all.txt
```

## 环境配置与复现说明

模型侧计划优先使用云端 API 或轻量模型完成可复现评测，本地大模型部署作为后续扩展，不预设高配硬件。当前所有代码均不调用外部模型、不消耗 API 额度，纯离线可复现。

## 工具与模型披露

按开源礼仪记录开发与实验所使用的 AI 编程工具、模型及算力来源；如使用赛事资助的算力，将在最终交付说明中如实列出。当前阶段未使用任何付费模型 API 或赛事算力。

## 关联信息

- 赛事：魔搭 AI 公开赛 2027（AI Hackathon Tour 2027），`https://modelscope.cn/active/AIHT2027`
- 课题：5.2 高速高精度桌面与浏览器混合执行引擎（Computer / Browser Use），方向五 Personal Agent
- 出题方：Simplex AI；Mentor：张博、宾俊文
- 参考开源项目：`https://github.com/simplexai-labs/linger`
- 参赛形式：单人独立参赛
- 其他独立项目：志愿智枢（AI 原生校园志愿管理小程序，单人课程设计）：https://github.com/xumeiqi111/volunteer-hub-miniprogram
