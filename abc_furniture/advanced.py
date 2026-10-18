"""v2 commands reuse v1 inventory, production, shipment and accounting services."""
import json
from collections import defaultdict
from datetime import date
from .engine import Engine,encode
from .accounting import require
from .calendar import workday,add_workdays
from .planner import build,fingerprint


class AdvancedEngine(Engine):
    def set_meta(self,key,value):
        self.db.execute('INSERT INTO meta VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',(key,str(value)))

    def before_command(self,event):
        queue_id=event['data'].get('_queue')
        if queue_id:
            dirty=self.db.execute("SELECT value FROM meta WHERE key='plan_dirty'").fetchone()
            require(not dirty or dirty[0]=='0','새 정보 반영을 위한 재계획 필요')
            q=self.one('SELECT * FROM queue WHERE id=?',(queue_id,))
            require(q['status']=='pending','교체되거나 완료된 실행 이벤트')
            require(q['date']==self.day and q['kind']==event['kind'] and q['source']==event['source'],'실행 큐 명령 불일치')
            clean={k:v for k,v in event['data'].items() if k!='_queue'}
            require(encode(clean)==q['data'],'큐 데이터 변경 금지')

    def after_command(self,event):
        queue_id=event['data'].get('_queue')
        if queue_id:
            self.db.execute("UPDATE queue SET status='done',executed_event=? WHERE id=?",(self.event,queue_id))

    def cmd_order(self,data):
        super().cmd_order(data)
        for line in self.rows('SELECT * FROM order_lines WHERE order_id=? ORDER BY id',(data['order'],)):
            wo='WO-'+line['id']
            self.create_document(wo,'work_order',data['order'],'released',{'line':line['id']})
            self.db.execute('INSERT INTO work_orders(id,line_id,product,qty) VALUES(?,?,?,?)',(wo,line['id'],line['product'],line['qty']))
            for bom in self.rows('SELECT * FROM bom WHERE product=? ORDER BY component',(line['product'],)):
                self.db.execute('INSERT INTO requirements VALUES(?,?,?,?)',(wo,bom['component'],bom['qty']*line['qty'],self.day))
        self.set_meta('plan_dirty',1)

    def cmd_supply_delay(self,data):
        po=self.document(data['po'])
        require(po['kind']=='purchase' and po['status']=='released','미입고 확정발주만 지연 통지 가능')
        require(data['expected']>=self.day and workday(data['expected']),'새 입고예정일 오류')
        for row in self.rows('SELECT * FROM po_lines WHERE po=?',(data['po'],)):
            require(data['expected']>=row['expected'],'지연 명령으로 앞당김 금지')
            self.db.execute('INSERT INTO delay_notices VALUES(?,?,?,?,?,?)',(self.event,data['po'],row['item'],row['expected'],data['expected'],data.get('reason','supplier_delay')))
        self.db.execute('UPDATE po_lines SET expected=? WHERE po=?',(data['expected'],data['po']))
        self.link(data['po'],'delay_notice')
        self.set_meta('plan_dirty',1)

    def cmd_seed_purchase(self,data):
        """Known confirmed supply, useful for isolated tests and initial pipelines."""
        require(workday(self.day),'발주 근무일 오류')
        require(data['supplier'] in self.config()['suppliers'],'미등록 공급업체')
        self.create_document(data['po'],'purchase',None,'released',data)
        for line in data['lines']:
            item=self.one('SELECT * FROM items WHERE id=?',(line['item'],))
            require(item['supplier']==data['supplier'],'공급업체 불일치')
            require(type(line['qty']) is int and line['qty']>0,'발주 수량 오류')
            expected=data.get('expected',add_workdays(self.day,item['lead']))
            require(expected>=add_workdays(self.day,item['lead']) and workday(expected),'발주 납기 오류')
            self.db.execute('INSERT INTO po_lines(po,item,qty,price,expected) VALUES(?,?,?,?,?)',(data['po'],item['id'],line['qty'],item['price'],expected))
        self.set_meta('plan_dirty',1)

    def cmd_replan(self,data):
        core=build(self.db,self.day,data.get('horizon_days',180))
        digest=fingerprint(core)
        previous=self.db.execute('SELECT * FROM plan_versions ORDER BY id DESC LIMIT 1').fetchone()
        if previous and previous['digest']==digest:
            self.set_meta('plan_dirty',0)
            return
        version=(previous['id']+1) if previous else 1
        self.db.execute('INSERT INTO plan_versions VALUES(?,?,?,?,?,?)',
            (version,self.day,data.get('reason','manual'),digest,encode(core),self.event))
        old=json.loads(previous['core']) if previous else dict(slots=[],allocations=[])
        self.record_changes(version,old,core,data.get('delayed_po'))
        # Supersede only unexecuted proposals/commands. Immutable facts never change.
        self.db.execute("UPDATE queue SET status='superseded' WHERE status='pending'")
        self.db.execute("UPDATE documents SET status='superseded' WHERE kind='planned_purchase' AND status='planned'")
        self.db.execute("UPDATE purchase_proposals SET status='superseded' WHERE status='planned'")
        self.db.execute('DELETE FROM plan')
        for row in core['slots']:
            self.db.execute('INSERT INTO version_slots VALUES(?,?,?,?,?,?,?)',(version,row['wo'],row['date'],row['center'],row['minutes'],row['completion_qty'],row['frozen']))
            self.db.execute('INSERT INTO plan(wo,date,center,minutes,completion_qty) VALUES(?,?,?,?,?)',(row['wo'],row['date'],row['center'],row['minutes'],row['completion_qty']))
        self.db.execute('DELETE FROM allocations')
        for a in core['allocations']:
            self.db.execute('INSERT INTO allocations VALUES(?,?,?,?)',(a['wo'],a['item'],a['source'],a['qty']))
            self.db.execute('INSERT INTO version_allocations VALUES(?,?,?,?,?,?,?,?)',(version,a['wo'],a['item'],a['source'],a['qty'],a['available'],a['need_date'],a['state']))
        for po in sorted({p['po'] for p in core['purchases']}):
            supplier=next(p['supplier'] for p in core['purchases'] if p['po']==po)
            existing=self.db.execute('SELECT * FROM documents WHERE id=?',(po,)).fetchone()
            if existing:
                require(existing['kind']=='planned_purchase' and existing['status']=='superseded','구매제안 식별자 충돌')
                self.db.execute('UPDATE documents SET status=?,data=? WHERE id=?',('planned',encode({'supplier':supplier,'version':version}),po))
                self.link(po,'revised_proposal')
            else:
                self.create_document(po,'planned_purchase',None,'planned',{'supplier':supplier,'version':version})
        for p in core['purchases']:
            self.db.execute('INSERT INTO purchase_proposals VALUES(?,?,?,?,?,?,?,?)',(version,p['po'],p['item'],p['supplier'],p['qty'],p['price'],p['expected'],'planned'))
        for row in core['orders']:
            self.db.execute('UPDATE requirements SET need_date=? WHERE wo=?',(row['start'],row['wo']))
            if self.document(row['order'])['status']=='confirmed':self.status(row['order'],'planned')
        self.db.execute('DELETE FROM mrp')
        for r in self.rows('SELECT item,SUM(r.qty) gross FROM requirements r JOIN work_orders w ON w.id=r.wo WHERE w.start_date IS NULL GROUP BY item'):
            shortage=sum(p['qty'] for p in core['purchases'] if p['item']==r['item'])
            self.db.execute('INSERT INTO mrp VALUES(?,?,?,?)',(r['item'],r['gross'],self.stock('RM',r['item'])[0],shortage))
        self.enqueue(version,core)
        self.set_meta('active_version',version)
        self.set_meta('plan_dirty',0)

    def record_changes(self,version,old,new,delayed_po):
        def by_wo(core):
            result=defaultdict(list)
            for s in core['slots']:result[s['wo']].append(s)
            return result
        older,newer=by_wo(old),by_wo(new)
        direct={a['wo'] for a in old['allocations'] if a['source']==delayed_po and a['state']=='reserved'}
        for wo in sorted(set(older)|set(newer)):
            before=older.get(wo,[]);after=newer.get(wo,[])
            start=lambda rows:min((r['date'] for r in rows),default=None)
            finish=lambda rows:max((r['date'] for r in rows),default=None)
            canonical=lambda rows:[(r['date'],r['center'],r['minutes']) for r in rows]
            changed=canonical(before)!=canonical(after)
            impact='DIRECT_MATERIAL' if wo in direct else 'NEW_ORDER' if not before else 'CAPACITY_PROPAGATION' if changed else 'UNCHANGED'
            detail={'delayed_po':delayed_po,'schedule_changed':changed}
            self.db.execute('INSERT INTO plan_changes VALUES(?,?,?,?,?,?,?,?)',(version,wo,start(before),start(after),finish(before),finish(after),impact,encode(detail)))
        def allocations(core):
            result=defaultdict(list)
            for a in core['allocations']:result[(a['wo'],a['item'])].append([a['source'],a['qty'],a['available'],a['need_date'],a['state']])
            return result
        a,b=allocations(old),allocations(new)
        for wo,item in sorted(set(a)|set(b)):
            left,right=sorted(a.get((wo,item),[])),sorted(b.get((wo,item),[]))
            if left!=right:
                self.db.execute('INSERT INTO allocation_changes VALUES(?,?,?,?,?,?)',(version,wo,item,encode(left),encode(right),'supply_delay' if wo in direct else 'reallocation_or_consumption'))

    def enqueue(self,version,core):
        def put(day,rank,kind,source,data):
            require(day>=self.day,'과거 실행 큐 생성 금지')
            identity=f'Q-{version:04d}-'+fingerprint([day,kind,source,data])[:16]
            self.db.execute('INSERT INTO queue VALUES(?,?,?,?,?,?,?,?,?)',(identity,version,day,rank,kind,source,encode(data),'pending',None))
        grouped=defaultdict(list)
        for s in core['slots']:grouped[s['wo']].append(s)
        projected={}
        for wo,slots in sorted(grouped.items()):
            row=self.one('SELECT * FROM work_orders WHERE id=?',(wo,))
            if row['shipped_date']:continue
            finish=row['complete_date'] or max(s['date'] for s in slots)
            projected[wo]=finish
            if not row['start_date']:put(min(s['date'] for s in slots),10,'issue',wo,{'wo':wo})
            for s in slots:
                done=self.db.execute('SELECT COALESCE(SUM(minutes),0) FROM operations WHERE wo=? AND date=? AND center=?',(wo,s['date'],s['center'])).fetchone()[0]
                remaining=s['minutes']-done
                if remaining:
                    put(s['date'],20,'operation',wo,{'wo':wo,'center':s['center'],'minutes':remaining})
            if not row['complete_date']:put(finish,30,'complete',wo,{'wo':wo})
        for order in self.rows("SELECT * FROM documents WHERE kind='order' AND status NOT IN ('shipped','closed','cancelled') ORDER BY id"):
            wos=self.rows('SELECT w.* FROM work_orders w JOIN order_lines l ON l.id=w.line_id WHERE l.order_id=?',(order['id'],))
            require(all(w['id'] in projected for w in wos),'전량 출하계획에 작업 누락')
            finish=max(max(self.day,projected[w['id']]) for w in wos)
            put(finish,40,'ship',order['id'],{'order':order['id'],'shipment':'SH-'+order['id']})

    def cmd_release(self,data):
        require(workday(self.day),'발주 근무일 오류')
        version=data['version']
        rows=self.rows("SELECT * FROM purchase_proposals WHERE version=? AND status='planned' ORDER BY po,item",(version,))
        for po in sorted({r['po'] for r in rows}):
            document=self.document(po)
            require(document['status']=='planned','구매제안 상태 오류')
            self.db.execute("UPDATE documents SET kind='purchase',status='released' WHERE id=?",(po,))
            self.link(po,'proposal_to_confirmed')
        for p in rows:
            require(p['expected']>=add_workdays(self.day,self.one('SELECT lead FROM items WHERE id=?',(p['item'],))[0]),'구매제안 전환 지연: 재계획 필요')
            self.db.execute('INSERT INTO po_lines(po,item,qty,price,expected) VALUES(?,?,?,?,?)',(p['po'],p['item'],p['qty'],p['price'],p['expected']))
        self.db.execute("UPDATE purchase_proposals SET status='released' WHERE version=? AND status='planned'",(version,))

    def validate(self):
        super().validate()
        # Only unconsumed allocations reserve physical/future supply.
        active=self.rows('SELECT a.* FROM allocations a JOIN work_orders w ON w.id=a.wo WHERE w.start_date IS NULL')
        totals=defaultdict(int)
        for a in active:totals[(a['item'],a['source'])]+=a['qty']
        for (item,source),qty in totals.items():
            if source=='STOCK':available=self.stock('RM',item)[0]
            else:
                doc=self.document(source)
                if doc['kind']=='planned_purchase':
                    r=self.one("SELECT qty FROM purchase_proposals WHERE po=? AND item=? AND status='planned'",(source,item));available=r['qty']
                else:
                    r=self.one('SELECT qty,received FROM po_lines WHERE po=? AND item=?',(source,item))
                    available=r['qty']
                    # Received PO remains reserved until replanning normalizes it to STOCK.
            require(qty<=available,'예약 공급 초과 할당')
        # Stock plus already received allocations must fit actual physical inventory.
        physical=defaultdict(int)
        for a in active:
            if a['source']=='STOCK' or self.document(a['source'])['status'] in ('received','closed'):
                physical[a['item']]+=a['qty']
        for item,qty in physical.items():require(qty<=self.stock('RM',item)[0],'물리 재고 예약 초과')
        return True
