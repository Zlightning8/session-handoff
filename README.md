# session-handoff

**English** · [简体中文](./README.zh-CN.md)

[![MIT License](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)

Continue a long task in a fresh Codex Desktop chat on Windows. The skill saves a short progress note, asks Codex to open a new chat, and guides the new chat through checking the original request and the files on disk before continuing.

| Default trigger | What happens |
| --- | --- |
| **85% of context used** | Codex drafts the goal, constraints, progress, next steps, and verification notes. Work continues in the original chat. |
| **90% of context used** | At a safe stopping point, Codex updates the note, pauses edits in the original chat, and links a new chat to the handoff. |
| **Automatic compaction** | The next check in the same turn can trigger a handoff if work remains. Manual compaction does not trigger this fallback. |

The hooks estimate usage from the latest model request in the local session log. They prompt Codex to act. **Codex needs access to desktop tools that create and read chats** to complete the transfer. If usage jumps past both thresholds, Codex can write a full note without a draft.

## Conversation language

Codex uses your latest explicit reply preference or infers the language from your recent conversation. For example, if you ask in Japanese for an English README, the receiving chat continues in Japanese and writes the README in English. Short replies, pasted logs and code should not change your preference.

The sending model writes the note in your language. The helper validates a short tag such as `zh-Hans`, `en`, `ja` or `pt-BR` and carries it through the draft, opening prompt, receipt and later transfers. A new preference takes priority. Changing the tag requires a fresh note to avoid mixing languages. For older records with no tag, the receiving model checks the source conversation. The helper does not send text to a translation service.

## Install

You need **Windows, PowerShell 7, Python 3.10+**, and a version of **Codex Desktop** with local hooks and chat tools. The Python scripts use only the standard library. The skill instructions, menu metadata and hook prompts are in English.

1. Download or clone the repository. Review the [installer](./install.py), [skill instructions](./session-handoff/SKILL.md), and [hook script](./session-handoff/scripts/handoff.py).
2. From the repository root, run the installer in PowerShell.

   ```powershell
   python -I -B .\install.py
   ```

3. Keep the backup path printed by the installer. In Codex settings, review and trust the three entries that run `handoff.py hook`: `UserPromptSubmit`, `PostToolUse`, and `PostCompact`.

The installer uses `CODEX_HOME`, which defaults to `%USERPROFILE%\.codex`. It backs up existing `AGENTS.md` and `hooks.json` files, copies the skill, and adds user-wide instructions and hooks. It stops if a skill with the same name already exists.

## Use it

Ask Codex to **“Check the handoff status,” “Hand this task off now,”** or **“Pause automatic handoffs.”** The skill skips routine questions, finished tasks, and work that needs your input.

For a direct check, run these commands in PowerShell inside a local Codex Desktop chat. Chat-specific commands use `CODEX_THREAD_ID`.

```powershell
$root = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { "$env:USERPROFILE\.codex" }
$h = Join-Path $root 'skills\session-handoff\scripts\handoff.py'
python -I -B $h settings
python -I -B $h check
python -I -B $h receipt
```

Append any command below to `python -I -B $h`.

| Command | Purpose |
| --- | --- |
| `thresholds 85 90` | Set the draft and handoff percentages. The second value must be 50–95 and higher than the first. |
| `pause` / `resume` | Disable or re-enable automatic drafts and handoffs. |
| `show-draft` | Inspect the note and its language tag. Drafts expire after six hours or when the script detects a new turn or user message. |
| `receipt` | Check the recipient, current stage, time in that stage, and whether the handoff needs review. |
| `chain` | Trace up to 64 chat IDs from the current chat toward the original. A broken chain, cycle, or depth limit returns `complete=false`. |
| `recover <ticket>` | Retrieve the original prompt for an unaccepted handoff without creating another chat. |
| `report working` / `report blocked` / `report completed` | Report progress from the receiving chat. |
| `archive <ticket>` | Archive a completed handoff in the original chat so it can hand off a new task later. |

`check` estimates the tokens left in the context window (`remaining`) and the tokens until the handoff threshold (`until_send`). For large logs, the script can look back up to 64 MiB beyond the recent log for event IDs. If it cannot identify the turn, Codex writes a fresh note at handoff time.

## Recover an interrupted handoff

In the original chat, ask **“Check whether the receiving chat started work before creating another chat.”** Use `receipt` to see where the handoff stopped.

| Stage | Next step |
| --- | --- |
| `prepared` | The note exists. Match the ticket and opening message against existing chats before linking a recipient. |
| `linked` | A recipient is linked. Check that chat for activity before retrying. |
| `accepted` | The recipient has the note but has not reported starting work. |
| `working` / `blocked` / `completed` | Check the receiving chat for actual changes, blockers, and test results. |

`needs_review` becomes true after 120 seconds in any of the first three stages, or when the recipient reports a blocker. A timeout alone does not establish failure. Avoid having two chats edit the same files at once.

## Local data

Handoff records live under `$CODEX_HOME/session-handoff`. Keep credentials, private links, full transcripts, and sensitive logs out of notes. Chats outside a project may open in a different directory. Check the original absolute path before editing files.

## Run the tests

From the repository root, run the isolated test suite. It creates simulated sessions in a temporary directory and does not open real chats.

```powershell
python -I -B .\independent\harness.py
python -I -B .\independent\languages.py
```

Tests cover both thresholds, draft invalidation, concurrent handoffs, recipient checks, recovery, compaction, and multi-chat history. The language suite checks seven language tags across transfers, preference changes, and legacy records. A previous version passed a manual read-only transfer in Codex Desktop. Language inheritance and a live task crossing both thresholds naturally still need end-to-end desktop verification. Changes to the local session format or desktop tools may affect detection.

## Disable or remove

Run `python -I -B $h pause` to pause automation. To uninstall, remove only the three skill hooks from `hooks.json`, the marked `session-handoff` block from `AGENTS.md`, and the `skills/session-handoff` directory. Compare against the backup to preserve later changes. Handoff records are stored separately.

## License

This project is licensed under the [MIT License](./LICENSE).

Copyright (c) 2026 Zlightning8
