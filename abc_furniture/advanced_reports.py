"""Versioned capacity/material projections and actual-ledger reports."""
import json
from collections import defaultdict
from datetime import date,timedelta
from pathlib import Path
from .reports import export,write_csv
from .accounting import profit,position,balances,require


def export_live(db,destination):
    root=Path(destination)
    base=export(db,root)
    def out(name,headings,sql,args=()):write_csv(root/name,headings,db.execute(sql,args))
    out('plan_versions.csv',['계획버전','기준일','발생원인','계획해시','이벤트'],
        'SELECT id,asof,trigger,digest,event_id FROM plan_versions ORDER BY id')
    out('plan_changes.csv',['버전','작업지시','이전시작','새시작','이전완료','새완료','영향구분','설명'],
        'SELECT * FROM plan_changes ORDER BY version,wo')
    out('allocation_changes.csv',['버전','작업지시','자재','이전할당','새할당','사유'],
        'SELECT * FROM allocation_changes ORDER BY version,wo,item')
    out('reservation_history.csv',['버전','작업지시','자재','공급원','예약수량','공급가능일','필요일','예약상태'],
        'SELECT * FROM version_allocations ORDER BY version,need_date,wo,item,source')
    out('purchase_proposals.csv',['버전','발주번호','자재','공급업체','수량','단가','입고예정','현재전환상태'],
        'SELECT * FROM purchase_proposals ORDER BY version,po,item')
    out('reservations_current.csv',['작업지시','자재','공급원','할당수량','현재상태','실제투입일'],
        "SELECT a.wo,a.item,a.source,a.qty,CASE WHEN w.start_date IS NOT NULL THEN 'consumed' ELSE 'reserved' END,w.start_date FROM allocations a JOIN work_orders w ON w.id=a.wo ORDER BY a.wo,a.item,a.source")
    out('delay_notices.csv',['통지이벤트','발주','자재','기존예정','변경예정','사유'],
        'SELECT * FROM delay_notices ORDER BY rowid')
    out('execution_queue.csv',['실행큐ID','계획버전','실행일','우선순위','유형','문서','명령데이터','현재상태','실행이벤트'],
        'SELECT * FROM queue ORDER BY version,date,rank,source,id')
    out('daily_plan.csv',['버전','작업지시','날짜','작업장','계획분','완료대수','고정여부'],
        'SELECT * FROM version_slots ORDER BY version,date,wo,center')
    # Retrospective comparison: actuals are intentionally current, each plan stays historical.
    actual_ops={(r['wo'],r['date'],r['center']):r['minutes'] for r in db.execute('SELECT wo,date,center,SUM(minutes) minutes FROM operations GROUP BY wo,date,center')}
    compare=[]
    for version in db.execute('SELECT id FROM plan_versions ORDER BY id'):
        planned={(r['wo'],r['date'],r['center']):r['minutes'] for r in db.execute('SELECT * FROM version_slots WHERE version=?',(version['id'],))}
        known_wos={k[0] for k in planned}
        keys=set(planned)|{k for k in actual_ops if k[0] in known_wos}
        for key in sorted(keys,key=lambda k:(k[1],k[0],k[2])):
            compare.append([version['id'],*key,planned.get(key,0),actual_ops.get(key,0),actual_ops.get(key,0)-planned.get(key,0)])
    write_csv(root/'version_plan_vs_actual.csv',['계획버전','작업지시','날짜','작업장','당시계획분','현재까지실적분','실적계획차이'],compare)
    latest=db.execute('SELECT * FROM plan_versions ORDER BY id DESC LIMIT 1').fetchone()
    fulfillment=[]
    if latest:
        for r in db.execute('SELECT l.*,w.id wo,w.complete_date,w.shipped_date FROM order_lines l JOIN work_orders w ON w.line_id=l.id ORDER BY l.order_id,l.id'):
            planned=db.execute('SELECT MAX(date) FROM version_slots WHERE version=? AND wo=?',(latest['id'],r['wo'])).fetchone()[0]
            planned_delay=max(0,(date.fromisoformat(planned)-date.fromisoformat(r['due'])).days) if planned else ''
            actual_delay=max(0,(date.fromisoformat(r['shipped_date'])-date.fromisoformat(r['due'])).days) if r['shipped_date'] else ''
            fulfillment.append([r['order_id'],r['id'],r['product'],r['qty'],r['due'],planned,r['complete_date'],r['shipped_date'],planned_delay,actual_delay])
    write_csv(root/'order_fulfillment.csv',['수주','행','제품','수량','고객약속납기','계획완료','실제완료','실제출하','계획지연일','실제지연일'],fulfillment)
    # Each version is a historical view, with actual material stock at its own as-of.
    projections=[];order_history=[];alerts=[];aggregates=defaultdict(lambda:[0,0])
    for v in db.execute('SELECT * FROM plan_versions ORDER BY id'):
        core=json.loads(v['core']);asof=v['asof'];flows=defaultdict(lambda:[0,0])
        reasons={r['wo']:r for r in core['orders']}
        for wo in sorted({s['wo'] for s in core['slots']}):
            lot=[s for s in core['slots'] if s['wo']==wo]
            line=db.execute('SELECT l.* FROM order_lines l JOIN work_orders w ON w.line_id=l.id WHERE w.id=?',(wo,)).fetchone()
            start=min(s['date'] for s in lot);finish=max(s['date'] for s in lot)
            info=reasons.get(wo,{})
            version_due=info.get('due',line['due'])
            order_history.append([v['id'],asof,line['order_id'],wo,version_due,start,finish,max(0,(date.fromisoformat(finish)-date.fromisoformat(version_due)).days),info.get('material_ready',''),info.get('method','FROZEN'),','.join(info.get('reasons',[]))])
        for warning in core['warnings']:alerts.append([v['id'],warning['po'],warning['item'],warning['action'],warning['qty']])
        items=[r[0] for r in db.execute("SELECT id FROM items WHERE kind='raw' ORDER BY id")]
        balances_qty={item:db.execute("SELECT COALESCE(SUM(qty),0) FROM movements m JOIN events e ON e.id=m.event_id WHERE m.location='RM' AND m.item=? AND e.rowid<=(SELECT rowid FROM events WHERE id=?)",(item,v['event_id'])).fetchone()[0] for item in items}
        # Proposal core captures the supply dates known at that moment, not later updates.
        for a in core['allocations']:
            if a['state']=='reserved':flows[(a['need_date'],a['item'])][1]+=a['qty']
        # Capture supply totals from the version core's immutable supply snapshot.
        for s in core['supplies']:
            if s['source']!='STOCK':flows[(s['available'],s['item'])][0]+=s['qty']
        endpoint=max([asof]+[s['date'] for s in core['slots'] if s['date']>=asof]+[d for d,_ in flows])
        cursor=date.fromisoformat(asof)
        while cursor.isoformat()<=endpoint:
            day=cursor.isoformat()
            for item in items:
                supply,demand=flows.get((day,item),(0,0));opening=balances_qty[item]
                closing=opening+supply-demand
                require(closing>=0,'계획 자재 투영 음수')
                projections.append([v['id'],asof,day,item,opening,supply,demand,closing]);balances_qty[item]=closing
            cursor+=timedelta(days=1)
        for s in core['slots']:
            y,w,_=date.fromisoformat(s['date']).isocalendar()
            for kind,period in [('일',s['date']),('주',f'{y}-W{w:02d}'),('월',s['date'][:7])]:
                a=aggregates[(v['id'],kind,period,s['center'])];a[0]+=s['minutes'];a[1]+=s['completion_qty']
    write_csv(root/'order_plan_history.csv',['버전','기준일','수주','작업지시','약속납기','계획시작','계획완료','계획지연일','자재준비일','계획방향','지연원인'],order_history)
    write_csv(root/'purchase_alerts.csv',['버전','발주','자재','변경검토사항','미할당수량'],alerts)
    write_csv(root/'material_projection.csv',['버전','계획기준일','날짜','자재','기초예상수량','입고예정수량','투입소요수량','기말예상수량'],projections)
    write_csv(root/'plan_aggregates.csv',['버전','구분','기간','작업장','계획분','완료대수'],[list(k)+v for k,v in sorted(aggregates.items())])
    # State at the simulation clock, including empty days at the end.
    clock=db.execute("SELECT value FROM meta WHERE key='clock'").fetchone()[0]
    p=position(db,clock);b=balances(db,clock)
    actual_rows=[r for r in fulfillment if r[7]]
    ontime=sum(r[9]==0 for r in actual_rows)
    summary=f'''# ABC 가구 v2 복수 주문 실행 결과\n\n- 운영기간: {db.execute("SELECT MIN(day) FROM daily_runs").fetchone()[0]} ~ {clock}\n- 출하 주문: {len(actual_rows)}건 (납기준수 {ontime}건, 지연 {len(actual_rows)-ontime}건)\n- 계획 버전: {db.execute('SELECT COUNT(*) FROM plan_versions').fetchone()[0]}개\n- 누적 매출: {-balances(db,clock,clock[:4]+'-01-01',True)['SALES']:,}원\n- 누적 순이익: {profit(db,clock[:4]+'-01-01',clock):,}원\n- 현금: {b['CASH']:,}원\n- 자산: {p['assets']:,}원 / 부채·자본: {p['liabilities']+p['equity']:,}원\n\n약속 납기는 수정하지 않습니다. 계획 버전별 투영은 당시 알려진 정보만 사용합니다. 출하 조기완료는 허용하며 지연일은 max(0,출하일-약속납기)입니다.\n'''
    (root/'SUMMARY.md').write_text(summary,encoding='utf-8')
    return summary
