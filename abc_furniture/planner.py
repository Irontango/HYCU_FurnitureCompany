"""Read-only, bounded serial backward/forward planner with time-phased supply.
It sees only committed database state; no scenario/future-notification access.
"""
import hashlib
import json
from collections import defaultdict
from datetime import date,timedelta
from .accounting import require,BusinessError
from .calendar import workday,add_workdays
from .engine import encode


def shift(day, days):
    return (date.fromisoformat(day)+timedelta(days=days)).isoformat()


def fingerprint(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def fit(route, qty, boundary, lower, upper, used, capacities, backward):
    """Return slots, or None, without changing caller capacity. At most horizon days/op."""
    local=used.copy();slots=[]
    cursor=min(boundary,upper) if backward else max(boundary,lower)
    routes=list(reversed(route)) if backward else route
    for op in routes:
        left=op['minutes']*qty;center=op['operation'];days=[]
        while left:
            if cursor<lower or cursor>upper:return None
            if workday(cursor):
                free=capacities[center]-local.get((cursor,center),0)
                take=min(left,max(0,free))
                if take:
                    slots.append(dict(date=cursor,center=center,minutes=take))
                    local[(cursor,center)]=local.get((cursor,center),0)+take
                    left-=take;days.append(cursor)
            cursor=shift(cursor,-1 if backward else 1)
        cursor=shift(min(days),-1) if backward else shift(max(days),1)
    return sorted(slots,key=lambda s:(s['date'],s['center']))


def build(db, asof, horizon_days=180):
    """A pure proposal. NO INSERT/UPDATE/DELETE, money postings or reservations."""
    require(type(horizon_days) is int and 3<=horizon_days<=730,'계획 탐색기간은 3~730달력일')
    upper=shift(asof,horizon_days)
    require(not db.execute('SELECT 1 FROM periods WHERE month=?',(asof[:7],)).fetchone(),'마감기간 계획 생성 금지')
    masters={r['id']:dict(r) for r in db.execute('SELECT * FROM items ORDER BY id')}
    capacities={r['id']:r['capacity'] for r in db.execute('SELECT * FROM centers')}
    used=defaultdict(int);slots=[]
    wos={r['id']:dict(r) for r in db.execute('SELECT * FROM work_orders')}
    actual=defaultdict(int)
    for r in db.execute('SELECT wo,date,center,SUM(minutes) minutes FROM operations GROUP BY wo,date,center ORDER BY date,wo,center'):
        row=dict(r);row.update(frozen=1,completion_qty=0)
        slots.append(row);actual[(r['wo'],r['date'],r['center'])]=r['minutes']
        used[(r['date'],r['center'])]+=r['minutes']
    # Entire started lot is frozen, including remaining operation slots.
    for r in db.execute('SELECT * FROM plan ORDER BY date,wo,center'):
        wo=wos[r['wo']]
        if not wo['start_date'] or wo['complete_date']:continue
        remaining=r['minutes']-actual.get((r['wo'],r['date'],r['center']),0)
        require(remaining>=0,'실적이 같은 날짜의 고정 계획분을 초과했습니다')
        if remaining:
            require(r['date']>=asof,'진행 중 고정 작업의 미실행 일정이 과거에 있습니다')
            row={k:r[k] for k in ('wo','date','center')};row.update(minutes=remaining,frozen=1,completion_qty=0)
            # Merge an already partially executed same-day slot.
            old=next((s for s in slots if (s['wo'],s['date'],s['center'])==(row['wo'],row['date'],row['center'])),None)
            if old:old['minutes']+=remaining
            else:slots.append(row)
            used[(row['date'],row['center'])]+=remaining
    for (day,center),minutes in used.items():
        require(minutes<=capacities[center],'고정 실적·작업 능력 초과')
    current_stock={item:db.execute("SELECT COALESCE(SUM(qty),0) FROM movements WHERE location='RM' AND item=?",(item,)).fetchone()[0] for item,m in masters.items() if m['kind']=='raw'}
    pools=defaultdict(list)
    for item,qty in current_stock.items():
        if qty:pools[item].append(dict(source='STOCK',available=asof,qty=qty))
    for r in db.execute('SELECT * FROM po_lines WHERE qty>received ORDER BY expected,po,item'):
        pools[r['item']].append(dict(source=r['po'],available=max(asof,r['expected']),qty=r['qty']-r['received']))
    supplies=[dict(item=item,**s) for item,rows in pools.items() for s in rows]
    # Confirmed reservations are commitments: retain them for unstarted lots.
    # Only unreleased purchase proposals are discarded/rebuilt on replanning.
    retained=defaultdict(list)
    for a in db.execute('SELECT a.* FROM allocations a JOIN work_orders w ON w.id=a.wo WHERE w.start_date IS NULL ORDER BY a.wo,a.item,a.source'):
        physical=a['source']=='STOCK'
        if not physical:
            doc=db.execute('SELECT kind,status FROM documents WHERE id=?',(a['source'],)).fetchone()
            if not doc or doc['kind']=='planned_purchase':continue
            physical=doc['status'] in ('received','closed')
        pool_source='STOCK' if physical else a['source']
        supply=next((x for x in pools[a['item']] if x['source']==pool_source),None)
        require(supply is not None and supply['qty']>=a['qty'],'기존 확정 예약의 공급 부족')
        supply['qty']-=a['qty']
        retained[(a['wo'],a['item'])].append(dict(wo=a['wo'],item=a['item'],source=a['source'],qty=a['qty'],available=supply['available'],state='reserved'))
    allocations=[];purchases={};orders=[];warnings=[]
    demand=list(db.execute('''SELECT w.*,l.order_id,l.due,e.date confirmed
       FROM work_orders w JOIN order_lines l ON l.id=w.line_id
       JOIN documents d ON d.id=l.order_id JOIN events e ON e.id=d.event_id
       WHERE w.start_date IS NULL AND d.status!='cancelled' ORDER BY l.due,e.date,l.order_id,l.id'''))
    # Stable planned-buy identity; no dependency on DB rowids or future orders.
    proposal_key=fingerprint([asof,[(r['id'],r['qty']) for r in demand]])[:10]
    for r in demand:
        wo=dict(r);floor=asof
        requirements=list(db.execute('SELECT * FROM requirements WHERE wo=? ORDER BY item',(wo['id'],)))
        wo_alloc=[]
        for req in requirements:
            item=req['item'];master=masters[item]
            fixed=retained.get((wo['id'],item),[])
            wo_alloc.extend(dict(a) for a in fixed)
            left=req['qty']-sum(a['qty'] for a in fixed)
            require(left>=0,'기존 예약이 수요를 초과합니다')
            for a in fixed:floor=max(floor,a['available'])
            for supply in sorted(pools[item],key=lambda s:(s['available'],s['source'])):
                take=min(left,supply['qty'])
                if take:
                    wo_alloc.append(dict(wo=wo['id'],item=item,source=supply['source'],qty=take,available=supply['available'],state='reserved'))
                    supply['qty']-=take;left-=take;floor=max(floor,supply['available'])
                if not left:break
            if left:
                source=f'PP-{asof.replace("-","")}-{proposal_key}-{master["supplier"]}'
                available=add_workdays(asof,master['lead'])
                floor=max(floor,available)
                key=(source,item)
                if key not in purchases:
                    purchases[key]=dict(po=source,item=item,supplier=master['supplier'],qty=0,price=master['price'],expected=available)
                purchases[key]['qty']+=left
                wo_alloc.append(dict(wo=wo['id'],item=item,source=source,qty=left,available=available,state='reserved'))
        route=[dict(x) for x in db.execute('SELECT * FROM routing WHERE product=? ORDER BY sequence',(wo['product'],))]
        require(bool(route),'공정 경로가 없습니다')
        candidate=fit(route,wo['qty'],wo['due'],floor,upper,used,capacities,True)
        method='backward';reasons=[]
        if candidate is None:
            candidate=fit(route,wo['qty'],floor,floor,upper,used,capacities,False)
            method='forward'
            require(candidate is not None,f'탐색기간 {horizon_days}일 내 실행 불가: '+wo['id'])
            empty=fit(route,wo['qty'],floor,floor,upper,{},capacities,False)
            without_material=fit(route,wo['qty'],asof,asof,upper,{},capacities,False)
            if floor>asof and empty and max(s['date'] for s in empty)>wo['due']:reasons.append('MATERIAL')
            if empty and max(s['date'] for s in candidate)>max(s['date'] for s in empty):reasons.append('CAPACITY')
            if without_material and max(s['date'] for s in without_material)>wo['due']:reasons.append('LEAD_TIME')
        for s in candidate:
            s.update(wo=wo['id'],frozen=0,completion_qty=0)
            used[(s['date'],s['center'])]+=s['minutes']
        start=min(s['date'] for s in candidate);finish=max(s['date'] for s in candidate)
        for a in wo_alloc:a['need_date']=start
        allocations.extend(wo_alloc);slots.extend(candidate)
        orders.append(dict(wo=wo['id'],order=wo['order_id'],due=wo['due'],start=start,finish=finish,material_ready=floor,method=method,reasons=reasons))
    # Consumed reservations remain historical; they do not reserve current physical stock.
    for r in db.execute('SELECT a.*,w.start_date FROM allocations a JOIN work_orders w ON w.id=a.wo WHERE w.start_date IS NOT NULL ORDER BY a.wo,a.item,a.source'):
        allocations.append(dict(wo=r['wo'],item=r['item'],source=r['source'],qty=r['qty'],available=r['start_date'],need_date=r['start_date'],state='consumed'))
    for wo in wos.values():
        lot=[s for s in slots if s['wo']==wo['id']]
        if lot:
            final=max(s['date'] for s in lot)
            last_center=db.execute('SELECT operation FROM routing WHERE product=? ORDER BY sequence DESC LIMIT 1',(wo['product'],)).fetchone()[0]
            target=[s for s in lot if s['date']==final and s['center']==last_center]
            require(len(target)==1,'로트 최종공정 계획 누락')
            target[0]['completion_qty']=wo['qty']
    for r in db.execute('SELECT p.*,d.status FROM po_lines p JOIN documents d ON d.id=p.po WHERE p.qty>p.received ORDER BY p.po,p.item'):
        assigned=sum(a['qty'] for a in allocations if a['source']==r['po'] and a['item']==r['item'] and a['state']=='reserved')
        if r['qty']-r['received']>assigned:
            warnings.append(dict(po=r['po'],item=r['item'],action='REVIEW_UNUSED_CONFIRMED',qty=r['qty']-r['received']-assigned))
    for order in orders:
        if 'MATERIAL' not in order['reasons']:continue
        for a in allocations:
            if a['wo']==order['wo'] and a['state']=='reserved' and a['source']!='STOCK' and a['available']==order['material_ready']:
                if db.execute('SELECT 1 FROM po_lines WHERE po=? AND item=? AND qty>received',(a['source'],a['item'])).fetchone():
                    warnings.append(dict(po=a['source'],item=a['item'],action='REVIEW_EXPEDITE_FOR_LATE_DEMAND',qty=a['qty'],wo=a['wo']))
    slots.sort(key=lambda s:(s['date'],s['wo'],s['center']))
    allocations.sort(key=lambda a:(a['need_date'],a['wo'],a['item'],a['source']))
    # Independently validate dated availability and cumulative reservation ceilings.
    for a in allocations:
        if a['state']=='reserved':require(a['available']<=a['need_date'],'필요일 이후 공급 할당')
    supplies.extend(dict(item=p['item'],source=p['po'],available=p['expected'],qty=p['qty']) for p in purchases.values())
    supplies.sort(key=lambda s:(s['available'],s['item'],s['source']))
    return dict(asof=asof,horizon_days=horizon_days,slots=slots,allocations=allocations,supplies=supplies,
                purchases=sorted(purchases.values(),key=lambda p:(p['po'],p['item'])),orders=orders,warnings=warnings)
