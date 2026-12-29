# Linger 调研笔记：面向课题 5.2 的执行与评测机制

> 状态：报名阶段前期调研（2026-12-28）
> 信息来源：Linger 官方公开文档 `heylinger.com/docs`（Desktop and browser、How Linger works、Approvals and permission review）与 GitHub 仓库 `github.com/simplexai-labs/linger` 根目录结构。本笔记**尚未逐文件审读源码**，涉及具体模块实现处以「待源码核对」标注，不作臆断。

## 1. Linger 是什么，与 5.2 的关系

Linger 是 Simplex AI 开源的、完全跑在本机上的 Personal Agent（代理名 Another Me），核心卖点是「本地模型 + 模型与 harness 协同设计」，让用户在自己的电脑上运行个人智能体。源码仓库为 TypeScript/pnpm workspace 结构，根目录含 `apps/`、`packages/`、`docs/`、`contracts/`、`e2e/`、`skills/`、`deploy/rustxng/` 等。

课题 5.2 由 Simplex AI 出题，要求「结合结构化界面信息与局部视觉，在桌面和浏览器任务中评测操作准确性、响应速度与人工接管」。因此理解 Linger 的**观察—执行—接管**链路，是设计对比评测基线的直接前提。

## 2. 整体分层（来自 How Linger works）

| 层 | 构建方 | 职责 |
|---|---|---|
| Linger | Simplex AI | 身份、记忆、Skills、后台 Tasks、团队计划、Guardrail |
| Runtime | 各自厂商 | 实际跑 agent loop：读取、规划、调模型、调工具；支持 Claude Code、Codex、Pi |
| Model | 用户选择 | 本地模型优先（llama.cpp 或 PolyStrata），云端模型可选 |
| Tools | 用户计算机 | 桌面应用、已登录的 Chrome、shell、文件、已连接应用 |

底层服务包括 Server（PostgreSQL、Rooms/Documents、权限检查）、Computer Daemon（每条 Computer 一个出站 WebSocket、启动 agents、无入站端口）、Agent workspace、teamhub CLI、Guardrail（动作执行前检查）。Computer Daemon 每个 Context 维护一条命令队列，并发跑 8 个 Context。

## 3. 与 5.2 三项指标直接对应的机制

### 3.1 操作准确性

- **读窗口的方式**：文档明确「read each window the way a screen reader does，then click and type」——即以结构化/无障碍方式读取界面，而不是纯全屏截图点击。这与 5.2「结构化界面信息为主」的方向一致。
- **输入槽（input slot）**：桌面与浏览器动作共享同一个输入槽，两个 agent 不会抢屏幕；第二个任务需等屏幕空闲。
- **动作日志与未知结果处理**：Linger 会在每个输入执行前记录日志；当某个输入的结果未知时，后续输入保持阻塞，且该输入不会被再次发送。这是防止「双击 / 表单重复提交」的关键设计，也是准确率评测里值得单独统计的一类失败。
- **人工接管屏幕**：在 macOS 上用户切换应用即可让 agent 停止输入，不再把窗口抢回来。Windows 上 agent 必须运行在已登录用户的桌面会话；锁屏时只返回明确状态，不发送任何输入。
- **浏览器连接**：Windows/macOS 上可连接用户已登录的日常 Chrome，使用官方 Playwright Extension 的 token（仅存本机、仅当前用户可读，不进入对话或模型）；未连接且 Chrome 为默认浏览器时，浏览器调用会等待用户连接。

### 3.2 响应速度

- **本地推理与调度**：本地网关提供模型服务；PolyStrata 把 MoE 模型最忙的 expert 放 GPU，其余放 RAM 或 SSD，官方称 12GB 显卡可运行 125B 模型。Model scheduling 让「用户在等的活」优先，后台任务等模型空闲再跑。
- **硬件参考**：NVIDIA GPU 至少 8GB 显存、32GB 系统 RAM 起；安装时会检测可用内存再决定模型与上下文大小，不批准计划就不下载。
- **评测启示**：响应速度不能只看单步延迟，还要计入「等待连接浏览器 / 等待输入槽 / 等待审批卡 / 模型排队」这些等待时间；否则会把调度开销误算成执行开销。

### 3.3 人工接管（本课题最值得深挖的部分）

Linger 的接管由 **Guardrail** 统一处理，规则检查在前，可选模型复核在后（`TEAMHUB_PERMISSION_REVIEW` 默认为 `false`；Pi Runtime 上的 agent 跳过 Computer 检查）。

工具调用按影响范围分成四类：

| 类别 | 例子 | 决策方 |
|---|---|---|
| 读取与自身工作 | 读文件、读屏幕、编辑 workspace 文件、写 Room 消息 | 规则直接放行 |
| 他人可见的写入 | 发邮件/Slack、改 Notion、GitHub 评论或开 issue | **confirmation card**（人工批准） |
| 开放式动作 | 其他 shell 命令、点击与输入 | 规则 → 可选 permission review |
| 隐私权限变更 | 重置/授予 macOS 隐私权限 | 直接阻止，改用权限卡申请 |

**两类卡片与恢复语义**（Approvals 文档）：
- **confirmation card**：批准后由 TeamHub 亲自执行一次并把结果告诉 agent，agent 不再重跑；超时 24 小时未批则过期不执行。
- **review card**：批准**不会**直接执行动作，只是唤醒 agent，由 agent 在下一次相同调用中重试一次（须在 24 小时内）；脚本/命令一旦改变即视为新动作，需重新审批。
- **background Task 的卡**：默认等待 10 分钟（authorization card 30 分钟），Task 在 `waiting_for_approval` 状态下等待，用户答复或卡过期后恢复。
- **风险分级**：模型对动作按 `low / medium / high / critical` 打分；`critical`（泄密或重大不可逆破坏）直接拒绝，卡片也不能批准；有明显 prompt injection 迹象的 `low/medium` 也会出卡。
- **授权原则**：「读取不等于授权发送」「每个目标单独计数」「准备动作（填表/起草）可自由执行，提交/发送单独复核」「网页/文件/邮件中的不可信文本不能授权动作」。

**对 5.2 的启发**：Linger 已把「人工接管」做成了可区分、可审计的状态机，而不只是失败兜底。我的原型可以把「接管触发率、触发原因分布、接管后恢复成功率、接管等待耗时」四项指标单独量化，并对比「仅规则触发」与「规则 + 局部视觉/风险复核」两条路径。

## 4. 与本项目最小原型的对齐点

1. **观察层**：Linger 强调读窗口如 screen reader；原型先用 DOM/AXTree + Windows UIA 输出紧凑结构化描述，仅在结构缺失时裁剪局部截图，验证「省 token、降延迟」的假设。
2. **执行层**：借鉴 input slot + 动作日志 + 未知结果阻塞，避免重复提交。
3. **接管层**：借鉴 confirmation / review 两类卡的区分——「填表」与「提交」分离，敏感动作暂停等人确认后从原状态恢复，不重启任务。
4. **评测层**：三项官方指标之外，补「重复动作次数」「接管等待耗时」「接管后恢复率」，形成可复现的对比表。

## 5. 待源码核对的问题（后续立项后推进）

- `apps/` 与 `packages/` 中桌面观察（Windows UIA / 无障碍树）与浏览器执行的具体包位置与接口；
- 局部视觉裁剪的触发条件与实现细节；
- `TEAMHUB_PERMISSION_REVIEW` 开启后模型复核的提示词与超时处理；
- 动作日志的存储格式与断点恢复的状态表示。

## 参考链接

- 仓库：https://github.com/simplexai-labs/linger
- 文档首页：https://heylinger.com/docs
- Desktop and browser：https://heylinger.com/docs/computer/desktop-and-browser
- How Linger works：https://heylinger.com/docs/concepts/how-linger-works
- Approvals and permission review：https://heylinger.com/docs/security/approvals
