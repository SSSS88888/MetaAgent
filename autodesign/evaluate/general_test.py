import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from baseclass.MultiAgent import MultiAgentSystem
import json
import os

def run_mas_test(mas_json_path, test, log_path=None):
    with open(mas_json_path, "r") as f:
        mas_dict = json.load(f)
    
    agent_json = mas_dict['agents']
    states_json = mas_dict['states']
    
    mas = MultiAgentSystem(agent_json, states_json)
    if log_path:
        mas.set_log_path(log_path)
    
    result = mas.start(test)
    
    return result

