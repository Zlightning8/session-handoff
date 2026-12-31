# session-handoff

[English](./README.md) · **简体中文**

[![MIT 许可证](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)

在 Windows 版 Codex Desktop 中，让新对话接着做长任务。技能会先保存一份简短的交接单，再提示 Codex 新建对话。新对话回查原始需求，核对工作目录和文件状态后，继续完成剩余工作。

| 默认触发点 | 接力流程 |
| --- | --- |
| **上下文用量达到 85%** | 保存目标、约束、当前进展、下一步和验证事项。原对话继续工作。 |
| **上下文用量达到 90%** | 等当前操作可以安全中断时，更新交接单，暂停原对话的文件写入，再新建并绑定接收对话。 |
| **发生自动压缩** | 同一轮的下一次检查发现仍有实质工作时，可以触发接力。手动压缩不触发这条规则。 |

钩子根据本地会话记录中最近一次模型请求估算用量，提醒 Codex 执行接力。**Codex 需要能新建和读取对话的桌面工具**才能完成交接。如果一次请求直接越过两条线，Codex 可以跳过草稿，直接写完整交接单。

## 对话语言

Codex 会优先遵循你最近明确指定的回复语言，否则根据近期的实际对话判断。例如，用日语要求撰写英文 README 时，新对话继续用日语交流，README 则用英文撰写。简短回应、粘贴的日志和代码不会被当作切换语言的要求。

发送方用你的对话语言写交接单。脚本校验 `zh-Hans`、`en`、`ja` 或 `pt-BR` 等语言标记，并在草稿、开场提示、回执和后续接力中传递。新的语言要求优先。切换标记时，需重新写完整交接单，避免混用两种语言。旧记录缺少标记时，接收方会回查源会话判断。脚本不会把文本发送到翻译服务。

## 安装

需要 **Windows、PowerShell 7、Python 3.10 或更高版本**，以及支持本地钩子和对话工具的 **Codex Desktop**。Python 脚本只用标准库。技能说明、菜单信息和钩子提示使用英文。

1. 下载或克隆仓库，先检查[安装器](./install.py)、[技能说明](./session-handoff/SKILL.md)和[钩子脚本](./session-handoff/scripts/handoff.py)。
2. 在仓库根目录打开 PowerShell，运行安装命令。

   ```powershell
   python -I -B .\install.py
   ```

3. 保存安装器输出的备份路径。在 Codex 设置里审核并信任指向 `handoff.py hook` 的三个钩子，包括 `UserPromptSubmit`、`PostToolUse` 和 `PostCompact`。

安装器读取 `CODEX_HOME`，默认目录为 `%USERPROFILE%\.codex`。它会备份现有的 `AGENTS.md` 和 `hooks.json`，复制技能并添加用户级规则和钩子。已有同名技能时，安装器会退出，以免覆盖本地版本。

## 使用

可以直接告诉 Codex **「检查会话接力状态」「立即进行会话接力」** 或 **「暂停自动接力」**。普通问答、已完成的任务和等待用户输入的工作会跳过自动接力。

也可以在本机 Codex Desktop 对话的 PowerShell 中运行以下命令。查询当前会话的命令依赖 `CODEX_THREAD_ID`。

```powershell
$root = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { "$env:USERPROFILE\.codex" }
$h = Join-Path $root 'skills\session-handoff\scripts\handoff.py'
python -I -B $h settings
python -I -B $h check
python -I -B $h receipt
```

在 `python -I -B $h` 后面加上下表中的命令即可使用。

| 命令 | 用途 |
| --- | --- |
| `thresholds 85 90` | 设置准备和接力的百分比。第二个值须为 50 至 95，并且大于第一个值。 |
| `pause` / `resume` | 暂停或恢复自动保存草稿和接力。 |
| `show-draft` | 查看当前草稿和语言标记。超过 6 小时、轮次改变或检测到新的用户消息后，草稿失效。 |
| `receipt` | 在原对话查看接收方、当前阶段、已持续秒数和是否需要核对。 |
| `chain` | 从当前对话向前追溯，最多列出 64 个会话 ID。遇到断链、循环或达到深度上限时，返回 `complete=false`。 |
| `recover <ticket>` | 用交接票号只读找回尚未接收的原始提示，不会新建对话。 |
| `report working` / `report blocked` / `report completed` | 接收方报告开始工作、遇到阻塞或已经完成。 |
| `archive <ticket>` | 原对话确认完成后，按票号归档交接单，保留追溯记录，允许新任务再次接力。 |

`check` 会估算上下文剩余的 Token 数（`remaining`）和距离接力阈值的 Token 数（`until_send`）。日志很大时，脚本可以额外向前查找最多 64 MiB 的事件标识。无法确认轮次时，Codex 会在交接时重新填写完整交接单。

## 中断后怎么继续

在原会话说 **「检查上次接力，先确认新对话有没有开始工作，避免重复创建。」** 用 `receipt` 查看接力停在哪个阶段。

| 阶段 | 下一步 |
| --- | --- |
| `prepared` | 交接单已保存。用票号和首条消息核对已有对话，再绑定接收方。 |
| `linked` | 已绑定接收方。重试前先检查该对话的运行状态。 |
| `accepted` | 接收方已拿到交接单，尚未报告开始工作。 |
| `working` / `blocked` / `completed` | 在接收对话核对实际改动、阻塞事项和验证结果。 |

前三个阶段中任一阶段持续达到 120 秒，或接收方报告受阻时，`needs_review` 为真。超时只提示核对，不能据此推断交接失败。避免让两个对话同时修改同一批文件。

## 本地数据

交接记录保存在 `$CODEX_HOME/session-handoff`。请勿将凭证、私密链接、完整对话或敏感日志写入交接单。无项目对话可能获得新的工作目录，修改文件前需核对原项目的绝对路径。

## 运行测试

在仓库根目录运行隔离测试。测试只在临时目录创建模拟会话，不会打开真实对话。

```powershell
python -I -B .\independent\harness.py
python -I -B .\independent\languages.py
```

测试覆盖两阶段阈值、草稿失效、并发防重、接收方校验、中断恢复、压缩后检查和多代接力。语言测试验证七种语言标记的传递、切换偏好和旧记录兼容性。旧版已通过桌面端手动触发的只读交接测试。新版语言继承和长任务自然跨过两个阈值的完整流程仍待真实桌面对话验证。本地会话格式或桌面工具接口变化可能影响检测。

## 停用或移除

运行 `python -I -B $h pause` 暂停自动接力。卸载时，只移除 `hooks.json` 中属于此技能的三个钩子、`AGENTS.md` 中带有 `session-handoff` 标记的安装段，以及 `skills/session-handoff` 目录。可以对照备份操作，保留后来添加的其他配置。交接记录独立存放，可按需保留。

## 许可证

本项目采用 [MIT 许可证](./LICENSE)。

Copyright (c) 2026 Zlightning8
