"""Standard-library CLI using the same controlled operations service as the UI."""
import argparse,json
from pathlib import Path
from abc_furniture.change_service import ChangeStore

def main():
 p=argparse.ArgumentParser();p.add_argument('command',choices=['create','fork','list','request','submit','analyze','approve','reject','withdraw','advance','view','export'])
 p.add_argument('--root',default='change_runtime');p.add_argument('--scenario',default='data/change_scenario.json');p.add_argument('--id');p.add_argument('--database');p.add_argument('--request');p.add_argument('--order');p.add_argument('--action',choices=['change','cancel'],default='change');p.add_argument('--patch',default='{}');p.add_argument('--actor',default='sales');p.add_argument('--reason',default='');p.add_argument('--until',default='2027-01-18');p.add_argument('--asof');p.add_argument('--token');a=p.parse_args();s=ChangeStore(a.root)
 if a.command=='create':r=s.create(json.loads(Path(a.scenario).read_text(encoding='utf-8')),a.until)
 elif a.command=='fork':r=s.fork(json.loads(Path(a.scenario).read_text(encoding='utf-8')),a.database)
 elif a.command=='list':r=s.list()
 elif a.command=='request':r=s.request(a.id,a.order,a.action,json.loads(a.patch),a.reason,a.actor,a.token)
 elif a.command=='analyze':r=s.analyze(a.id,a.request,a.actor,a.token)
 elif a.command in ('submit','approve','reject','withdraw'):r=s.transition(a.id,a.request,a.command,a.actor,a.reason,a.token)
 elif a.command=='advance':r=s.advance(a.id,a.until)
 elif a.command=='export':r=str(s.export(a.id))
 else:r=s.view(a.id,a.asof)
 print(json.dumps(r,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
