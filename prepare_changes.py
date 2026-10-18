"""Actual A-G operating examples, separate runs and preserved audit/report evidence."""
import copy,json
from pathlib import Path
from abc_furniture.change_service import ChangeStore
from abc_furniture.live_simulation import event

def main():
 s=ChangeStore('change_runtime');base=json.loads(Path('data/change_scenario.json').read_text(encoding='utf-8'));index={}
 if (s.root/'demo_index.json').exists():print('Existing examples preserved');return
 for label,action,patch in [('A_increase','change',{'quantities':{'R1/10':6}}),('B_decrease','change',{'quantities':{'R1/10':2}}),('C_cancel','cancel',{}),('D_due','change',{'due':'2027-01-27'})]:
  rid=s.create(base,'2027-01-18',label);q=s.request(rid,'R1',action,patch,label,'sales');s.transition(rid,q,'submit','sales');s.analyze(rid,q);s.transition(rid,q,'approve','manager');s.advance(rid,'2027-02-28');s.export(rid);index[label]=rid
 rid=s.create(base,'2027-01-20','E_started');index['E_started']=rid
 try:s.request(rid,'R1','cancel',{},'착수 후 취소 시도','sales')
 except Exception as exc:(s.root/rid/'blocked_reason.txt').write_text(str(exc),encoding='utf-8')
 sc=copy.deepcopy(base);sc['events'].append(event('NEWS','2027-01-19','order','R3',order='R3',customer='C02',due='2027-02-01',lines=[dict(id='R3/10',product='B',qty=1)]))
 rid=s.create(sc,'2027-01-18','F_stale_reanalysis');q=s.request(rid,'R1','change',{'quantities':{'R1/10':6}},'추가 수요','sales');s.transition(rid,q,'submit','sales');s.analyze(rid,q);s.transition(rid,q,'approve','manager');s.advance(rid,'2027-01-19');s.export(rid);index['F_stale_reanalysis']=rid
 rid=s.create(base,'2027-01-18','G_conflict');a=s.request(rid,'R1','change',{'quantities':{'R1/10':6}},'먼저 요청','sales');b=s.request(rid,'R1','cancel',{},'충돌 요청','other_sales');s.transition(rid,a,'submit','sales')
 try:s.transition(rid,b,'submit','other_sales')
 except Exception as exc:(s.root/rid/'blocked_reason.txt').write_text(str(exc),encoding='utf-8')
 s.export(rid);index['G_conflict']=rid
 (s.root/'demo_index.json').write_text(json.dumps(index,ensure_ascii=False,indent=2),encoding='utf-8');print(index)
if __name__=='__main__':main()
