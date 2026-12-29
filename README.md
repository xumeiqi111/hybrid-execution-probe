# Hybrid Execution Probe：桌面与浏览器混合执行引擎前期调研与最小可复现原型计划

> 本仓库为「魔搭 AI 公开赛 2027（AI Hackathon Tour 2027）」课题 **5.2 高速高精度桌面与浏览器混合执行引擎（Computer / Browser Use）** 的报名阶段前期调研与原型计划。当前状态：**调研与观察层探针已补充，待本地运行验证**；将在通过初筛、正式立项后持续更新并提交可复现实现。

## 当前进展（2026-12-28）

- [x] 阅读课题 5.2 要求与 Linger 公开文档，整理 [Linger 调研笔记](docs/linger-notes.md)（执行链路、输入槽与动作日志、Guardrail 与人工接管机制；尚未逐文件审读源码，待源码核对项已列出）
- [x] 实现观察层最小探针 [observer/dom_probe.py](observer/dom_probe.py)：基于 Playwright 驱动本机 Edge，提取 DOM 语义与可交互元素，输出紧凑 JSON 与耗时/token 估算
- [x] 确定评测维度与最小闭环场景（见下）
- [ ] 本地运行 `dom_probe.py` 并把真实输出写入 `results/`
- [ ] 接入浏览器 AXTree（CDP）与桌面侧 Windows UIA
- [ ] 实现统一动作接口与人工接管断点恢复
- [ ] 构建 10–20 个跨端评测任务并完成 A/B 对照实验
- [ ] 同步开源至魔搭社区与 GitHub，互附链接

## 课题理解

真实任务通常跨越浏览器与桌面两端：在网页中查询、填表、提交，再回到本地应用整理结果。要让 Agent 稳定完成这类任务，需要一套统一的「观察—决策—执行—接管」循环，并同时优化三项指标：

1. **操作准确性**：任务完成率、单步动作正确率、重复动作次数；
2. **响应速度**：单步延迟、端到端耗时、Token 开销，以及等待浏览器连接/审批卡的排队时间；
3. **人工接管**：登录、验证码、支付等敏感环节的暂停与断点恢复，以及接管率、触发原因与恢复成功率。

核心思路是**结构化界面信息为主 + 局部视觉兜底**：浏览器侧读取 DOM / 无障碍树（AXTree），桌面侧读取控件树（Windows UIA）；仅在结构信息不足（画布、图标、动态渲染）时裁剪目标区域截图，避免全屏截图带来的延迟与 Token 浪费。

## 最小可复现原型设计（单人可交付）

| 模块   | 设计                                                         | 候选技术                                                     |
| ------ | ------------------------------------------------------------ | ------------------------------------------------------------ |
| 观察层 | 浏览器与桌面统一输出紧凑的界面描述；必要时局部视觉裁剪       | Playwright / CDP、Windows UIA（`pywinauto` / `uiautomation`）、Pillow |
| 执行层 | 统一动作接口：click / type / scroll / hotkey / wait          | Python 动作适配器                                            |
| 接管层 | 触发条件（验证码、登录、支付、连续失败 N 次）→ 暂停 → 人工确认 → 从原状态恢复 | 状态快照 + 断点恢复                                          |
| 评测层 | 10–20 个跨端任务，A/B 对照「纯截图视觉」vs「结构化 + 局部视觉」 | 自动化评测脚本 + 指标表                                      |

评测指标：任务成功率、步骤准确率、平均单步延迟、端到端耗时、Token 消耗、人工接管次数与原因分类、接管等待耗时、接管后恢复成功率。

## 快速运行观察层探针

环境：Windows 11 / Python 3.10+ / 已安装 Microsoft Edge（无需下载 Chromium）。

```bash
pip install -r requirements.txt
python observer/dom_probe.py --output results/probe_sample.json
# 或指定网页：
python observer/dom_probe.py --url https://example.com --output results/probe_example.json
```

输出为 JSON，含 `meta`（耗时、可见可交互节点数、JSON 字符数、估算 token 数）与 `elements`（tag / role / name / 可见性 / bbox / 路径）。当前提取 DOM 语义作为结构化界面信息的第一版近似；正式 AXTree 与 Windows UIA 接入留待立项后实现。

## 目录规划

```
.
├── README.md               # 本说明
├── requirements.txt        # 依赖清单
├── docs/                   # 课题调研笔记、Linger 源码阅读记录
│   └── linger-notes.md
├── observer/               # 结构化界面信息采集与局部视觉裁剪
│   └── dom_probe.py
├── executor/               # 统一动作接口（待实现）
├── handoff/                # 人工接管触发与断点恢复（待实现）
├── benchmark/              # 跨端任务集与评测脚本（待实现）
└── results/                # 实验结果与复现说明
```

## 环境配置与复现

> 待立项后补充：完整依赖清单、一键复现脚本与实验结果。模型侧计划优先使用云端 API 或轻量模型完成可复现评测，本地大模型部署作为后续扩展，不预设高配硬件。

## 工具与模型披露

按开源礼仪记录开发与实验所使用的 AI 编程工具、模型及算力来源；如使用赛事资助的算力，将在最终交付说明中如实列出。

## 关联信息

- 赛事：魔搭 AI 公开赛 2027（AI Hackathon Tour 2027），`https://modelscope.cn/active/AIHT2027`
- 课题：5.2 高速高精度桌面与浏览器混合执行引擎（Computer / Browser Use），方向五 Personal Agent
- 出题方：Simplex AI；Mentor：张博、宾俊文
- 参考开源项目：`https://github.com/simplexai-labs/linger`
- 参赛形式：单人独立参赛
