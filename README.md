# session-handoff · Codex 会话接力

面向 Windows 上的 Codex Desktop。长任务接近上下文上限时，先把进度存成草稿，再由 Codex 新建对话。接收方回查原始要求，核对工作目录和文件状态，接着处理未完成的工作。

| 默认触发点 | 行为 |
| --- | --- |
| 85% | 保存目标、约束、进展、待办和验证事项，继续当前工作。 |
| 90% | 更新交接单，确认当前操作可以中断，再创建并绑定新对话。 |
| 同一轮发生原生自动压缩 | 下一次检查时判断是否还需要接力。手动压缩不触发这一规则。 |

用量按本地会话记录中最近一次模型请求估算。一次请求直接越过两条线时可以填写完整交接单。原对话在发送时暂停项目写入，接收方必须通过会话 ID 和票号校验。仅问答、已经完成或等待用户的任务应跳过交接。

## 安装

需要 Python 3.10 或更高版本、PowerShell 7，以及可使用本地 Hooks 和桌面端新建及读取对话工具的 Codex Desktop。脚本只用 Python 标准库。安装前请检查 [安装器](install.py)、[技能说明](session-handoff/SKILL.md) 和 [钩子脚本](session-handoff/scripts/handoff.py)。

在仓库根目录运行以下命令。

```powershell
python -I -B .\install.py
```

安装器读取 `CODEX_HOME`，默认使用 `%USERPROFILE%\.codex`。它会备份现有的 `AGENTS.md` 和 `hooks.json`，复制技能并加入全局检查规则以及三个命令钩子。请保留安装器输出的备份目录。已有同名技能时安装器会退出，以免覆盖本地版本。

在 Codex 的设置中审核指向 `handoff.py hook` 的 `UserPromptSubmit`、`PostToolUse` 和 `PostCompact`。信任后，在本机桌面主对话里检查状态。钩子向模型提供提示，实际交接需要模型执行技能和调用桌面工具。脚本不会独立在后台新建对话。

## 使用

可以直接告诉 Codex「检查会话接力状态」「立即进行会话接力」或「暂停自动接力」。也可以在 Codex 桌面会话的 PowerShell 中运行以下命令。

```powershell
$root = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { "$env:USERPROFILE\.codex" }
$h = Join-Path $root 'skills\session-handoff\scripts\handoff.py'
python -I -B $h settings
python -I -B $h check
python -I -B $h receipt
```

| 脚本参数 | 用途 |
| --- | --- |
| `thresholds 85 90` | 设置准备与接力的百分比，前者须小于后者。 |
| `pause` / `resume` | 暂停或恢复自动准备和发送。 |
| `show-draft` | 查看当前会话的草稿，超过 6 小时忽略。 |
| `receipt` | 确认接收方是否已绑定并接收。任务完成情况需在新对话中核对。 |

交接记录保存在 Codex 用户目录下的 `session-handoff` 目录。请避免将密钥、私密链接、完整对话或包含敏感信息的日志放入草稿。无项目对话可能得到新的工作目录，接手时需核对原项目的绝对路径。

## 验证

在仓库根目录执行以下命令。测试在 `independent` 下生成独立的模拟会话，不使用实际聊天或创建桌面对话。

```powershell
Push-Location .\independent
try { python -I -B .\harness.py } finally { Pop-Location }
```

隔离测试覆盖两阶段阈值、草稿过期、并发防重、接收方校验、压缩后检查和多代接力。桌面端已通过一次手动触发的只读交接测试。长任务自然跨过两条线时的完整流程仍待实测。本地会话格式或工具接口变化可能影响检测。

## 停用或移除

先用 `pause` 停用接力。若要移除，在 `hooks.json` 中仅删除指向此技能的三个钩子，在 `AGENTS.md` 中移除两个 session-handoff 注释之间的安装段，再移除对应技能目录。备份可用于对比，注意保留安装后新增的其他配置。交接记录独立存放，可按需保留。
