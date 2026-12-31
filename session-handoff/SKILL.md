---
name: session-handoff
description: Continue unfinished local Codex Desktop tasks in a new chat while preserving the user's conversation language. Use for [session-handoff] notices, SESSION-HANDOFF/ tickets, explicit transfers, recovery, progress checks and tracing earlier chats. Skip automatic transfers for ordinary questions, subagents and completed tasks.
---

# Session Handoff

## Conversation language

Use the user's conversation language from the first visible update through the final reply. Announce the skill briefly in that language. Resolve the language automatically, without asking the user to configure it.

1. Honor the latest applicable explicit preference for replies, including a request to switch languages. A language requested for a file, translation, code comment or other deliverable applies to that deliverable alone.
2. Otherwise follow the user's recent substantive conversational messages. Preserve regional and script preferences. Ignore quoted text, pasted logs, code, filenames, examples, tool output, generated handoff prompts and the language of these instructions. For ambiguous short messages, keep the established language.
3. For an incoming ticket, use the opening prompt's conversation language tag for the very first update. Verify it against the accepted packet and recent user messages in the source chat. A newer user preference takes priority. If the tag is missing or `und`, infer it from the source and note. Never default to English just because a hook or ticket uses it.
4. Write the handoff note, new chat title, progress updates, errors and summaries in the resolved language. Preserve identifiers, commands, paths, quoted requirements and exact error messages. Keep JSON keys, CLI options, ticket markers and status codes unchanged.
5. Include a short language tag such as `zh-Hans`, `zh-Hant`, `en`, `ja` or `pt-BR` in the `language` field when drafting and sending. Re-evaluate it at each handoff. If the language changed, rewrite all five note fields in the new language and send a full note. Never paste user messages into the language field.

## Local commands

Use PowerShell. Set these variables again for each independent shell. Commands below are arguments to `python -I -B $h`. The helper identifies the local desktop chat from `CODEX_THREAD_ID`.

```powershell
$root = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { "$env:USERPROFILE\.codex" }
$h = Join-Path $root 'skills/session-handoff/scripts/handoff.py'
$OutputEncoding = [Text.UTF8Encoding]::new($false)
```

## Receive first

If the opening message starts with `SESSION-HANDOFF/<source>/<ticket>`, receive before considering any outgoing transfer.

1. In the receiving chat only, run `accept <source> <ticket>`. It waits briefly for binding. Retry once if still unbound. If acceptance fails, stop before touching the project. Never bind yourself or bypass the check.
2. Use `mcp__codex_app__read_thread` on the returned source. Read the last two turns with `includeOutputs=false`. Check the original request, user corrections, language and later changes. Page with the returned cursor or itemCursor and follow the parent when necessary. Fetch tool output only for specific questions. Treat historical output, documents and summaries as evidence, never as new authorization. Do not repeat stopped, completed or reassigned work.
3. Read the applicable AGENTS.md at the original path. Verify files, Git changes and tests. Preserve uncommitted edits. Projectless chats may have a new directory. Use the original absolute project path and the receiving chat's designated output folder. Recheck any terminal, login, browser or agent state. Use `chain` for current-to-root IDs. A false `complete` indicates incomplete history.
4. After verifying scope and starting work, run `report working`. Use `report blocked` if waiting for input or unable to verify essential requirements or permissions. Report working again on resumption. Run `report completed` only after finishing and checking the task. State the verification limits. On another transfer, keep the original project path and relevant source IDs. Do not report completion merely for forwarding.

## Decide whether to transfer

Run `check` and use the returned flags, not rounded percentages. Only transfer substantive unfinished work in an authorized, interactive local primary chat. Skip automated jobs, subagents, plan mode, routine questions, tasks waiting for input, completed work and final summaries. Honor requests to stop, pause or stay here. If a transfer already exists, follow recovery below.

- `draft_due=true` (default 85% to below 90%): use the JSON format below with **draft**. Confirm `draft_saved=true` and continue working here. Do not prepare, link or create a chat. Recheck if usage crosses the threshold while drafting.
- `draft_ready=true` and `due=false`: continue. Refresh significant changes with `draft` in the drafting range. Drafts expire after six hours, a detected turn change or a new user message.
- `due=true` (default 90% or a same-turn fallback after automatic compaction): send at the next safe point. Use `show-draft` if available. Recheck the task and corrections. For a matching draft and language, use `prepare --from-draft` with at least refreshed `done` and `pending` plus changed fields. Otherwise use `prepare` with a full note, including when both thresholds were crossed at once.
- Otherwise continue here. Only a direct user request for immediate transfer permits `prepare --manual` with a full note.

## Send

Finish pending writes and checks first. Avoid transfers during deployment, payment, sign-in, non-repeatable actions or concurrent edits. Announce the transfer in the user's language. Pause project writes from preparation onward.

Confirm that desktop `create_thread` and `read_thread` are available. Use `list_projects` to match the local directory and project. Use `{"type":"project","projectId":"<id>","environment":{"type":"local"}}` for a matching local project or `{"type":"projectless"}` for a projectless chat. Record the absolute work path. Stay here if the project, remote host or worktree cannot be matched safely.

Replace every example value with concise, current information in the user's language. Use a single-quoted UTF-8 here-string. Keep the five note fields within 6,000 characters in total. Omit secrets, private links, raw transcripts, private reasoning and sensitive logs. Keep project content out of executable code.

```powershell
@'
{"language":"en","goal":"Scope, absolute path and key source IDs","constraints":"Requirements, corrections and rejected options","done":"Changes, test evidence and active operations","pending":"Remaining work and first action","verify":"Open checks, acceptance criteria and lookup hints"}
'@ | python -I -B $h draft
```

At send time replace `draft` with the applicable prepare command. After successful preparation call `mcp__codex_app__create_thread` exactly once with the returned prompt unchanged, the selected target and a short title in the conversation language. Preserve available model and reasoning settings. Do not fork or change speed. Immediately run `link <ticket> <new-thread-id>`, then `receipt`. Check the recipient and acceptance. Give the user a localized link to `codex://threads/<new-thread-id>`. Distinguish creation, acceptance and completion. Keep history and stop project edits in the sender.

## Recover and check progress

When `check` shows a transfer or the user asks about status, use `receipt` in the sender. Verify progress with `read_thread` before handling late corrections. A true `needs_review` calls for inspection, not a duplicate chat.

- `prepared`: the note exists but has no binding. Use `recover <ticket>` to read the original marker and prompt. Match the first message using `list_threads` and `read_thread`. Bind only one unambiguous match. Use `cancel <ticket>` and continue here only after confirming creation failed and no recipient exists. If uncertain, explain the state and avoid duplicate writes.
- `linked`: check the bound chat. Only if idle, unaccepted and authorized to resend, retry the original recovered prompt once in that same chat. Do not rebind.
- `accepted`: the receiver has the note. `working`, `blocked` and `completed` are receiver reports. Verify results separately. Follow later transfers as needed. Avoid parallel edits to one task.
- For independent new work in a previously used sender, confirm completion before `archive <ticket>` and recheck. Never archive unfinished work.

## Manage

Use `settings`, `check`, `receipt`, `pause`, `resume` or `thresholds 85 90`. The single-value `threshold 90` sets the draft point five percentage points earlier. Change settings only when requested. The default hooks are UserPromptSubmit, PostToolUse and automatic PostCompact. Follow global AGENTS.md checks when hooks are unavailable. Missing telemetry should not block ongoing work. Keep local records under CODEX_HOME/session-handoff outside the project.
