"""Local Codex Desktop handoff. No network, shell calls, or transcript copies."""
import json
import os
import re
import sys
import time
import uuid
from contextlib import contextmanager, nullcontext
from pathlib import Path

HOME = Path(os.environ.get("CODEX_HOME") or Path.home()/".codex").resolve()
STATE = HOME/"session-handoff"
SKILL = Path(__file__).resolve().parents[1]/"SKILL.md"
SETTINGS = STATE/"settings.json"
DEFAULTS = {"enabled": True, "draft_threshold": 85, "threshold": 90}
EVENTS = ("PostToolUse", "UserPromptSubmit", "PostCompact")
FIELDS = ("goal", "constraints", "done", "pending", "verify")


def language_tag(value):
    """Normalize a short language/script/region tag before inserting it into a prompt."""
    require(isinstance(value, str) and re.fullmatch(
        r"[a-zA-Z]{2,3}(?:-[a-zA-Z]{4})?(?:-(?:[a-zA-Z]{2}|[0-9]{3}))?", value),
        "Use a short language tag such as en, zh-Hans, ja or pt-BR")
    primary, *rest = value.split("-")
    return "-".join([primary.lower(), *(s.title() if len(s) == 4 else s.upper() for s in rest)])


def split_note(data, fallback):
    # The sending model resolves the user's language from conversation context.
    # Legacy five-field input falls back to the draft or the previous handoff.
    require(isinstance(data, dict), "Expected a JSON object")
    note = data.copy()
    return language_tag(note.pop("language", fallback)), note


def language_instruction(tag):
    if tag == "und":
        return ("Infer the user's conversation language from the source chat and note. "
                "The language of this generated prompt is not a user preference.")
    return (f"Conversation language: {language_tag(tag)}. Use it from your first visible update. "
            "Honor any newer user preference. Keep requested deliverable languages separate.")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def ident(raw):
    return str(uuid.UUID(str(raw)))


def read(path, default=None):
    return json.loads(path.read_text("utf-8-sig")) if path.is_file() else default


def save(path, data, once=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(uuid.uuid4().hex+".tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        if once:
            os.link(tmp, path)
        else:
            os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def settings():
    obj = read(SETTINGS, DEFAULTS.copy())
    require(type(obj["enabled"]) is bool and type(obj["threshold"]) is int
            and 50 <= obj["threshold"] <= 95, "Invalid settings")
    obj.setdefault("draft_threshold", obj["threshold"]-5)
    require(type(obj["draft_threshold"]) is int and 1 <= obj["draft_threshold"] < obj["threshold"],
            "Draft threshold must be below the transfer threshold")
    return obj


def transcript(sid, hint=None):
    root = HOME/"sessions"
    if hint and Path(hint).is_absolute() and Path(hint).is_relative_to(root):
        p = Path(hint).resolve()
        if p.is_relative_to(root) and sid in p.name and p.suffix == ".jsonl" and p.is_file():
            return p
    files = [f for f in root.rglob("rollout-*"+sid+"*.jsonl") if f.resolve().is_relative_to(root)]
    require(files, "No local session file found")
    return max(files, key=lambda p: p.stat().st_mtime_ns)


def metadata(p, sid, receiving=False):
    with p.open("rb") as f:
        r = json.loads(f.readline(8*1024*1024))
    m = r["payload"]
    require(r["type"] == "session_meta" and m["id"] == sid and
            m.get("originator") == "Codex Desktop" and m.get("source") == "vscode"
            and (m.get("thread_source", "user") == "user" or
                 (m.get("thread_source") == "agent_created_thread" and (receiving or incoming(sid).exists()))) and
            m.get("session_id", sid) == sid, "Only local user Desktop chats are eligible")
    return m


def tail(p):
    with p.open("rb") as f:
        end = f.seek(0, 2)
        start = max(0, end-4*1024*1024)
        f.seek(start)
        lines = f.read(end-start).splitlines()
    return lines[1:] if start else lines, start


def earlier_headers(p, offset):
    # A single command output can exceed the tail budget. Only the beginning
    # of each earlier line is needed for turn and user-message identifiers.
    with p.open("rb") as f:
        stop = max(0, offset - 64*1024*1024)
        f.seek(offset)
        suffix = f.read(1024).split(b"\n", 1)[0]
        while offset > stop:
            size = min(offset-stop, 256*1024)
            offset -= size
            f.seek(offset)
            parts = f.read(size).split(b"\n")
            parts[-1] += suffix
            for line in reversed(parts[1:]):
                yield line[:1024]
            suffix = parts[0][:1024]
        if offset == 0:
            yield suffix


def context_id(lines, offset, p):
    # Read only event identifiers. A correction can arrive inside the same turn.
    from itertools import chain
    for line in chain(reversed(lines), earlier_headers(p, offset) if offset else ()):
        if b'event_msg' not in line[:180] or not (b'task_started' in line[:180] or
                (b'item_completed' in line[:180] and b'UserMessage' in line[:512])):
            continue
        # Match the structured prefix, never identifiers in user-supplied text.
        header = line[:1024].split(b'"content"', 1)[0]
        kind = re.search(rb'"payload"\s*:\s*\{\s*"type"\s*:\s*"(task_started|item_completed)"', header)
        turn = re.search(rb'"turn_id"\s*:\s*"([a-zA-Z0-9_-]+)"', header)
        if not kind or not turn:
            continue
        if kind[1] == b'task_started':
            return {"turn": turn[1].decode(), "message": None}
        item = re.search(rb'"item"\s*:\s*\{\s*"type"\s*:\s*"UserMessage"\s*,\s*"id"\s*:\s*"([a-zA-Z0-9_-]+)"', header)
        if item:
            return {"turn": turn[1].decode(), "message": item[1].decode()}
    return None


def recent(lines):
    # Never sum cumulative token costs.
    for line in reversed(lines):
        if re.search(rb'"type"\s*:\s*"compacted"', line[:180]):
            break
        if len(line) > 131072 or not any(k in line[:180] for k in (b'event_msg', b'compacted')):
            continue
        try:
            record = json.loads(line)
        except (ValueError, UnicodeError):
            continue
        if record.get("type") == "compacted":
            break
        if record.get("type") != "event_msg":
            continue
        payload = record.get("payload") or {}
        if payload.get("type") == "context_compacted":
            break
        if payload.get("type") != "token_count":
            continue
        info = payload.get("info") or {}
        last = info.get("last_token_usage") or {}
        used, capacity = last.get("total_tokens"), info.get("model_context_window")
        if type(used) is int and type(capacity) is int and capacity > 0 and used > 0:
            return used, capacity
    return None, None


def outgoing(sid):
    return STATE/"out"/(sid+".json")


def draft_path(sid):
    return STATE/"drafts"/(sid+".json")


def current_draft(sid, cwd, context):
    try:
        data = read(draft_path(sid), {})
        if (context is not None and data.get("context") == context and
                data.get("source") == sid and data.get("cwd") == cwd and
                0 <= time.time()-data.get("at", 0) < 21600):
            validate_note(data["note"])
            language_tag(data.get("language", "und"))
            return data
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        pass
    return None


def incoming(sid):
    return STATE/"in"/(sid+".json")


def signal(sid):
    return STATE/"auto"/(sid+".json")


def inspect(sid, hint=None, turn=None):
    cfg = settings()
    p = transcript(sid, hint)
    m = metadata(p, sid)
    lines, offset = tail(p)
    used, limit = recent(lines)
    prior = read(incoming(sid), {})
    sent = read(outgoing(sid), {})
    now = time.time()
    event = read(signal(sid), {})
    failed = read(STATE/"failed"/(sid+".json"), {})
    high = bool(limit and used*100 >= limit*cfg["threshold"])
    warm = bool(limit and used*100 >= limit*cfg["draft_threshold"])
    context = context_id(lines, offset, p) if warm or event or draft_path(sid).exists() else None
    current_turn = turn or (context or {}).get("turn")
    after = (0 <= now-event.get("at", 0) < 600 and
             (not current_turn or not event.get("turn") or current_turn == event["turn"]))
    active_draft = current_draft(sid, m["cwd"], context)
    ready = bool(active_draft)
    progress = receipt(sid, sent) if sent else None
    reason = ("paused" if not cfg["enabled"] else progress["stage"] if sent else
              "cooldown" if now-prior.get("at", 0) < 120 or now-failed.get("at", 0) < 900 else
              "auto_compacted" if after else "threshold" if high else
              ("draft_ready" if ready else "draft" if context is not None else "no_context") if warm else
              "below" if limit else "unknown")
    return dict(cfg, session=sid, cwd=m["cwd"], used=used, limit=limit,
                percent=round(100*used/limit, 2) if limit else None,
                reason=reason, due=reason in ("threshold", "auto_compacted"),
                draft_due=reason == "draft", draft_ready=ready,
                inherited_language=language_tag(prior.get("language", "und")),
                draft_language=active_draft.get("language", "und") if ready else None,
                successor=read(STATE/"links"/(sent["ticket"]+".json")) if sent else None,
                parent=prior.get("source"), context=context, transfer=progress,
                remaining=max(0, limit-used) if limit else None,
                until_send=max(0, (limit*cfg["threshold"]+99)//100-used) if limit else None)


def hook(data):
    ev = data.get("hook_event_name")
    if ev not in EVENTS or data.get("agent_id") or data.get("agent_type") or data.get("permission_mode") == "plan":
        return {}
    sid = ident(data["session_id"])
    if not settings()["enabled"]:
        return {}
    if outgoing(sid).exists():
        if ev != "UserPromptSubmit":
            return {}
        metadata(transcript(sid, data.get("transcript_path")), sid)
        info = receipt(sid)
        if info["stage"] in ("cancelled", "completed"):
            return {}
        notice = (f"[session-handoff] Existing transfer: {info['stage']}. Read {SKILL} and check "
                  "receipt before resuming this task. Do not create a duplicate chat or edit in parallel. "
                  "Handle unrelated requests normally. Reply in the user's conversation language.")
        return {"hookSpecificOutput": {"hookEventName": ev, "additionalContext": notice}}
    hint = data.get("transcript_path")
    if ev == "PostCompact":
        if data.get("trigger") == "auto":
            metadata(transcript(sid, hint), sid)
            save(signal(sid), {"at": time.time(), "turn": data.get("turn_id")})
        return {}
    turn = data.get("turn_id")
    if ev == "UserPromptSubmit" and (not turn or turn != read(signal(sid), {}).get("turn")):
        signal(sid).unlink(missing_ok=True)
    state = inspect(sid, hint, turn)
    if not state["due"] and not state["draft_due"]:
        return {}
    stage = "draft" if state["draft_due"] else "send"
    flag = STATE/"notices"/(sid+".json")
    prev = read(flag, {})
    now = time.time()
    if prev.get("stage") == stage and prev.get("turn") == turn and now-prev.get("at", 0) < 90:
        return {}
    save(flag, {"turn": turn, "stage": stage, "at": now})
    action = ("Save a local draft only and continue here. Do not prepare or open a chat."
              if stage == "draft" else
              "At a safe point, update the draft or write a full note and transfer authorized work.")
    msg = (f"[session-handoff] {state['reason']} in local primary chat {sid}. "
           f"Read {SKILL} and use $session-handoff. Run check first. {action} "
           "Set language from the user's conversation and keep the note and replies in that language. "
           "Skip finished tasks, questions, waiting, subagents and requests to stop or stay here.")
    return {"hookSpecificOutput": {"hookEventName": ev, "additionalContext": msg}}


def validate_note(note):
    require(isinstance(note, dict) and set(note) == set(FIELDS) and all(
        isinstance(v, str) and v.strip() for v in note.values()), "Need goal, constraints, done, pending, verify")
    encoded = json.dumps(note, ensure_ascii=False)
    require(len(encoded) <= 6000, "Shorten the handoff to 6000 characters")
    require(not re.search(r'(?i)(?:sk-[\w-]{16,}|-----BEGIN [\w ]*PRIVATE KEY|bearer\s+\S{8,}|(?:password|api[_-]?key|secret|access_token|token|\u5bc6\u7801)\s*[:=]\s*\S+)', encoded),
            "Remove credential-like values")


def draft(sid, note):
    st = inspect(sid)
    require(st["reason"] in ("draft", "draft_ready"), "Not in drafting stage. Recheck status.")
    language, note = split_note(note, st["draft_language"] or st["inherited_language"])
    validate_note(note)
    save(draft_path(sid), dict(source=sid, cwd=st["cwd"], context=st["context"],
                               at=time.time(), language=language, note=note))
    return {"draft_saved": True, "sent": False}


def prepare(sid, note, manual=False, test=False, from_draft=False):
    st = inspect(sid)
    require(st["due"] or manual, "Not due. Manual mode requires a direct user request.")
    require(not outgoing(sid).exists(), "Already prepared. Check status and reconcile first.")
    language, note = split_note(note, (st["draft_language"] if from_draft else None)
                                or st["inherited_language"])
    if from_draft:
        base = current_draft(sid, st["cwd"], st["context"])
        require(base and isinstance(note, dict) and {"done", "pending"} <= note.keys(),
                "Review a current draft and supply done and pending, or prepare a full note.")
        require(language == base.get("language", "und"),
                "Language changed. Use prepare with a full note in the new language.")
        note = {**base["note"], **note}
    validate_note(note)
    ticket = str(uuid.uuid4())
    marker = "SESSION-HANDOFF/"+sid+"/"+ticket
    prompt = (marker+"\n"+language_instruction(language)+
              f"\nUse $session-handoff. Read {SKILL} and follow the receiving procedure. "
              "Accept the ticket, read the source chat, and verify the latest user instructions, "
              "workspace and task status. If acceptance fails, stop before touching the project.")
    if test:
        prompt += ("\nOne-time read-only test. Only accept, read the source via read_thread, "
                   "perform the requested read-only check and reply here. Do not change the project "
                   "or configuration, take over installation or open another chat.")
    else:
        prompt += " Continue the unfinished work within the original scope."
    packet = dict(source=sid, ticket=ticket, at=time.time(), cwd=st["cwd"],
                  parent=st["parent"], language=language, note=note, prompt=prompt, test=test)
    save(outgoing(sid), packet, once=True)
    if not test:
        try:
            draft_path(sid).unlink(missing_ok=True)
        except OSError:
            pass
    return dict(prompt=prompt, source=sid, ticket=ticket, cwd=st["cwd"], language=language)


def link_file(ticket):
    return STATE/"links"/(ident(ticket)+".json")


def report_file(ticket):
    return STATE/"progress"/(ident(ticket)+".json")


def receipt(sid, packet=None):
    packet = packet or read(outgoing(sid))
    if not packet:
        return dict(sent=False, stage="idle", accepted=False)
    t = ident(packet["ticket"])
    binding = read(link_file(t), {})
    child = ident(binding["child"]) if binding.get("child") else None
    ack = read(incoming(child), {}) if child else {}
    accepted = ack.get("ticket") == t and ack.get("source") == sid
    stage = "linked" if child else "cancelled" if binding else "prepared"
    changed = binding.get("at", packet["at"])
    if accepted:
        stage, changed = "accepted", ack["at"]
        status = read(report_file(t), {})
        if status.get("child") == child and status.get("source") == sid:
            stage, changed = status["stage"], status["at"]
    age = max(0, int(time.time()-changed))
    return dict(ticket=t, child=child, sent=bool(child), stage=stage, accepted=accepted,
                language=language_tag(packet.get("language", "und")),
                age_seconds=age, needs_review=stage=="blocked" or
                (stage in ("prepared", "linked", "accepted") and age >= 120))


def report(sid, stage):
    require(stage in ("working", "blocked", "completed"), "Use working, blocked or completed")
    ack = read(incoming(sid), {})
    require(ack, "This chat has not accepted a handoff")
    source, t = ident(ack["source"]), ident(ack["ticket"])
    packet_for(source, t)
    info = receipt(source)
    require(info["accepted"] and info["child"] == sid, "Only the bound receiver can report")
    require(info["stage"] != "completed" or stage == "completed", "Already completed")
    if info["stage"] != stage:
        save(report_file(t), dict(child=sid, source=source, stage=stage, at=time.time()))
    return {"stage": stage, "source": source}


def history(sid):
    # Follow validated parent bindings without loading notes or transcript text.
    path = [sid]
    while len(path) < 64:
        ack = read(incoming(path[-1]), {})
        if not ack:
            return {"current_to_root": path, "complete": True}
        parent = ident(ack["source"])
        if parent in path or read(link_file(ack["ticket"]), {}).get("child") != path[-1]:
            break
        path.append(parent)
    return {"current_to_root": path, "complete": False}


def stamp(file, record, key):
    try:
        save(file, record, once=True)
    except FileExistsError:
        require(read(file).get(key) == record[key], "Conflicting handoff, stop")


def packet_for(source, ticket):
    packet = read(outgoing(source))
    require(packet and packet["ticket"] == ticket and packet["source"] == source, "Invalid or cancelled handoff")
    return packet


def link(source, ticket, child):
    packet_for(source, ticket)
    lineage = history(source)
    require(lineage["complete"] and child not in lineage["current_to_root"],
            "Incomplete chain or attempted handoff to self or ancestor")
    require(not outgoing(child).exists(), "Recipient is already sending a handoff")
    existing = read(incoming(child), {})
    require(not existing or (existing.get("source")==source and existing.get("ticket")==ticket),
            "Recipient already belongs to a different handoff")
    bound = read(link_file(ticket))
    require(bound is None or bound.get("child") == child, "Ticket already bound or cancelled")
    claim = STATE/"claims"/(child+".json")
    stamp(claim, {"source": source, "ticket": ticket}, "ticket")
    stamp(link_file(ticket), {"child": child, "at": time.time()}, "child")


def accept(sid, source, ticket):
    packet = packet_for(source, ticket)
    require(sid != source, "Must accept in the new chat")
    p = transcript(sid)
    metadata(p, sid, receiving=True)
    # The sender binds the new chat ID. Wait briefly if the child ran first.
    for _ in range(25):
        if link_file(ticket).exists():
            break
        time.sleep(.4)
    require(read(link_file(ticket), {}).get("child") == sid, "Sender has not linked this child. Do not work yet.")
    require(receipt(source)["stage"] != "completed", "Completed handoff, do not repeat the task")
    language = language_tag(packet.get("language", "und"))
    stamp(incoming(sid), {"source": source, "ticket": ticket, "at": time.time(),
                          "language": language}, "ticket")
    return {**{k:packet[k] for k in ("source","parent","cwd","note")}, "language": language}


def cancel(sid, ticket):
    packet_for(sid, ticket)
    stamp(link_file(ticket), {"child": None, "at": time.time()}, "child")
    save(STATE/"failed"/(sid+".json"), {"at": time.time()})
    os.replace(outgoing(sid), STATE/"links"/(ticket+".cancelled.json"))


@contextmanager
def state_lock():
    # OS lock is released on process exit, including an interrupted command.
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE/"write.lock").open("a+b") as f:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX)
        yield


def run(argv):
    # accept waits for link; never hold the writer lock while waiting.
    locked = argv[0] in ("link", "cancel", "report", "archive", "close-test", "prepare", "draft")
    with state_lock() if locked else nullcontext():
        return dispatch(argv)


def dispatch(argv):
    cmd, *args = argv
    if cmd == "hook":
        return hook(json.load(sys.stdin.buffer))
    if cmd in ("pause", "resume", "threshold", "thresholds", "settings"):
        cfg = settings()
        if cmd == "settings":
            return cfg
        if cmd in ("threshold", "thresholds"):
            require(len(args) == (1 if cmd == "threshold" else 2), "threshold N or thresholds DRAFT SEND")
            n = int(args[-1])
            start = int(args[0]) if cmd == "thresholds" else n-5
            require(50 <= n <= 95, "Use 50 through 95")
            require(1 <= start < n, "Draft threshold must be below transfer threshold")
            cfg["draft_threshold"] = start
            cfg["threshold"] = n
        else:
            cfg["enabled"] = cmd == "resume"
        save(SETTINGS, cfg)
        return cfg
    sid = ident(os.environ["CODEX_THREAD_ID"])
    if cmd == "check":
        return inspect(sid)
    if cmd == "draft":
        return draft(sid, json.load(sys.stdin.buffer))
    if cmd == "show-draft":
        st = inspect(sid)
        return current_draft(sid, st["cwd"], st["context"]) or {"draft_ready": False}
    if cmd == "prepare":
        require(args in ([], ["--manual"], ["--test"], ["--from-draft"]), "Invalid mode")
        return prepare(sid, json.load(sys.stdin.buffer), args in (["--manual"], ["--test"]),
                       args == ["--test"], args == ["--from-draft"])
    if cmd == "close-test":
        t = ident(args[0])
        require(packet_for(sid, t).get("test"), "Not a test")
        require(run(["receipt"]).get("accepted"), "Test not accepted")
        os.replace(outgoing(sid), STATE/"links"/(t+".test.json"))
        return {"test_closed": True}
    if cmd == "link":
        link(sid, ident(args[0]), ident(args[1]))
        return {"linked": True}
    if cmd == "accept":
        return accept(sid, ident(args[0]), ident(args[1]))
    if cmd == "cancel":
        cancel(sid, ident(args[0]))
        return {"cancelled": True}
    if cmd == "receipt":
        return receipt(sid)
    if cmd == "report":
        return report(sid, args[0])
    if cmd == "archive":
        t = ident(args[0])
        packet_for(sid, t)
        require(receipt(sid)["stage"] == "completed", "Only completed handoffs can be archived")
        os.replace(outgoing(sid), STATE/"links"/(t+".completed.json"))
        return {"archived": True}
    if cmd == "chain":
        return history(sid)
    if cmd == "recover":
        t = ident(args[0])
        pkt = packet_for(sid, t)
        info = receipt(sid, pkt)
        require(info["stage"] in ("prepared", "linked"), "No unaccepted transfer to recover")
        # Recovery is read-only. Never issue another ticket or launch another chat.
        return {"receipt": info, "marker": pkt["prompt"].splitlines()[0], "prompt": pkt["prompt"]}
    raise ValueError("check | settings | pause | resume | thresholds DRAFT SEND | draft | show-draft | prepare | link | accept | receipt | recover | report | chain | archive | cancel")


if __name__ == "__main__":
    try:
        result = run(sys.argv[1:])
        print(json.dumps(result, ensure_ascii=True))
    except Exception as exc:
        if sys.argv[1:2] == ["hook"]:
            print("{}")  # Missing telemetry must never block tools or compaction.
        else:
            print(json.dumps({"error": str(exc)}, ensure_ascii=True))
            sys.exit(1)
