# 工程发现：桌面侧窗口发现的 60 秒阻塞与修复

**日期**：2026-12-29
**适用模块**：`observer/uia_probe.py`（v0 → v1）
**环境**：Windows 11 / Python 3.10.11 / `uiautomation` / 桌面上同时打开多个应用

## 问题

课题 5.2 强调「高速」。最初版 `uia_probe.py` 按窗口标题查找目标时，直接遍历
`auto.GetRootControl().GetChildren()` 并在每个顶层窗口上读取 `Name`。
在本机多应用同时打开的情况下，这一步**单次耗时约 60.3 秒**（疑似某个顶层窗口触发 UIA 默认 60s 超时），
而真正遍历目标窗口控件树（61 个节点）几乎不耗时。

也就是说，瓶颈不在「读界面」，而在「找到窗口」——如果照此实现执行引擎，
每次桌面任务都会先卡一分钟，直接违背课题对响应速度的要求。

## 实测对照（同一台机器、同一个记事本窗口）

| 环节 | v0：UIA 根枚举 | v1：Win32 枚举 | 说明 |
|---|---:|---:|---|
| 窗口发现（找到标题含「无标题」的窗口） | 60,268.7 ms | 2.5 ms | Win32 `EnumWindows` + `IsWindowVisible` + `GetWindowTextW` |
| 完整探针（发现 + BFS 61 节点 + 压缩 JSON） | ~60,300 ms | 143.7 ms | 入口 `ControlFromHandle(hwnd)` 后进入 UIA 控件树 |
| 紧凑语义节点 | — | 46 | 过滤屏幕外/无语义节点后，含 `document` 文本编辑器 |
| 估算 token（JSON 字符 / 3） | — | 1,640.0 | 粗略估算，仅作相对比较 |

## 修复方式

`find_window()` 改为两步：

1. 用 Win32 `EnumWindows` 枚举可见顶层窗口并做标题子串匹配（毫秒级，纯 GDI/User32 调用，不触发 UIA 树展开）；
2. 匹配到 `hwnd` 后用 `auto.ControlFromHandle(hwnd)` 拿到 UIA 控件，再做原有的 BFS 遍历。

多个窗口匹配时优先标题最短者（例如「无标题 - Notepad」优先于带长文件名的记事本窗口），
提高可复现性；`meta.window_discovery` 字段记录发现方式，便于实验溯源。

## 口径与边界

- 这是**单机单次观测**，不是跨机器基准测试；60s 很可能来自某个特定顶层窗口的 UIA 超时，
  不同桌面状态下绝对数值会变化，但「UIA 根枚举可能触发长尾阻塞、Win32 发现稳定在毫秒级」的结论成立。
- 该优化只覆盖「窗口发现」阶段，控件树遍历仍使用 UIA，因此不解决 UIA 自身对个别控件的慢查询。
- 只读采集，不点击、不输入；隐私策略不变（默认不输出窗口标题，`--exclude` 可按子串脱敏）。

## 可复现命令

```bash
python observer/uia_probe.py --title "无标题 - Notepad" --output results/uia_sample.json
```

公开样例 `results/uia_sample.json` 已改用全新空白记事本窗口采集，不含个人文件、课程或任务记录。
