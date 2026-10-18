"""Reproducible shipped annual evidence; existing completed experiments are reused."""
import json,time
from pathlib import Path
from abc_furniture.experiment import ExperimentStore

def main():
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('--root',default='annual_runtime');args=parser.parse_args()
    store=ExperimentStore(args.root);c=json.loads(Path('data/annual_config.json').read_text(encoding='utf-8'));index={}
    for name,cases,reps in [('single',('baseline',),1),('comparison',('baseline','capacity','supply'),10)]:
        settings=dict(c,replications=reps);identity=store.create(settings,cases,token='shipped-v4-'+name)
        index[name]=identity;print(name,identity,flush=True)
        while True:
            result=store.progress(identity,1)
            if not result:break
            r=result[0];print(name,r,flush=True)
        report=store.export_summary(identity);print(report['frequencies'],flush=True)
    (store.root/'demo_index.json').write_text(json.dumps(index,indent=2),encoding='utf-8')
    # One selected detailed example; remaining summaries/DBs are sufficient for lazy reports.
    first=store.runs(index['single'])[0];store.details(first['id'])
    print('Finished. Full detail for',first['id'],flush=True)
if __name__=='__main__':main()
