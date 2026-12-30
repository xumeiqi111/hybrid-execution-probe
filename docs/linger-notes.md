# Linger 调研笔记：面向课题 5.2 的执行与评测机制

> 状态：报名阶段前期调研（更新于 2026-12-29）
> 信息来源：`github.com/simplexai-labs/linger` 仓库根目录下的 `docs/architecture.md`、`docs/desktop-and-browser.md`、`apps/computer/benchmarks/ui-benchmark/README.md`、`apps/computer/benchmarks/real-app-eval/README.md`，以及官网文档 `heylinger.com/docs`（Desktop and browser、How Linger works、Approvals and permission review）。
> 边界说明：本笔记基于**仓库公开架构文档与目录结构**，尚未逐文件审读全部实现代码；涉及具体函数级实现处标注「待源码核对」，不作臆断。

## 1. 项目定位与仓库结构

Linger 是 Simplex AI 开源的、完全运行在本机上的 Personal Agent（代理名 Another Me），主张「本地模型优先 + 模型与 harness 协同设计」。课题 5.2 由 Simplex AI 出题，要求「结合结构化界面信息与局部视觉，在桌面和浏览器任务中评测操作准确性、响应速度与人工接管」，因此理解 Linger 的执行与评测链路是设计对比基线的直接前提。

与 5.2 最相关的仓库目录：

| 路径                                                  | 作用                                                         |
| ----------------------------------------------------- | ------------------------------------------------------------ |
| `apps/computer/`                                      | Computer Daemon 与本机工具层；含 `local-daemon/`（Go）、`tools/`（Node.js）、`benchmarks/` |
| `apps/computer/benchmarks/ui-benchmark/`              | 跨三系统的 Computer-Use / Browser-Use 分层基准（Tier 0–3）   |
| `apps/computer/benchmarks/real-app-eval/`             | 真实应用工作流的跨三系统评测框架与失败归因                   |
| `apps/chrome-extension/`                              | 连接用户已登录 Chrome 的扩展                                 |
| `apps/desktop/`、`apps/teamhub/`、`apps/teamhub-cli/` | 桌面端、服务端与 agent CLI                                   |
| `docs/architecture.md`、`docs/desktop-and-browser.md` | 官方架构与桌面/浏览器说明                                    |

## 2. 技术栈与执行链路（据 `docs/architecture.md`）

| 组件                | 技术栈                                                       |
| ------------------- | ------------------------------------------------------------ |
| Web app             | React 19 · Vite · React Router · TanStack Query · Tailwind CSS · BlockNote |
| TeamHub             | Go · Gin · PostgreSQL 17 · River job queue · goose migrations |
| node-services       | Node.js 26 · Hono · Hocuspocus / Yjs                         |
| **Computer Daemon** | **Go · SQLite · Playwright MCP · Cua**                       |
| Contracts           | OpenAPI（生成 Go 与 TypeScript 代码）                        |

主链路（原文摘要）：`Runtime → Guardrail → Cua, Playwright, Shell`，即 agent 的点击、输入、浏览与命令动作先经 Guardrail 检查，再由 Cua / Playwright / Shell 以用户身份执行。Computer Daemon 通过**一条出站 WebSocket** 连接 Rooms/Chat，本机不开放入站端口；下载文件经 SHA-256 校验，Agent workspace 按 Context（一个 Room / Task / Document 中的一个 agent）隔离，`playground/` 可写，`memory/` 与 `llm-wiki/` 只读。

## 3. 三执行器与输入通道（据 `docs/architecture.md#inside-cua-playwright-and-shell`）

- **Cua**：把应用窗口「作为元素读取」（reads app windows as elements），然后执行点击、输入、拖拽 —— 对应桌面侧的结构化界面信息。Windows 上代理须运行在已登录用户的桌面会话；Linux 上由 AT-SPI 与 xdotool 替代 Cua。
- **Playwright**：每个 agent 使用独立的 Chrome profile，或连接用户已登录的日常 Chrome（每个 agent 占一个 seat）。连接依赖官方 Playwright Extension 的 token，仅存本机、仅当前用户可读，不进入对话或模型；扩展版本低于 0.5.0 时多个 agent 轮换使用同一个 seat。页面脚本不提供给 agent。
- **Shell**：Runtime 自身的命令工具，在 Agent workspace 中以用户账户运行。

**并发与幂等机制**：

1. 屏幕只有**一条输入通道**，每个 agent 的浏览器各自一条通道；需要前台窗口的桌面输入必须等待在途的浏览器调用结束。
2. **每个输入执行前先写日志**；若结果未知，则阻塞该通道且**永不重放**，防止双击与表单重复提交。
3. Computer Daemon 维护 `event ledger`（SQLite）：每个事件发送前先落盘，断线重连后重放；每个 Context 一条有序命令队列，同时运行 8 个 Context。
4. teamhub CLI 的每次写入携带 `operation ID`，重试返回已存结果，未知结果上报而不重发。

## 4. 与 5.2 三项指标的直接对应

### 4.1 操作准确性

- 结构化优先：Cua「以元素方式读窗口」、Playwright 读 DOM，与 5.2「结构化界面信息 + 局部视觉」方向一致；局部视觉裁剪的具体触发条件待源码核对。
- 防重复提交与状态一致性：输入前日志 + 未知结果阻塞 + operation ID 幂等，是准确率评测中应单独统计的一类失败（重复动作次数）。
- 人工接管屏幕：macOS 上用户切换到其他应用，agent 即停止输入，不抢回窗口；Windows 锁屏时返回明确状态、不发送输入。

### 4.2 响应速度

- 本地推理：LLM Gateway 直连本地或远程模型，不经 Computer Daemon；PolyStrata 把 MoE 最忙的 expert 放 GPU、其余放 RAM/SSD，官方称 12GB 显卡可运行 125B 模型；安装前检测可用内存再确定模型与上下文。
- 调度：用户在等的任务优先，后台工作等模型空闲；每个 agent 的浏览器通道可并行，屏幕输入通道串行。
- **评测启示**：响应速度不能只测单步延迟，还要计入「等待输入槽 / 等待浏览器连接 / 等待审批卡 / 模型排队」的排队耗时，否则会把调度开销误算成执行开销。

### 4.3 人工接管（Guardrail）

- 动作先过 Guardrail：规则检查在前，可选 LLM 复核在后（`TEAMHUB_PERMISSION_REVIEW` 默认为 `false`；Pi Runtime 上的 agent 跳过 Computer 检查）。
- 工具调用四分法（据 `heylinger.com/docs/security/approvals`）：读取与自身工作由规则放行；他人可见的写入（发邮件/消息、改 Notion、GitHub 评论等）走 **confirmation card**；开放式动作（shell 命令、点击与输入）走规则 → 可选 permission review；macOS 隐私权限由 shell 变更直接阻止，改用权限卡申请。
- 卡片恢复语义：confirmation card 批准后由 TeamHub 执行一次并回报结果，agent 不重跑（24h 过期）；review card 批准**不执行动作**，只唤醒 agent 在 24h 内以相同调用重试一次，命令/脚本改变即视为新动作需重新审批；后台 Task 的卡片默认等 10 分钟，Task 处于 `waiting_for_approval` 状态，答复或过期后恢复。
- 风险分级 `low / medium / high / critical`：`critical` 直接拒绝且卡片不可批准；有明显 prompt injection 迹象的 `low/medium` 也会出卡。授权原则包括「读取不等于授权发送」「每个目标单独计数」「准备动作（填表/起草）可自由执行，提交/发送单独复核」「不可信网页/文件内容不能授权动作」。

## 5. Linger 自带评测体系（重点参考）

### 5.1 `apps/computer/benchmarks/ui-benchmark/README.md`：四层金字塔

| Tier   | 范围                                                         | LLM 需求         | 用途                                                         |
| ------ | ------------------------------------------------------------ | ---------------- | ------------------------------------------------------------ |
| Tier 0 | 驱动与 `ui_exec` 契约 + 延迟探针                             | 否               | 每次 local-daemon / UI runtime / browser 改动后跑，约 15–60s |
| Tier 1 | 9 个确定性合成任务（6 web + 3 native），跨三系统             | 是（或脚本冒烟） | PR 级 A/B、提示词调优、快速门槛，约 5–10min/轮               |
| Tier 2 | 20 个 E2E 任务/系统（`tier2/suite3os.py`：15 个冻结 MiniWoB++ web + 5 个 native OS） | 是               | 大版本与驱动替换 A/B，约 30–60min                            |
| Tier 3 | 复杂社区任务（WorkArena++、ScreenSpot-Pro、OSWorld 2.0、WindowsAgentArena）等 | 是               | 有状态恢复、视觉画布定位、多约束等压力测试                   |

Windows 侧使用内置 PowerShell WinForms `win_fixture.ps1` 构造桌面夹具；`tier1/score.py` 输出带 **4 阶段延迟拆分**的 JSON 或 Markdown 表格。

### 5.2 `apps/computer/benchmarks/real-app-eval/README.md`：真实应用评测

- 统计口径：`pass@1`、`pass^k`、**Wilson 95% 置信区间**、4 阶段耗时拆分、V5 gate；
- **8 类失败归因 taxonomy**：`routing`、`grounding`、`observation_truncation`、`wait_timing`、`state_loss`、`tool_error`、`model_reasoning`、`env_flake`；
- KV prefix 命中率（`cache_n / prompt_n`）与错误码聚合；
- Windows 11 场景 `suites/win11_daily.mjs`（W1–W10）、负向安全 `negative_safety.mjs`（N1–N10）、真实 SaaS 探针 `live_web_saas.mjs`；
- 明确要求输出目录 `LINGER_EVAL_OUT_DIR` 不放在 Git 工作区内。

**对本项目评测设计的启发**：单人原型可借鉴「Tier 1 小规模确定性任务 + 4 阶段延迟拆分 + 8 类失败归因」的精简版，而不是只看任务成功率；这正好覆盖 5.2 的操作准确性、响应速度与人工接管三个维度，也便于给出可复现的 A/B 结论。

## 6. 对本原型的可借鉴点与待源码核对项

1. **观察层**：`observer/dom_probe.py` 已实现 DOM 语义与可交互元素采集（真实运行输出见 `results/probe_sample.json`）；下一步按 Cua 的思路接入桌面 UIA 控件树，并补浏览器 AXTree。
2. **执行层**：借鉴单输入通道、输入前日志与未知结果阻塞，避免重复提交。
3. **接管层**：借鉴 confirmation / review 两类卡的区分与「准备动作与提交分离」，把人工接管做成可度量的状态机。
4. **评测层**：借鉴分层任务集、4 阶段延迟拆分与 8 类失败归因，形成可复现对比表。

待源码核对（立项后推进）：

- `apps/computer/local-daemon/` 中 Cua 与 Playwright MCP 的调用与输入通道锁实现；
- 局部视觉裁剪的触发条件与实现；
- Guardrail 规则表与 permission review 的提示词、超时处理；
- `event ledger` 的表结构与断点恢复流程。

## 参考链接

- 仓库：https://github.com/simplexai-labs/linger
- 架构文档：https://github.com/simplexai-labs/linger/blob/main/docs/architecture.md
- 桌面与浏览器：https://github.com/simplexai-labs/linger/blob/main/docs/desktop-and-browser.md
- UI 基准：https://github.com/simplexai-labs/linger/blob/main/apps/computer/benchmarks/ui-benchmark/README.md
- 真实应用评测：https://github.com/simplexai-labs/linger/blob/main/apps/computer/benchmarks/real-app-eval/README.md
- 官网文档：https://heylinger.com/docs
