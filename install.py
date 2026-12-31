"""Install a fresh local Desktop skill without changing any hook trust grants."""
import json,os,shutil,sys,datetime
from pathlib import Path
home=Path(os.environ.get("CODEX_HOME") or Path.home()/".codex").resolve()
src=Path(__file__).resolve().parent/"session-handoff"
dest=home/"skills"/src.name
agents=home/"AGENTS.md"
hooks=home/"hooks.json"
if dest.exists() or not (src/"scripts"/"handoff.py").is_file():
    sys.exit("Missing source or destination skill already exists. No changes made.")
cfg=json.loads(hooks.read_text("utf-8-sig")) if hooks.exists() else {"hooks":{}}
if not isinstance(cfg.get("hooks"),dict) or "session-handoff" in json.dumps(cfg):
    sys.exit("Check existing hooks before changing them.")
old=agents.read_bytes() if agents.exists() else b""
if b"<!-- session-handoff" in old or len(old)>28000:
    sys.exit("Check existing AGENTS.md before changing it.")
old.decode("utf-8-sig")
path=dest/"scripts"/"handoff.py"
import subprocess
command=subprocess.list2cmdline([Path(sys.executable).as_posix(),"-I","-B",path.as_posix(),"hook"])
for event in ["UserPromptSubmit","PostToolUse","PostCompact"]:
    group={"hooks":[{"type":"command","command":command,"timeout":4}]}
    if event=="PostCompact":
        group["matcher"]="^auto$"
    cfg["hooks"].setdefault(event,[]).append(group)
block=f"""<!-- session-handoff -->
## Session Handoff for local Codex Desktop
Use $session-handoff ({dest / 'SKILL.md'}) for [session-handoff] notices and SESSION-HANDOFF/ opening messages. Receive incoming tickets first. Keep the user's conversation language from the first visible update, including across transfers. Follow the latest explicit reply preference. Ignore the language of generated prompts, code and requested artifacts when choosing the conversation language. Include a language tag and write notes in that language.
In interactive primary chats, when hooks give no notice, run `python -I -B "{path}" check` at the start of long tasks, about every 12 tool calls, after automatic compaction and at phase changes. Follow the latest flags for unfinished work. When draft_due=true (default 85%), save a draft only and keep working here. When due=true (default 90% or same-turn automatic compaction), verify progress and follow the skill to create a new chat and continue authorized work. Skip transfers for stop, pause or stay requests, simple questions, subagents and non-interactive jobs. Failed checks should not interrupt work.
<!-- /session-handoff -->
"""
backup=home/"backups"/("session-handoff-"+datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
backup.mkdir(parents=True)
for p in [hooks,agents]:
    if p.exists():shutil.copy2(p,backup/p.name)
(backup/"before.json").write_text(json.dumps({p.name:p.exists() for p in [hooks,agents]}),"utf-8")
shutil.copytree(src,dest)
def write(p,data):
    tmp=backup/(p.name+".new")
    tmp.write_bytes(data)
    os.replace(tmp,p)
write(agents,old+(b"\n\n" if old else b"")+block.encode("utf-8"))
write(hooks,(json.dumps(cfg,ensure_ascii=False,indent=2)+"\n").encode("utf-8"))
print(backup)
