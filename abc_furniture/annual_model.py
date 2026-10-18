"""Keyed exogenous random variables; never passed to the production planner."""
import copy
import hashlib
import json
from datetime import date,timedelta
from pathlib import Path
from .accounting import require
from .calendar import add_workdays,workday
from .live_simulation import event

CASES=('baseline','capacity','supply')

def draw(seed,rep,stream,*key):
    """Stable SHA256 uniform integer in [0, 2**256); independent of call order."""
    payload=json.dumps([seed,rep,stream,*key],ensure_ascii=False,separators=(',',':'))
    return int.from_bytes(hashlib.sha256(payload.encode()).digest(),'big')

def choose(spec,u):
    total=sum(spec['weights']);ticket=u*total//(1<<256)
    for value,weight in zip(spec['values'],spec['weights']):
        if ticket<weight:return value
        ticket-=weight
    raise AssertionError('unreachable')

def validate(config):
    c=copy.deepcopy(config)
    require(type(c['master_seed']) is int,'master_seed는 정수')
    start=date.fromisoformat(c['start']);end=date.fromisoformat(c['end'])
    require(start<=end and (end-start).days<3660,'운영기간은 1~3660일')
    require(start.month==1 and start.day==1,'월별·연말대체 기준: 1월1일 시작')
    require(type(c['replications']) is int and 1<=c['replications']<=10000,'반복 횟수 1~10000')
    require(3<=c.get('horizon_days',180)<=730,'계획 탐색기간 3~730일')
    for key,minimum in [('weekly_count',0),('quantity',1),('due_workdays',1),('extra_workdays',0),('notice_workdays',1)]:
        spec=c[key];vs=spec['values'];ws=spec['weights']
        require(bool(vs) and len(vs)==len(ws),'분포 값/가중치 오류: '+key)
        require(all(type(v) is int and v>=minimum for v in vs),'분포 정수 범위 오류: '+key)
        require(all(type(w) is int and w>=0 for w in ws) and sum(ws)>0,'분포 가중치 오류: '+key)
    for supplier in ('S01','S02','S03'):
        require(type(c['delay_bps'][supplier]) is int and 0<=c['delay_bps'][supplier]<=10000,'확률은 0~10000 bp')
    require(type(c['capacity_multiplier']) is int and c['capacity_multiplier']>=1,'능력 배수는 양의 정수')
    require(type(c['supply_probability_divisor']) is int and c['supply_probability_divisor']>=1,'공급 개선 확률 제수 오류')
    require(type(c.get('initial_cash',10000000)) is int and c.get('initial_cash',10000000)>=0,'초기 현금 오류')
    return c

def scenario(config,rep,case='baseline'):
    c=validate(config);require(case in CASES,'알 수 없는 비교 사례')
    require(type(rep) is int and rep>=0,'반복 번호는 0 이상 정수')
    template=json.loads((Path(__file__).resolve().parents[1]/'data/multi_order.json').read_text(encoding='utf-8'))
    opening=copy.deepcopy(template['events'][0]);opening.update(id='OPEN-ANNUAL',source='OPEN-ANNUAL',date=c['start']);opening['data']['document']='OPEN-ANNUAL'
    cfg=opening['data']['config'];cfg['cash']=c.get('initial_cash',10000000)
    if case=='capacity':cfg['capacity']['A']*=c['capacity_multiplier']
    events=[opening];cursor=date.fromisoformat(c['start']);week=0
    while cursor.isoformat()<=c['end']:
        # First workday of each seven-day block; no weekly order can predate start.
        day=cursor.isoformat()
        while not workday(day):day=add_workdays(day,1)
        u=lambda field,index=0:draw(c['master_seed'],rep,'demand',week,index,field)
        count=choose(c['weekly_count'],u('count'))
        for index in range(count):
            customer=('C01','C02','C03')[u('customer',index)*3//(1<<256)]
            product=('B','P')[u('product',index)*2//(1<<256)]
            qty=choose(c['quantity'],u('qty',index));lead=choose(c['due_workdays'],u('due',index))
            identity=f'O{week:03d}-{index:02d}'
            if day<=c['end']:events.append(event('ORDER-'+identity,day,'order',identity,order=identity,customer=customer,due=add_workdays(day,lead),lines=[dict(id=identity+'/10',product=product,qty=qty)]))
        week+=1;cursor+=timedelta(days=7)
    return dict(mode='live',name='연간 '+case,start=c['start'],end=c['end'],horizon_days=c.get('horizon_days',180),events=events,annual=dict(config=c,rep=rep,case=case))

def supply_news(db,scenario,day):
    """Sample a supplier/date potential shock. Publish only on the notice date.
    No mutable RNG state; exact immutable PO IDs, no first-match lookup.
    Different cases may issue different POs; the potential shock field is common.
    """
    a=scenario['annual'];c=a['config'];news=[]
    for row in db.execute("SELECT d.id,d.data,e.date,MAX(p.expected) expected FROM documents d JOIN events e ON e.id=d.event_id JOIN po_lines p ON p.po=d.id WHERE d.kind='purchase' AND d.status='released' GROUP BY d.id ORDER BY d.id"):
        po=row['id'];supplier=json.loads(row['data'])['supplier'];purchased=row['date']
        if db.execute('SELECT 1 FROM delay_notices WHERE po=?',(po,)).fetchone():continue
        u=lambda field:draw(c['master_seed'],a['rep'],'supply',supplier,purchased,field)
        probability=c['delay_bps'][supplier]
        if a['case']=='supply':probability//=c['supply_probability_divisor']
        extra=choose(c['extra_workdays'],u('extra'))
        notice=min(add_workdays(purchased,choose(c['notice_workdays'],u('notice'))),row['expected'])
        delayed=u('occurs')*10000 < probability*(1<<256)
        if delayed and extra>0 and notice==day:
            news.append(event('DELAY-'+po,day,'supply_delay',po,po=po,expected=add_workdays(row['expected'],extra),reason='keyed_supplier_date_shock'))
    return news

def external_conditions(config,rep):
    """Audit-only latent field, shared per replicate; planner never receives this file."""
    c=validate(config);rows=[];cursor=date.fromisoformat(c['start'])
    while cursor.isoformat()<=c['end']:
        day=cursor.isoformat()
        for supplier in ('S01','S02','S03'):
            u=lambda field:draw(c['master_seed'],rep,'supply',supplier,day,field)
            rows.append(dict(supplier=supplier,purchase_date=day,uniform_numerator=str(u('occurs')),uniform_denominator=str(1<<256),extra_workdays=choose(c['extra_workdays'],u('extra')),notice_workdays=choose(c['notice_workdays'],u('notice'))))
        cursor+=timedelta(days=1)
    return dict(master_seed=c['master_seed'],rep=rep,demand=scenario(c,rep)['events'][1:],potential_supply_shocks=rows)
