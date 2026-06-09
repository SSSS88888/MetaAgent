# Step 1. Initial Build
import sys
from pathlib import Path

# Allow running from repo root or from autodesign/
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from baseclass.FSM_Gen import gen as generate_MAS
from autodesign.Optimization import optimize_fsm
import json
#from evaluate.test_writing import test_writing
#mas_path = "/Users/a11/Desktop/MetaAgent/MetaAgent/MetaAgent/sde/sde_round1.json"
# Step 1. Initial MAS Generation, clarify the Multi-Agent System Saving Path and Cases Saving Path
mas_saving_path = "test_mas.json"
cases_saving_path = "test_cases_debug.jsonl"
mas_description = "come up with a comprehensive national transport policy"
generate_MAS(mas_description,mas_saving_path) #  Initial MAS Generation
# Step 2. Optimize
new_fsm = optimize_fsm(mas_saving_path) # Cases Generation

print(new_fsm)

