import os
from pathlib import Path
import subprocess
import sys


def test_lazy_public_exports_remain_compatible_in_cold_process():
    code = '''
# HISTORY_SYNTHETIC_COLD_READ: no model or network work.
import sys, types
import agent
assert 'agent.core' not in sys.modules and 'agent.langgraph_agent' not in sys.modules
assert {'GreenAgent','LangGraphAgent'} <= set(dir(agent))
class Green: pass
class Graph: pass
for name, cls in [('core', Green), ('langgraph_agent', Graph)]:
    module=types.ModuleType('agent.'+name)
    setattr(module,'GreenAgent' if name=='core' else 'LangGraphAgent',cls)
    sys.modules[module.__name__]=module
from agent import GreenAgent, LangGraphAgent
assert GreenAgent is Green and LangGraphAgent is Graph
assert agent.GreenAgent is Green
try: agent.unknown_export
except AttributeError: pass
else: raise AssertionError('unknown export must fail')
print('lazy-exports-pass')
'''
    src=Path(__file__).resolve().parents[1]/'src'
    env=dict(os.environ,PYTHONPATH=str(src),PYTHONDONTWRITEBYTECODE='1')
    result=subprocess.run([sys.executable,'-c',code],env=env,capture_output=True,text=True,timeout=10)
    assert result.returncode==0,result.stderr
    assert result.stdout.strip()=='lazy-exports-pass'
