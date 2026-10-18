"""Re-execute all 31 shipped annual inputs against v5 engines, no balance fitting."""
import json,sqlite3,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from abc_furniture.db import connect
from abc_furniture.live_simulation import run_live
from abc_furniture.experiment import ExperimentStore,summarize
from abc_furniture.run_service import csv_bytes

def main():
 s=ExperimentStore(ROOT/'annual_runtime');idx=json.loads((s.root/'demo_index.json').read_text(encoding='utf-8'));output=[];started=time.monotonic()
 for label,identity in idx.items():
  for r in s.runs(identity):
   db=connect(':memory:');begin=time.monotonic()
   try:
    scenario=s.input(r['id']);run_live(db,scenario);actual=summarize(db,scenario)
    expected=r['summary'];same=actual==expected
    output.append(dict(experiment=label,rep=r['rep'],case=r['case_name'],equal=same,elapsed=time.monotonic()-begin,profit=actual['profit'],cash=actual['cash'],events=actual['events']))
    print(label,r['rep'],r['case_name'],'PASS' if same else 'FAIL',flush=True)
   finally:db.close()
 folder=ROOT/'output/validation';folder.mkdir(exist_ok=True,parents=True)
 (folder/'v5_annual_replay.csv').write_bytes(csv_bytes(output));(folder/'v5_annual_replay.json').write_text(json.dumps(dict(total=len(output),passed=sum(r['equal'] for r in output),elapsed=time.monotonic()-started,runs=output),indent=2),encoding='utf-8')
 return 0 if all(r['equal'] for r in output) else 1
if __name__=='__main__':sys.exit(main())
