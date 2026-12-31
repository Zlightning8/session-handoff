from pathlib import Path
from uuid import uuid4
import sys, json, subprocess, os, time, tempfile
from concurrent.futures import ThreadPoolExecutor
tmp=tempfile.TemporaryDirectory()
home=Path(tmp.name)
sessions=home/'sessions/2026/12/31'
sessions.mkdir(parents=True)
h=Path(__file__).resolve().parents[1]/'session-handoff/scripts/handoff.py'
a,b,c,x=[str(uuid4()) for i in range(4)]
def run(sid,*args,payload=None):
 env=dict(os.environ,CODEX_HOME=str(home),CODEX_THREAD_ID=sid,CODEX_SESSION_ID=sid)
 result=subprocess.run([sys.executable,'-I','-B',str(h),*args],env=env,input=json.dumps(payload).encode(),capture_output=True)
 return json.loads(result.stdout)
def ev(i,usage,sub=False):
 f=sessions/('rollout-test-'+i+'.jsonl')
 m=dict(id=i,session_id=a if sub else i,cwd=str(home),thread_source='subagent' if sub else 'user',source={'subagent':{}} if sub else 'vscode',originator='Codex Desktop')
 f.write_text(json.dumps(dict(type='session_meta',payload=m))+'\n'+json.dumps(dict(type='event_msg',payload=dict(type='task_started',turn_id='abc')))+'\n'+json.dumps(dict(type='event_msg',payload=dict(type='token_count',info=dict(last_token_usage=dict(total_tokens=usage),total_token_usage=dict(total_tokens=70800),model_context_window=1000))))+'\n')
 return f
def hook(i,**k):
 return run(i,'hook',payload=dict(session_id=i,hook_event_name='PostToolUse',turn_id='abc')|k)
fa=ev(a,900);fb=ev(b,849);fc=ev(c,900);fx=ev(x,900,True)
fc.write_text(fc.read_text().replace('"thread_source": "user"', '"thread_source": "agent_created_thread"'))
assert not hook(c)
assert run(a,'check')['due'] and not run(b,'check')['due']
assert not hook(x) and not hook(a,agent_id=x) and not hook(a,permission_mode='plan') and not hook(b)
assert hook(a)['hookSpecificOutput']['hookEventName']=='PostToolUse'
assert not hook(a)
print('PASS threshold, subagent, plan, per-chat suppression')
note=dict(goal='Test',constraints='Read only',done='Source chat',pending='Continue',verify='Test')
assert run(b,'settings')==dict(enabled=True,draft_threshold=85,threshold=90)
assert 'error' in run(b,'draft',payload=note)
ev(b,850)
st=run(b,'check')
assert st['draft_due'] and not st['due']
assert 'draft' in hook(b)['hookSpecificOutput']['additionalContext']
assert not hook(b)
assert 'error' in run(b,'draft',payload=note|dict(constraints='password=123'))
assert run(b,'draft',payload=note)==dict(draft_saved=True,sent=False)
assert not run(b,'receipt')['sent']
ev(b,899)
assert not hook(b) and run(b,'check')['draft_ready']
assert run(b,'show-draft')['note']==note
assert not run(a,'show-draft')['draft_ready']
assert 'error' in run(b,'prepare','--from-draft',payload=note)
assert 'error' in run(b,'prepare',payload=note)
ev(b,900)
assert run(b,'check')['due'] and not run(b,'check')['draft_due']
assert 'threshold' in hook(b)['hookSpecificOutput']['additionalContext']
assert not hook(b)
assert 'error' in run(b,'prepare','--from-draft',payload={})
assert 'error' in run(b,'prepare','--from-draft',payload={'done':'secret=abc','pending':'later'})
ev(b,849)
print('PASS 84.9 / 85 / 89.9 / 90, stage-specific notices, private per-session draft and validation')
assert 'error' in run(a,'prepare',payload=note|dict(goal='token=abc'))
assert 'error' in run(b,'prepare',payload=note)
with ThreadPoolExecutor(4) as tp:
 r=list(tp.map(lambda _:run(a,'prepare',payload=note),range(4)))
assert sum('ticket' in x for x in r)==1
t=next(x['ticket'] for x in r if 'ticket' in x)
assert not hook(a,turn_id='def')
assert 'error' in run(a,'link',t,a)
with ThreadPoolExecutor(1) as tp:
 future=tp.submit(run,c,'accept',a,t)
 time.sleep(.5)
 assert run(a,'link',t,c)['linked']
 assert 'error' in run(a,'link',t,b)
 assert 'error' in run(b,'accept',a,t)
 assert future.result()['note']==note
assert run(a,'receipt')['accepted']
assert run(c,'check')['reason']=='cooldown'
assert 'error' in run(a,'cancel',t)
print('PASS concurrent prepare, accept-before-link, unauthorized recipient, receipt, cooldown')
assert not hook(b,hook_event_name='PostCompact',trigger='manual')
assert not run(b,'check')['due']
ev(b,50)
assert not hook(b,hook_event_name='PostCompact',trigger='auto')
assert run(b,'check')['reason']=='auto_compacted'
assert not hook(b,turn_id='totally-new')
assert run(b,'pause')['enabled']==False
assert not hook(b,turn_id='another')
assert run(b,'resume')['enabled']==True
print('PASS pause/resume')
changes=dict(done='New progress',pending='Final checks')
r=run(b,'prepare','--from-draft',payload=changes)
assert json.loads((home/'session-handoff'/'out'/(b+'.json')).read_text('utf8'))['note']==note|changes
assert not run(b,'check')['draft_ready']
assert run(b,'cancel',r['ticket'])['cancelled']
assert not run(b,'check')['due']
d=str(uuid4())
fd=ev(d,900)
with fd.open('a') as f:f.write(json.dumps(dict(type='compacted',payload=dict(replacement_history=['x'*140000])))+'\n')
assert not run(d,'check')['due']
print('PASS per-turn auto compaction, cancel backoff, large compaction')
assert not hook(b,hook_event_name='UserPromptSubmit',turn_id='new')
assert not (home/'session-handoff'/'auto'/(b+'.json')).exists()
assert run(d,'threshold','85')['draft_threshold']==80
assert 'error' in run(d,'threshold','99')
assert 'error' in run(d,'thresholds','90','90')
assert run(d,'thresholds','85','90')['threshold']==90
ev(d,849)
assert not hook(d)
ev(d,850)
assert hook(d,hook_event_name='UserPromptSubmit')['hookSpecificOutput']['hookEventName']=='UserPromptSubmit'
print('PASS prompt hook and custom threshold')
from unittest.mock import patch
from importlib.util import spec_from_file_location, module_from_spec
spec=spec_from_file_location('helper',h)
helper=module_from_spec(spec)
with patch.dict(os.environ,CODEX_HOME=str(home)):
 spec.loader.exec_module(helper)
helper.draft(d,note)
with patch.object(helper.time,'time',return_value=time.time()+21601):
 assert helper.inspect(d)['draft_due']
ev(d,900)
assert helper.inspect(d)['due']
e=str(uuid4())
ev(e,900)
changes=dict(done='Verified',pending='Review')
direct=helper.prepare(d,changes,from_draft=True)
helper.link(d,direct['ticket'],e)
assert helper.accept(e,d,direct['ticket'])['note']==note|changes
print('PASS draft expiry, checked update and full acceptance at 90 percent')
f=str(uuid4())
ev(f,200)
with patch.object(helper.time,'time',return_value=time.time()+180):
 assert helper.inspect(c)['due']
 packet=helper.prepare(c,note)
 helper.link(c,packet['ticket'],f)
 assert helper.accept(f,c,packet['ticket'])['parent']==a
print('PASS three-chat chain')
assert run(f,'chain')==dict(current_to_root=[f,c,a],complete=True)
assert 'error' in run(a,'archive',t)
assert 'error' in run(b,'report','working')
assert 'error' in run(a,'recover',t)
for stage in ('working','blocked','working','completed'):
 assert run(e,'report',stage)['stage']==stage
 info=run(d,'receipt')
 assert info['stage']==stage and info['needs_review']==(stage=='blocked')
assert 'error' in run(e,'report','working')
assert 'error' in run(e,'accept',d,direct['ticket'])
assert run(d,'archive',direct['ticket'])['archived']
assert run(d,'check')['due']
assert run(e,'chain')['current_to_root']==[e,d]
print('PASS source traversal, progress and completed-only archival')
g,j,k=[str(uuid4()) for i in range(3)]
fg=ev(g,850); ev(j,900); ev(k,100)
def append(path,**event):
 with path.open('a') as out:
  out.write(json.dumps(dict(type='event_msg',payload=event))+'\n')
append(fg,type='item_completed',turn_id='abc',item=dict(type='UserMessage',id='first',content=[]))
with fg.open('a') as out:
 out.write(json.dumps(dict(type='response_item',payload=dict(output='Z'*4500000)))+'\n')
append(fg,type='token_count',info=dict(last_token_usage=dict(total_tokens=850),model_context_window=1000))
assert run(g,'draft',payload=note)['draft_saved']
assert run(g,'check')['context']['message']=='first'
append(fg,type='item_completed',turn_id='abc',item=dict(type='UserMessage',id='correction',content=[]))
assert not run(g,'check')['draft_ready']
assert run(g,'draft',payload=note)['draft_saved']
append(fg,type='task_started',turn_id='new')
append(fg,type='token_count',info=dict(last_token_usage=dict(total_tokens=900),model_context_window=1000))
assert not run(g,'check')['draft_ready']
assert 'error' in run(g,'prepare','--from-draft',payload=dict(done='new',pending='test'))
print('PASS large output, same-turn correction and next-turn draft invalidation')
packets={s:run(s,'prepare',payload=note) for s in (g,j)}
for s,pkt in packets.items():
 assert run(s,'receipt')['stage']=='prepared'
 assert run(s,'recover',pkt['ticket'])['prompt']==pkt['prompt']
 assert hook(s,hook_event_name='UserPromptSubmit')
with ThreadPoolExecutor(2) as tp:
 results=list(tp.map(lambda s:run(s,'link',packets[s]['ticket'],k),packets))
assert sum(bool(r.get('linked')) for r in results)==1
winner,loser=(g,j) if results[0].get('linked') else (j,g)
assert run(loser,'cancel',packets[loser]['ticket'])['cancelled']
t=packets[winner]['ticket']
assert run(winner,'receipt')['stage']=='linked'
assert run(winner,'recover',t)['receipt']['child']==k
assert run(k,'accept',winner,t)['note']==note
assert run(winner,'receipt')['stage']=='accepted'
print('PASS interrupted send, read-only recovery, competing senders and safe cancellation')
tmp.cleanup()
