"""Local Codex Desktop handoff. No network, shell calls, or transcript copies."""
import json
import os
import re
import sys
import time
import uuid
from pathlib import Path

HOME = Path(os.environ.get("CODEX_HOME") or Path.home()/".codex").resolve()
STATE = HOME/"session-handoff"
SKILL = Path(__file__).resolve().parents[1]/"SKILL.md"
SETTINGS = STATE/"settings.json"
DEFAULTS = {"enabled": True, "draft_threshold": 85, "threshold": 90}
EVENTS = ("PostToolUse", "UserPromptSubmit", "PostCompact")
FIELDS = ("goal", "constraints", "done", "pending", "verify")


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


def recent(p):
    # The transcript is append-only within a context window. Never sum turn costs.
    with p.open("rb") as f:
        end = f.seek(0, 2)
        start = max(0, end-4*1024*1024)
        f.seek(start)
        lines = f.read(end-start).splitlines()
    for line in reversed(lines[1:] if start else lines):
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


def current_draft(sid, cwd):
    try:
        data = read(draft_path(sid), {})
        if (data.get("source") == sid and data.get("cwd") == cwd and
                0 <= time.time()-data.get("at", 0) < 21600):
            validate_note(data["note"])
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
    used, limit = recent(p)
    prior = read(incoming(sid), {})
    sent = read(outgoing(sid), {})
    now = time.time()
    event = read(signal(sid), {})
    after = (0 <= now-event.get("at", 0) < 600 and
             (not turn or not event.get("turn") or turn == event["turn"]))
    failed = read(STATE/"failed"/(sid+".json"), {})
    high = bool(limit and used*100 >= limit*cfg["threshold"])
    warm = bool(limit and used*100 >= limit*cfg["draft_threshold"])
    ready = bool(current_draft(sid, m["cwd"]))
    reason = ("paused" if not cfg["enabled"] else "already_sent" if sent else
              "cooldown" if now-prior.get("at", 0) < 120 or now-failed.get("at", 0) < 900 else
              "auto_compacted" if after else "threshold" if high else
              ("draft_ready" if ready else "draft") if warm else
              "below" if limit else "unknown")
    return dict(cfg, session=sid, cwd=m["cwd"], used=used, limit=limit,
                percent=round(100*used/limit, 2) if limit else None,
                reason=reason, due=reason in ("threshold", "auto_compacted"),
                draft_due=reason == "draft", draft_ready=ready,
                successor=read(STATE/"links"/(sent["ticket"]+".json")) if sent else None,
                parent=prior.get("source"))


def hook(data):
    ev = data.get("hook_event_name")
    if ev not in EVENTS or data.get("agent_id") or data.get("agent_type") or data.get("permission_mode") == "plan":
        return {}
    sid = ident(data["session_id"])
    if not settings()["enabled"] or outgoing(sid).exists():
        return {}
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
    action = ("只用 draft 保存本地交接草稿，继续当前任务，禁止 prepare 或开新对话。"
              if stage == "draft" else
              "按用户授权核对并更新草稿，在安全交接点自动新建对话继续任务。没有草稿时直接写完整交接单。")
    msg = ("[session-handoff] "+state["reason"]+" "+str(state["percent"])+"%。"
           "仅限桌面主对话 "+sid+"。若仍有实质工作且用户未叫停，请读取 "+str(SKILL)+
           " 并执行 $session-handoff，先用 check 核对阶段。"+action+
           "已完成、简短答复、等待用户、子代理或用户要求留在本对话时跳过。")
    return {"hookSpecificOutput": {"hookEventName": ev, "additionalContext": msg}}


def validate_note(note):
    require(isinstance(note, dict) and set(note) == set(FIELDS) and all(
        isinstance(v, str) and v.strip() for v in note.values()), "Need goal, constraints, done, pending, verify")
    encoded = json.dumps(note, ensure_ascii=False)
    require(len(encoded) <= 6000, "Shorten the handoff to 6000 characters")
    require(not re.search(r'(?i)(?:sk-[\w-]{16,}|-----BEGIN [\w ]*PRIVATE KEY|bearer\s+\S{8,}|(?:password|api[_-]?key|secret|access_token|token|密码)\s*[:=]\s*\S+)', encoded),
            "Remove credential-like values")


def draft(sid, note):
    st = inspect(sid)
    require(st["reason"] in ("draft", "draft_ready"), "Not in drafting stage. Recheck status.")
    validate_note(note)
    save(draft_path(sid), dict(source=sid, cwd=st["cwd"], at=time.time(), note=note))
    return {"draft_saved": True, "sent": False}


def prepare(sid, note, manual=False, test=False, from_draft=False):
    st = inspect(sid)
    require(st["due"] or manual, "Not due. Manual mode requires a direct user request.")
    require(not outgoing(sid).exists(), "Already prepared. Check status and reconcile first.")
    if from_draft:
        base = current_draft(sid, st["cwd"])
        require(base and isinstance(note, dict) and {"done", "pending"} <= note.keys(),
                "Review a current draft and supply done and pending, or prepare a full note.")
        note = {**base["note"], **note}
    validate_note(note)
    ticket = str(uuid.uuid4())
    marker = "SESSION-HANDOFF/"+sid+"/"+ticket
    prompt = (marker+"\n用户已要求新开会话接力。请使用 $session-handoff，先阅读本机 "+str(SKILL)+
              "，执行接收流程并按需读取源会话。核对用户最新要求、实际工作目录与任务状态，继续未完成的工作。"
              "若接收失败请勿操作项目。")
    if test:
        prompt += ("\n这是用户明确同意的单次只读接力测试。只执行接收、用 read_thread 读取来源对话、"
                   "按 note 完成只读检查并在此回复。不要接管安装工作，不改项目或配置，不再开对话。")
    packet = dict(source=sid, ticket=ticket, at=time.time(), cwd=st["cwd"],
                  parent=st["parent"], note=note, prompt=prompt, test=test)
    save(outgoing(sid), packet, once=True)
    if not test:
        try:
            draft_path(sid).unlink(missing_ok=True)
        except OSError:
            pass
    return dict(prompt=prompt, source=sid, ticket=ticket, cwd=st["cwd"])


def link_file(ticket):
    return STATE/"links"/(ident(ticket)+".json")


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
    require(child != source, "Cannot hand off to self")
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
    stamp(incoming(sid), {"source": source, "ticket": ticket, "at": time.time()}, "ticket")
    return {k:packet[k] for k in ("source","parent","cwd","note")}


def cancel(sid, ticket):
    packet_for(sid, ticket)
    stamp(link_file(ticket), {"child": None, "at": time.time()}, "child")
    save(STATE/"failed"/(sid+".json"), {"at": time.time()})
    os.replace(outgoing(sid), STATE/"links"/(ticket+".cancelled.json"))


def run(argv):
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
        return current_draft(sid, inspect(sid)["cwd"]) or {"draft_ready": False}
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
        pkt = read(outgoing(sid))
        if not pkt:
            return {"sent": False}
        t = pkt["ticket"]
        child = read(link_file(t), {}).get("child")
        return dict(ticket=t, child=child, accepted=bool(child and read(incoming(child), {}).get("ticket")==t))
    raise ValueError("check | settings | pause | resume | thresholds DRAFT SEND | draft | show-draft | prepare | link | accept | receipt | cancel")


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
