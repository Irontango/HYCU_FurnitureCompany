"""Idempotently prepare the bundled dashboard runs. Never resets existing runs."""
import os
from pathlib import Path
from abc_furniture.run_service import RunStore
from abc_furniture.simulation import load_scenario

ROOT=Path(__file__).resolve().parent

def prepare(root=None):
    store=RunStore(root or os.environ.get('ABC_DATA_DIR',str(ROOT/'runtime')))
    runs=[]
    for filename,name in [('multi_order.json','비교 기준 · 복수 주문'),('capacity_increase.json','비교 · 조립능력 240분'),('supply_improvement.json','비교 · 공급 지연 개선'),('scenario.json','v1 · 단일 주문 연간')]:
        info=store.create(load_scenario(ROOT/'data'/filename),name,token='bundled-demo-create:'+filename)
        store.advance(info['id'],'all',token='bundled-demo-finish:'+filename)
        runs.append(info['id'])
    info=store.create(load_scenario(ROOT/'data/multi_order.json'),'실습 · 1월19일에서 재개',token='bundled-demo-create:partial')
    store.advance(info['id'],'until','2027-01-19',token='bundled-demo-partial')
    runs.append(info['id'])
    return runs

if __name__=='__main__':
    for identity in prepare():print(identity)
