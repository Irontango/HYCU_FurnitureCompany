"""Read models on a prefix-only DB. Amounts always come from the existing ledger."""
import csv
import json
import tempfile
from datetime import date,timedelta
from pathlib import Path
from .accounting import ACCOUNTS,balances,profit,position
from .calendar import month_end
from .reports import export
from .advanced_reports import export_live


def rows(db,sql,args=()):return [dict(r) for r in db.execute(sql,args)]


def reports(db,scenario):
    with tempfile.TemporaryDirectory() as directory:
        (export_live if scenario.get('mode')=='live' else export)(db,directory)
        result={}
        for path in Path(directory).glob('*.csv'):
            with path.open(encoding='utf-8-sig') as f:result[path.name]=list(csv.DictReader(f))
        return result


def read_view(db,scenario,asof):
    b=balances(db,asof);p=position(db,asof)
    cfg=json.loads(db.execute("SELECT value FROM meta WHERE key='config'").fetchone()[0])
    orders=[];counts=dict(received=0,waiting=0,in_production=0,ready=0,shipped=0,paid=0)
    for doc in db.execute("SELECT * FROM documents WHERE kind='order' ORDER BY id"):
        data=json.loads(doc['data']);lines=[]
        for r in db.execute('SELECT l.*,w.id wo,w.start_date,w.complete_date,w.shipped_date FROM order_lines l LEFT JOIN work_orders w ON w.line_id=l.id WHERE l.order_id=? ORDER BY l.id',(doc['id'],)):
            line=dict(r)
            line['planned_finish']=db.execute('SELECT MAX(date) FROM plan WHERE wo=?',(r['wo'],)).fetchone()[0] if r['wo'] else None
            lines.append(line)
        finishes=[r['planned_finish'] for r in lines if r['planned_finish']]
        shipments=[r['shipped_date'] for r in lines if r['shipped_date']]
        planned=max(finishes) if len(finishes)==len(lines) else None
        shipped=max(shipments) if len(shipments)==len(lines) else None
        overdue=max(0,(date.fromisoformat(asof)-date.fromisoformat(data['due'])).days) if not shipped else 0
        delay=max(0,(date.fromisoformat(shipped)-date.fromisoformat(data['due'])).days) if shipped else None
        forecast_delay=max(0,(date.fromisoformat(planned)-date.fromisoformat(data['due'])).days) if planned else None
        orders.append(dict(order=doc['id'],customer=data['customer'],customer_name=cfg['customers'][data['customer']],due=data['due'],status=doc['status'],planned_finish=planned,shipped=shipped,delay=delay,forecast_delay=forecast_delay,overdue=overdue,qty=sum(r['qty'] for r in lines),lines=lines))
        counts['received']+=1
        if doc['status'] in ('confirmed','planned'):counts['waiting']+=1
        elif doc['status']=='in_production':counts['in_production']+=1
        elif doc['status']=='ready':counts['ready']+=1
        elif doc['status']=='shipped':counts['shipped']+=1
        elif doc['status']=='closed':counts['paid']+=1
    delivered=[o for o in orders if o['shipped']]
    ontime=sum(o['delay']==0 for o in delivered)
    versions=rows(db,'SELECT id,asof,trigger FROM plan_versions ORDER BY id') if scenario.get('mode')=='live' else []
    if versions:
        latest=versions[-1]['id'];core=json.loads(db.execute('SELECT core FROM plan_versions WHERE id=?',(latest,)).fetchone()[0])
        slots=rows(db,'SELECT s.*,w.product FROM version_slots s JOIN work_orders w ON w.id=s.wo ORDER BY s.version,s.date,s.wo,s.center')
        risks={a['item'] for a in core['allocations'] if a['state']=='reserved' and a['available']>asof and not db.execute('SELECT start_date FROM work_orders WHERE id=?',(a['wo'],)).fetchone()[0]}
    else:
        slots=rows(db,'SELECT 1 version,p.*,w.product,0 frozen FROM plan p JOIN work_orders w ON w.id=p.wo ORDER BY p.date,p.wo,p.center')
        risks=set()
        for a in db.execute("SELECT a.item,a.source FROM allocations a JOIN work_orders w ON w.id=a.wo WHERE w.start_date IS NULL AND a.source!='STOCK'"):
            doc=db.execute('SELECT status FROM documents WHERE id=?',(a['source'],)).fetchone()
            if doc and doc[0] not in ('received','closed'):risks.add(a['item'])
        if slots:versions=[dict(id=1,asof=scenario['start'],trigger='fixed_scenario')]
    operations=rows(db,'SELECT * FROM operations ORDER BY date,wo,center')
    purchase=db.execute('SELECT COALESCE(SUM(qty*price),0) FROM po_lines').fetchone()[0]
    centers=[];cursor=date.fromisoformat(scenario['start']);workdays=0
    while cursor.isoformat()<=asof:
        workdays+=int(cursor.weekday()<5);cursor+=timedelta(days=1)
    for r in db.execute('SELECT * FROM centers ORDER BY id'):
        used=sum(o['minutes'] for o in operations if o['center']==r['id'])
        centers.append(dict(center=r['id'],daily_capacity=r['capacity'],capacity=workdays*r['capacity'],actual_minutes=used))
    month=scenario['start'][:7];financials=[];trial=[]
    while month<=asof[:7]:
        end=min(month_end(month),asof);start=month+'-01';bal=balances(db,end);pos=position(db,end)
        movement=balances(db,end,start,True)
        closed=bool(db.execute('SELECT 1 FROM periods WHERE month=?',(month,)).fetchone())
        financials.append(dict(month=month,through=end,state='결산' if closed else '잠정',sales=-movement['SALES'],cogs=movement['COGS'],idle=movement['IDLE'],profit=profit(db,start,end),cash=bal['CASH'],raw=bal['RM'],wip=bal['WIP'],fg=bal['FG'],ar=bal['AR'],ap=-bal['AP'],equipment=bal['EQUIPMENT']+bal['ACC_DEP'],assets=pos['assets'],liabilities=pos['liabilities'],equity=pos['equity']))
        opening=balances(db,(date.fromisoformat(start)-timedelta(days=1)).isoformat())
        for account,(name,_) in ACCOUNTS.items():
            debit,credit=db.execute('SELECT COALESCE(SUM(debit),0),COALESCE(SUM(credit),0) FROM journal WHERE account=? AND date BETWEEN ? AND ?',(account,start,end)).fetchone()
            trial.append(dict(month=month,account=account,name=name,opening=opening[account],debit=debit,credit=credit,closing=bal[account]))
        y,m=map(int,month.split('-'));month=f'{y+1}-01' if m==12 else f'{y}-{m+1:02d}'
    journal=rows(db,'SELECT j.*,e.source,e.kind,e.reversal_of FROM journal j JOIN events e ON e.id=j.event_id ORDER BY j.id')
    for r in journal:r['account_name']=ACCOUNTS[r['account']][0]
    tables=reports(db,scenario)
    summary=dict(asof=asof,start=scenario['start'],sales=-balances(db,asof,scenario['start'],True)['SALES'],cogs=balances(db,asof,scenario['start'],True)['COGS'],profit=profit(db,scenario['start'],asof),cash=b['CASH'],raw=b['RM'],wip=b['WIP'],fg=b['FG'],ar=b['AR'],ap=-b['AP'],assets=p['assets'],equity=p['equity'],liabilities=p['liabilities'],purchase=purchase,delivered=len(delivered),ontime=ontime,ontime_rate=f'{100*ontime/len(delivered):.1f}%' if delivered else '미출하',late=len(delivered)-ontime,total_delay=sum(o['delay'] for o in delivered),material_risk_items=len(risks),counts=counts)
    return dict(summary=summary,orders=orders,versions=versions,slots=slots,operations=operations,financials=financials,trial=trial,journal=journal,events=rows(db,'SELECT id,date,kind,source,payload FROM events ORDER BY date,rowid'),documents=rows(db,'SELECT * FROM documents ORDER BY rowid'),tables=tables,centers=centers,balances=b)


def trace(db,order):
    """Shared PO journals are shown whole, explicitly not allocated-order expenses."""
    documents={order}
    documents.update(r[0] for r in db.execute('SELECT w.id FROM work_orders w JOIN order_lines l ON l.id=w.line_id WHERE l.order_id=?',(order,)))
    for wo in list(documents):
        documents.update(r[0] for r in db.execute("SELECT source FROM allocations WHERE wo=? AND source!='STOCK'",(wo,)))
    changed=True
    while changed:
        old=len(documents)
        for r in db.execute('SELECT id,parent FROM documents'):
            if r['parent'] in documents:documents.add(r['id'])
        changed=len(documents)!=old
    events=set()
    for r in db.execute('SELECT id,source FROM events'):
        if r['source'] in documents:events.add(r['id'])
    for r in db.execute('SELECT event_id,document_id FROM links'):
        if r['document_id'] in documents:events.add(r['event_id'])
    for r in db.execute('SELECT s.event_id,o.document_id FROM settlements s JOIN open_items o ON o.id=s.open_id'):
        if r['document_id'] in documents:events.add(r['event_id'])
    return dict(documents=sorted(documents),events=sorted(events))
