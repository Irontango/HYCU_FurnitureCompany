"""Standard-library annual and Monte Carlo CLI, shared with the dashboard."""
import argparse
import json
from pathlib import Path
from abc_furniture.experiment import ExperimentStore
from abc_furniture.annual_model import CASES

def main():
    p=argparse.ArgumentParser();p.add_argument('command',choices=['create','progress','report','details','carry'])
    p.add_argument('--root',default='annual_runtime');p.add_argument('--config',default='data/annual_config.json');p.add_argument('--id');p.add_argument('--run');p.add_argument('--single',action='store_true');p.add_argument('--seed',type=int);p.add_argument('--reps',type=int);p.add_argument('--until');p.add_argument('--max-runs',type=int,default=1);p.add_argument('--retry-failed',action='store_true')
    a=p.parse_args();store=ExperimentStore(a.root)
    if a.command=='create':
        c=json.loads(Path(a.config).read_text(encoding='utf-8'));c['master_seed']=a.seed if a.seed is not None else c['master_seed'];c['replications']=1 if a.single else (a.reps or c['replications'])
        print(store.create(c,('baseline',) if a.single else CASES))
    elif a.command=='progress':print(json.dumps(store.progress(a.id,a.max_runs,a.until,a.retry_failed),ensure_ascii=False,indent=2))
    elif a.command=='report':
        r=store.export_summary(a.id);print(json.dumps(dict(frequencies=r['frequencies'],statistics=r['statistics'],differences=r['differences']),ensure_ascii=False,indent=2))
    elif a.command=='details':print(json.dumps(store.details(a.run),ensure_ascii=False,indent=2))
    else:print(json.dumps(store.carry(a.run,a.until),ensure_ascii=False,indent=2))
if __name__=='__main__':main()
