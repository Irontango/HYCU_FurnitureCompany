"""Copy-only scenario editing and validation; no live business DB mutations."""
import copy
import json
from datetime import date
from numbers import Integral,Real
from .accounting import require,BusinessError
from .calendar import workday
from .db import connect
from .simulation import run
from .live_simulation import run_live


def day(value,label='날짜'):
    require(isinstance(value,str),label+'는 YYYY-MM-DD 문자열이어야 합니다')
    try:parsed=date.fromisoformat(value)
    except ValueError as exc:raise BusinessError(label+' 형식 오류: '+str(value)) from exc
    require(parsed.isoformat()==value,label+' 형식은 YYYY-MM-DD')
    return value


def integer(value,label,minimum=0):
    require(type(value) is int and value>=minimum,label+f'는 {minimum} 이상 정수')
    return value


def validate(scenario):
    require(isinstance(scenario,dict),'시나리오는 JSON 객체')
    start=day(scenario.get('start'),'시작일');end=day(scenario.get('end'),'종료일')
    require(start<=end,'시작일이 종료일보다 늦습니다')
    events=scenario.get('events');require(isinstance(events,list) and bool(events),'이벤트가 없습니다')
    require(all(isinstance(e,dict) and {'id','date','kind','source','data'}<=e.keys() for e in events),'이벤트 필드 누락')
    require(len({e['id'] for e in events})==len(events),'이벤트 ID 중복')
    require([e['date'] for e in events]==sorted(e['date'] for e in events),'이벤트 날짜 순서 오류')
    openings=[e for e in events if e['kind']=='opening']
    require(len(openings)==1 and events[0]['kind']=='opening' and events[0]['date']==start,'개시 이벤트는 시작일 첫 이벤트로 1개 필요')
    cfg=openings[0]['data']['config'];items=cfg['items']
    for key in ('cash','equipment','monthly_depreciation','labor_per_minute','payment_days'):integer(cfg[key],key)
    integer(cfg['overhead_per_minute'],'예정간접비율',1)
    for center,capacity in cfg['capacity'].items():integer(capacity,center+' 일능력',1)
    lead_by_supplier={}
    for code,item in items.items():
        integer(item['price'],code+' 단가',1)
        integer(item.get('initial_qty',0),code+' 초기재고')
        require(item['kind'] in ('raw','finished'),'품목 유형 오류')
        if item['kind']=='raw':
            supplier=item.get('supplier');require(supplier in cfg['suppliers'],code+' 공급업체 참조 오류')
            integer(item.get('lead'),code+' 리드타임',1)
            lead_by_supplier.setdefault(supplier,set()).add(item['lead'])
    require(all(len(v)==1 for v in lead_by_supplier.values()),'같은 공급업체 자재의 리드타임은 동일해야 합니다. 공급업체별로 일괄 수정하세요')
    for product,components in cfg['bom'].items():
        require(product in items and items[product]['kind']=='finished','BOM 제품 참조 오류')
        for component,qty in components.items():
            require(component in items and items[component]['kind']=='raw','BOM 자재 참조 오류');integer(qty,'BOM 수량',1)
    for product,routes in cfg['routing'].items():
        require(product in cfg['bom'],'공정 제품 참조 오류')
        for center,minutes in routes.items():require(center in cfg['capacity'],'작업장 참조 오류');integer(minutes,'공정 시간',1)
    for e in events:
        day(e['date']);require(start<=e['date']<=end,'운영기간 밖 이벤트: '+e['id'])
        d=e['data']
        if e['kind']=='order':
            require(d['customer'] in cfg['customers'],'고객 참조 오류');day(d['due'],'약속납기')
            require(d['due']>=e['date'],'약속납기가 주문일보다 빠릅니다')
            require(bool(d['lines']),'주문행이 없습니다')
            for line in d['lines']:
                require(line['product'] in cfg['bom'] and line['product'] in cfg['routing'],'제품 참조 오류');integer(line['qty'],'주문 수량',1)
        if e['kind']=='delay_supplier':
            require(d['supplier'] in cfg['suppliers'],'지연 공급업체 참조 오류')
            day(d['purchase_date'],'발주일');day(d['expected'],'변경 입고일')
            require(d['purchase_date']<=e['date']<=d['expected'],'지연 통지 날짜 관계 오류')
            require(workday(d['expected']),'변경 입고예정일은 근무일이어야 합니다')
    if scenario.get('mode')=='live':integer(scenario.get('horizon_days',180),'탐색기간',3)
    return copy.deepcopy(scenario)


def preflight(scenario):
    """Separate disposable rehearsal, including delay-target identification. Not a real run."""
    scenario=validate(scenario)
    db=connect(':memory:')
    try:
        if scenario.get('mode')=='live':run_live(db,scenario)
        else:run(db,scenario)
    except Exception as exc:
        raise BusinessError('시나리오 사전검증 실패: '+str(exc)) from exc
    finally:db.close()
    return scenario


def tables(scenario):
    cfg=next(e['data']['config'] for e in scenario['events'] if e['kind']=='opening')
    orders=[];delays=[]
    for e in scenario['events']:
        d=e['data']
        if e['kind']=='order':
            for line in d['lines']:orders.append(dict(order=d['order'],line=line['id'],order_date=e['date'],customer=d['customer'],product=line['product'],qty=line['qty'],due=d['due']))
        if e['kind']=='delay_supplier':delays.append(dict(id=e['id'],notice_date=e['date'],supplier=d['supplier'],purchase_date=d['purchase_date'],expected=d['expected'],reason=d.get('reason','supplier_delay')))
    materials=[dict(item=k,name=v['name'],initial_qty=v.get('initial_qty',0),price=v['price'],supplier=v['supplier'],lead=v['lead']) for k,v in cfg['items'].items() if v['kind']=='raw']
    capacities=[dict(center=k,minutes=v) for k,v in cfg['capacity'].items()]
    prices=[dict(product=k,price=v['price']) for k,v in cfg['items'].items() if v['kind']=='finished']
    return dict(orders=orders,delays=delays,materials=materials,capacities=capacities,prices=prices)


def _number(v):
    if isinstance(v,Integral) and not isinstance(v,bool):return int(v)
    if isinstance(v,Real) and not isinstance(v,bool) and abs(v)<=2**53 and float(v).is_integer():return int(v)
    raise BusinessError('정수 입력이 필요합니다: '+str(v))


def from_tables(source,values,name):
    """All edits produce an independent automatic-planning scenario."""
    new=copy.deepcopy(source);new['mode']='live';new['name']=name;new.setdefault('horizon_days',180)
    opening=copy.deepcopy(next(e for e in source['events'] if e['kind']=='opening'))
    cfg=opening['data']['config']
    for r in values['materials']:
        require(r['item'] in cfg['items'],'자재 코드 변경은 지원하지 않습니다')
        cfg['items'][r['item']].update(initial_qty=_number(r['initial_qty']),price=_number(r['price']),supplier=str(r['supplier']),lead=_number(r['lead']))
    for r in values['capacities']:cfg['capacity'][r['center']]=_number(r['minutes'])
    for r in values.get('prices',[]):cfg['items'][r['product']]['price']=_number(r['price'])
    events=[opening]+[copy.deepcopy(e) for e in source['events'] if e['kind']=='seed_purchase']
    groups={}
    seen_lines=set()
    for r in values['orders']:
        order=str(r['order']);line=str(r['line'])
        require(bool(order.strip()) and bool(line.strip()) and line not in seen_lines,'주문/행 ID 누락 또는 중복')
        seen_lines.add(line)
        signature=(str(r['order_date']),str(r['customer']),str(r['due']))
        if order not in groups:
            groups[order]=dict(id='ORDER-'+order,date=signature[0],kind='order',source=order,data=dict(order=order,customer=signature[1],due=signature[2],lines=[]))
        g=groups[order]
        require(signature==(g['date'],g['data']['customer'],g['data']['due']),'같은 주문의 주문일·고객·납기는 같아야 합니다')
        g['data']['lines'].append(dict(id=line,product=str(r['product']),qty=_number(r['qty'])))
    events.extend(groups.values())
    for i,r in enumerate(values['delays']):
        events.append(dict(id=str(r.get('id') or f'DELAY-{i+1}'),date=str(r['notice_date']),kind='delay_supplier',source=str(r['supplier']),data=dict(supplier=str(r['supplier']),purchase_date=str(r['purchase_date']),expected=str(r['expected']),reason=str(r.get('reason','supplier_delay')))))
    events.sort(key=lambda e:e['date']);new['events']=events
    return validate(new)
