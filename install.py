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
## 本机 Codex Desktop 长任务接力
用户已要求本机桌面主会话在上下文接近上限时自动新建对话，回读来源继续工作。收到 [session-handoff] 或以 SESSION-HANDOFF/ 开头的交接提示时，读取并执行 $session-handoff（{dest / 'SKILL.md'}）。若没有收到钩子提醒，长任务开始、每约 12 次工具调用、自动压缩后和阶段切换时，顺带运行 `python -I -B "{path}" check`。有实质任务时按最新 check 结果执行。draft_due=true（默认 85%）时仅用 draft 保存交接草稿，继续原工作。due=true（默认 90% 或本轮自动压缩后）时核对最新进度，按技能新建对话继续。首条交接提示优先接收。用户要求停止、留在当前会话、暂停接力或仅问答时不自动发送。子代理和非交互任务不接力。检查失败不影响原任务。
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
