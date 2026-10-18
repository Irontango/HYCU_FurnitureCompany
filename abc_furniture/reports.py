"""UTF-8 BOM CSV reports from ledgers, never from scenario target balances."""
import csv
import json
from pathlib import Path
from datetime import date,timedelta
from collections import defaultdict
from .accounting import ACCOUNTS,balances,profit,position
from .calendar import month_end


def write_csv(path, headings, rows):
    with path.open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.writer(stream); writer.writerow(headings); writer.writerows(rows)


def export(db, destination):
    root=Path(destination);root.mkdir(parents=True,exist_ok=True)
    def out(name,heads,query,args=()):
        write_csv(root/name,heads,db.execute(query,args))
    out('events.csv',['이벤트ID','날짜','유형','원인문서','역분개원전표','요청데이터'],
        'SELECT id,date,kind,source,reversal_of,payload FROM events ORDER BY date,rowid')
    out('document_links.csv',['이벤트ID','관계','문서ID','문서유형','상위문서','현재상태'],
        'SELECT l.event_id,l.relation,d.id,d.kind,d.parent,d.status FROM links l JOIN documents d ON d.id=l.document_id ORDER BY l.rowid')
    out('documents.csv',['문서ID','유형','상위문서','현재상태','생성이벤트','데이터'],
        'SELECT id,kind,parent,status,event_id,data FROM documents ORDER BY rowid')
    out('demand_supply.csv',['작업지시','자재','공급원(STOCK=초기재고)','할당수량'],
        'SELECT wo,item,source,qty FROM allocations ORDER BY wo,item,source')
    out('mrp.csv',['자재','총소요량','초기가용량','구매부족량'],
        'SELECT item,gross,available,shortage FROM mrp ORDER BY item')
    out('inventory_movements.csv',['이동ID','이벤트ID','날짜','위치','품목','로트','수량증감','금액증감','작업지시'],
        'SELECT * FROM movements ORDER BY id')
    out('inventory_balances.csv',['위치','품목','로트','기말수량','기말금액'],
        'SELECT location,item,lot,SUM(qty),SUM(amount) FROM movements GROUP BY location,item,lot ORDER BY location,item,lot')
    out('cost_entries.csv',['원가ID','이벤트ID','날짜','작업지시','원가구분','금액'],
        'SELECT * FROM costs ORDER BY id')
    out('work_order_costs.csv',['작업지시','제품','수량','자재비','노무비','예정간접비','간접비정산','총원가'],
        "SELECT w.id,w.product,w.qty,COALESCE(SUM(CASE WHEN c.category='material' THEN c.amount ELSE 0 END),0),COALESCE(SUM(CASE WHEN c.category='labor' THEN c.amount ELSE 0 END),0),COALESCE(SUM(CASE WHEN c.category='overhead' THEN c.amount ELSE 0 END),0),COALESCE(SUM(CASE WHEN c.category='overhead_adjustment' THEN c.amount ELSE 0 END),0),COALESCE(SUM(c.amount),0) FROM work_orders w LEFT JOIN costs c ON c.wo=w.id GROUP BY w.id ORDER BY w.id")
    out('journals.csv',['행ID','이벤트ID','날짜','계정','차변','대변','원인문서','유형','역분개원전표'],
        'SELECT j.*,e.source,e.kind,e.reversal_of FROM journal j JOIN events e ON e.id=j.event_id ORDER BY j.id')
    out('operations.csv',['이벤트ID','날짜','작업지시','작업장','작업분','검사합격'],
        'SELECT * FROM operations ORDER BY date,rowid')
    out('open_items.csv',['미결항목','구분','문서','거래처','최초금액','만기','결제합계','잔액'],
        'SELECT o.id,o.kind,o.document_id,o.partner,o.amount,o.due,COALESCE(SUM(s.amount),0),o.amount-COALESCE(SUM(s.amount),0) FROM open_items o LEFT JOIN settlements s ON s.open_id=o.id GROUP BY o.id')
    fulfillment=[]
    for r in db.execute('SELECT l.*,w.complete_date,w.shipped_date FROM order_lines l LEFT JOIN work_orders w ON w.line_id=l.id ORDER BY l.id'):
        delay=(date.fromisoformat(r['shipped_date'])-date.fromisoformat(r['due'])).days if r['shipped_date'] else ''
        fulfillment.append([r['order_id'],r['id'],r['product'],r['qty'],r['due'],r['complete_date'],r['shipped_date'],delay])
    write_csv(root/'order_fulfillment.csv',['수주','수주행','제품','수량','약속납기','완료일','출하일','납기차이일(양수=지연)'],fulfillment)
    snapshots=[]
    for r in db.execute('SELECT * FROM snapshots ORDER BY rowid'):
        s=json.loads(r['state']);b=s['balances']
        snapshots.append([r['event_id'],r['date'],b['CASH'],b['RM'],b['WIP'],b['FG'],b['AR'],-b['AP'],s['stock']['WIP']['qty'],s['stock']['FG']['qty']])
    write_csv(root/'event_balances.csv',['이벤트','날짜','현금','원자재','재공품','완제품','매출채권','매입채무','재공대수','완제품대수'],snapshots)
    months=[r[0] for r in db.execute('SELECT month FROM periods ORDER BY month')]
    trial=[];statements=[]
    for month in months:
        start=month+'-01';end=month_end(month)
        closing=balances(db,end)
        # Strict previous-day cutoff, so first-day transactions are not opening balances.
        opening=balances(db,(date.fromisoformat(start)-timedelta(days=1)).isoformat())
        for a,(name,_) in ACCOUNTS.items():
            totals=db.execute('SELECT COALESCE(SUM(debit),0),COALESCE(SUM(credit),0) FROM journal WHERE account=? AND date BETWEEN ? AND ?',(a,start,end)).fetchone()
            trial.append([month,a,name,opening[a],totals[0],totals[1],closing[a],max(0,closing[a]),max(0,-closing[a])])
        operating=balances(db,end,start,True);p=position(db,end)
        statements.append([month,-operating['SALES'],operating['COGS'],operating['IDLE'],operating['OTHER_EXPENSE'],profit(db,start,end),closing['CASH'],closing['RM'],closing['WIP'],closing['FG'],closing['AR'],closing['EQUIPMENT']+closing['ACC_DEP'],-closing['AP'],-closing['CAPITAL'],-closing['RETAINED'],p['unclosed_profit'],p['assets'],p['liabilities']+p['equity']])
    write_csv(root/'monthly_trial_balance.csv',['월','계정','계정명','기초차변순잔액','당월차변','당월대변','기말차변순잔액','기말차변잔액','기말대변잔액'],trial)
    write_csv(root/'monthly_financials.csv',['월','매출','매출원가','유휴비용','기타비용','순이익','현금','원자재','재공품','완제품','매출채권','설비순액','매입채무','자본금','이익잉여금','미대체누적손익','자산합계','부채자본합계'],statements)
    # One daily plan source is independently aggregated to calendar month and ISO week.
    aggregates=defaultdict(lambda:[0,0,0,0])
    def periods(day):
        y,w,_=date.fromisoformat(day).isocalendar()
        return [('월',day[:7]),('주',f'{y}-W{w:02d}')]
    for r in db.execute('SELECT p.*,w.product FROM plan p JOIN work_orders w ON w.id=p.wo'):
        for kind,key in periods(r['date']):
            a=aggregates[(kind,key,r['product'],r['center'])];a[0]+=r['minutes'];a[2]+=r['completion_qty']
    for r in db.execute('SELECT o.*,w.product FROM operations o JOIN work_orders w ON w.id=o.wo'):
        for kind,key in periods(r['date']): aggregates[(kind,key,r['product'],r['center'])][1]+=r['minutes']
    for r in db.execute('SELECT c.*,w.product FROM completions c JOIN work_orders w ON w.id=c.wo'):
        for kind,key in periods(r['date']): aggregates[(kind,key,r['product'],'K')][3]+=r['qty']
    rows=[list(k)+v+[v[1]-v[0],v[3]-v[2]] for k,v in sorted(aggregates.items())]
    write_csv(root/'plan_vs_actual.csv',['구분','기간','제품','작업장','계획분','실적분','계획완료대수','실적완료대수','시간차이','수량차이'],rows)
    end=db.execute('SELECT MAX(date) FROM events').fetchone()[0]
    year=end[:4];p=position(db,end);b=balances(db,end)
    begin=db.execute('SELECT MIN(date) FROM events').fetchone()[0]
    current=date.fromisoformat(begin);daily=[];capacity=defaultdict(lambda:[0,0,0])
    centers=list(db.execute('SELECT id,capacity FROM centers ORDER BY id'))
    planned={(r['date'],r['center']):r['total'] for r in db.execute('SELECT date,center,SUM(minutes) total FROM plan GROUP BY date,center')}
    actual={(r['date'],r['center']):r['total'] for r in db.execute('SELECT date,center,SUM(minutes) total FROM operations GROUP BY date,center')}
    while current.isoformat()<=end:
        day=current.isoformat();state=balances(db,day);pos=position(db,day)
        daily.append([day]+[state[a] for a in ('CASH','RM','WIP','FG','AR')]+[-state['AP'],state['OH_CONTROL']+state['OH_APPLIED'],pos['assets'],pos['liabilities']+pos['equity']])
        for center in centers:
            for kind,key in periods(day):
                a=capacity[(kind,key,center['id'])]
                a[0]+=center['capacity'] if current.weekday()<5 else 0
                a[1]+=planned.get((day,center['id']),0)
                a[2]+=actual.get((day,center['id']),0)
        current+=timedelta(days=1)
    write_csv(root/'daily_balances.csv',['날짜','현금','원자재','재공품','완제품','채권','채무','간접비미정산차변순액','자산합계(간접비미정산포함)','부채자본합계'],daily)
    write_csv(root/'capacity.csv',['구분','기간','작업장','가용분','계획분','실적분','계획여유분','실적여유분'],[list(k)+v+[v[0]-v[1],v[0]-v[2]] for k,v in sorted(capacity.items())])
    summary=f'''# 실행 결과\n\n최종 거래일: {end}\n\n- 연도 누적 매출: {-balances(db,end,year+'-01-01',True)['SALES']:,}원\n- 연도 누적 순이익: {profit(db,year+'-01-01',end):,}원\n- 현금: {b['CASH']:,}원\n- 자산: {p['assets']:,}원\n- 부채·자본: {p['liabilities']+p['equity']:,}원\n\n월별 시산표의 12월 잔액은 연말대체 후입니다. 손익계산서는 연말대체 전의 영업거래만 집계합니다.\nCSV는 UTF-8 BOM 형식입니다. 원장 금액은 정수 원이며 위치별 수량은 제품 대수 또는 부품 개수이므로 이종 품목 수량 합계는 해석에 주의하세요.\n'''
    (root/'SUMMARY.md').write_text(summary,encoding='utf-8')
    return summary
