"""Read-only service projections; estimated values never post revenue."""
import json
from collections import defaultdict
from datetime import date
from .accounting import balances,profit,position
from .change_domain import rows,order_state

def snapshot(db):
    orders=[]
    for r in db.execute("SELECT id FROM documents WHERE kind='order' ORDER BY id"):
        s=order_state(db,r['id']);wos=s['work_orders'];finishes=[];ships=[]
        for w in wos:
            finish=db.execute('SELECT MAX(date) FROM plan WHERE wo=?',(w['id'],)).fetchone()[0]
            if finish:finishes.append(finish)
            if w['shipped_date']:ships.append(w['shipped_date'])
        due=s['lines'][0]['due'];finish=max(finishes) if len(finishes)==len(wos) else None
        shipped=max(ships) if len(ships)==len(wos) else None
        orders.append(dict(order=s['order'],status=s['status'],version=s['version'],original_due=s['original']['due'],due=due,qty=sum(l['qty'] for l in s['lines']),planned=finish,shipped=shipped,forecast_delay=max(0,(date.fromisoformat(finish)-date.fromisoformat(due)).days) if finish else None,actual_delay=max(0,(date.fromisoformat(shipped)-date.fromisoformat(due)).days) if shipped else None,estimated_sales=sum(l['qty']*l['price'] for l in s['lines']) if s['status']!='cancelled' else 0,lines=s['lines'],work_orders=wos))
    reserved=defaultdict(int);confirmed=[]
    for a in db.execute('SELECT a.* FROM allocations a JOIN work_orders w ON w.id=a.wo WHERE w.start_date IS NULL'):
        reserved[(a['item'],a['source'])]+=a['qty']
    for p in db.execute('SELECT p.*,d.status FROM po_lines p JOIN documents d ON d.id=p.po ORDER BY p.po,p.item'):
        outstanding=p['qty']-p['received'];assigned=reserved[(p['item'],p['po'])]
        confirmed.append(dict(po=p['po'],item=p['item'],qty=p['qty'],received=p['received'],expected=p['expected'],status=p['status'],unassigned_future=max(0,outstanding-assigned) if outstanding else 0))
    material=[]
    for r in db.execute("SELECT id,price FROM items WHERE kind='raw' ORDER BY id"):
        stock=db.execute("SELECT COALESCE(SUM(qty),0) FROM movements WHERE location='RM' AND item=?",(r['id'],)).fetchone()[0]
        assigned=reserved[(r['id'],'STOCK')]
        for a in db.execute("SELECT a.qty FROM allocations a JOIN work_orders w ON w.id=a.wo JOIN documents d ON d.id=a.source WHERE a.item=? AND w.start_date IS NULL AND d.status IN ('received','closed')",(r['id'],)):assigned+=a['qty']
        gross=db.execute('SELECT COALESCE(SUM(qty),0) FROM requirements WHERE item=?',(r['id'],)).fetchone()[0]
        material.append(dict(item=r['id'],stock=stock,reserved_physical=assigned,unreserved_stock=stock-assigned,gross_requirement=gross,proposed_buy=db.execute("SELECT COALESCE(SUM(qty),0) FROM purchase_proposals WHERE item=? AND status='planned'",(r['id'],)).fetchone()[0]))
    return dict(orders=orders,materials=material,reservations=rows(db,'SELECT * FROM allocations ORDER BY wo,item,source'),purchases=rows(db,"SELECT * FROM purchase_proposals WHERE status='planned' ORDER BY po,item"),confirmed=confirmed,capacity=rows(db,'SELECT p.date,p.center,c.capacity,SUM(p.minutes) planned_minutes FROM plan p JOIN centers c ON c.id=p.center GROUP BY p.date,p.center ORDER BY p.date,p.center'),plan_version=(db.execute("SELECT value FROM meta WHERE key='active_version'").fetchone() or [None])[0])

def impact(before,after):
    a={o['order']:o for o in before['orders']};b={o['order']:o for o in after['orders']};changes=[]
    for order in sorted(a):
        keys=('status','qty','due','planned','forecast_delay','estimated_sales')
        diff={k:dict(before=a[order][k],after=b[order][k]) for k in keys if a[order][k]!=b[order][k]}
        changes.append(dict(order=order,changed=bool(diff),changes=diff))
    return dict(before=before,after=after,order_changes=changes,proposed_purchase_before=sum(p['qty']*p['price'] for p in before['purchases']),proposed_purchase_after=sum(p['qty']*p['price'] for p in after['purchases']))

def view(db,clock):
    result=snapshot(db);b=balances(db,clock);p=position(db,clock)
    result.update(clock=clock,finance=dict(balances=b,profit=profit(db,clock[:4]+'-01-01',clock),**p),requests=rows(db,'SELECT * FROM change_requests ORDER BY rowid'),audit=rows(db,'SELECT * FROM change_audit ORDER BY seq'),events=rows(db,'SELECT * FROM events ORDER BY rowid'),documents=rows(db,'SELECT * FROM documents ORDER BY rowid'),journal=rows(db,'SELECT * FROM journal ORDER BY id'),costs=rows(db,'SELECT * FROM costs ORDER BY id'),queue=rows(db,'SELECT * FROM queue ORDER BY version,date,rank,id'),versions=rows(db,'SELECT id,asof,trigger,event_id FROM plan_versions ORDER BY id'),movements=rows(db,'SELECT * FROM movements ORDER BY id'))
    return result
