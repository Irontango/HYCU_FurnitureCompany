"""Domain commands. No scenario-specific quantities, dates or target balances."""
import json
from datetime import date
from .accounting import require, post, balances, position, split_amount
from .calendar import workday, add_workdays, due_date, month_end, previous_month


def encode(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'))


class Engine:
    def __init__(self, db):
        self.db=db
        self.event=None
        self.day=None

    def rows(self, query, args=()):
        return self.db.execute(query,args).fetchall()

    def one(self, query, args=()):
        row=self.db.execute(query,args).fetchone()
        require(row is not None,'대상 데이터가 없습니다')
        return row

    def config(self):
        return json.loads(self.one("SELECT value FROM meta WHERE key='config'")[0])

    def document(self, identity):
        return self.one('SELECT * FROM documents WHERE id=?',(identity,))

    def create_document(self, identity, kind, parent, status, data):
        self.db.execute('INSERT INTO documents VALUES(?,?,?,?,?,?)',
                        (identity,kind,parent,status,encode(data),self.event))
        self.link(identity,'created')

    def link(self, identity, relation='references'):
        self.db.execute('INSERT INTO links VALUES(?,?,?)',(self.event,relation,identity))

    def status(self, identity, status):
        self.db.execute('UPDATE documents SET status=? WHERE id=?',(status,identity))
        self.link(identity,'state_change')

    def stock(self, location, item=None, lot=None, day=None):
        query='SELECT COALESCE(SUM(qty),0),COALESCE(SUM(amount),0) FROM movements WHERE location=?'
        args=[location]
        if item is not None: query+=' AND item=?'; args.append(item)
        if lot is not None: query+=' AND lot=?'; args.append(lot)
        if day is not None: query+=' AND date<=?'; args.append(day)
        return tuple(self.db.execute(query,args).fetchone())

    def move(self, location, item, lot, qty, amount, wo=None):
        self.db.execute('INSERT INTO movements(event_id,date,location,item,lot,qty,amount,wo) VALUES(?,?,?,?,?,?,?,?)',
                        (self.event,self.day,location,item,lot,qty,amount,wo))
        q,a=self.stock(location,item,lot)
        require(q>=0 and a>=0,'음수 재고 수량 또는 평가액')

    def cost(self, wo, category, amount):
        self.db.execute('INSERT INTO costs(event_id,date,wo,category,amount) VALUES(?,?,?,?,?)',
                        (self.event,self.day,wo,category,amount))

    def journal(self, lines):
        post(self.db,self.event,self.day,lines)

    def cash_check(self):
        require(balances(self.db,self.day)['CASH']>=0,'현금 부족')

    def execute(self, event):
        """Idempotency checks precede closed-period checks, so safe replay is possible."""
        require(set(('id','date','kind','source','data'))<=event.keys(),'이벤트 필드 누락')
        date.fromisoformat(event['date'])
        payload=encode(event)
        previous=self.db.execute('SELECT payload FROM events WHERE id=?',(event['id'],)).fetchone()
        if previous:
            require(previous[0]==payload,'같은 이벤트 ID에 다른 요청을 사용할 수 없습니다')
            return False
        require(not self.db.in_transaction,'중첩 업무 트랜잭션은 지원하지 않습니다')
        try:
            self.db.execute('BEGIN IMMEDIATE')
            latest=self.db.execute('SELECT MAX(date) FROM events').fetchone()[0]
            require(latest is None or event['date']>=latest,'과거일자 소급 실행 금지')
            closed=self.db.execute('SELECT 1 FROM periods WHERE month=?',(event['date'][:7],)).fetchone()
            require(not closed or event['kind']=='year_close','마감기간 전기 금지')
            reversal=event['data'].get('reversal_of')
            if reversal:
                require(event['kind']=='reverse','역분개 참조는 reverse 명령에서만 허용')
                self.one('SELECT id FROM events WHERE id=?',(reversal,))
                require(not self.rows('SELECT id FROM events WHERE reversal_of=?',(reversal,)),'이미 역분개됨')
            self.event,self.day=event['id'],event['date']
            self.db.execute('INSERT INTO events VALUES(?,?,?,?,?,?)',
                (self.event,self.day,event['kind'],event['source'],payload,event['data'].get('reversal_of')))
            handler=getattr(self,'cmd_'+event['kind'],None)
            require(handler is not None,'알 수 없는 명령')
            self.before_command(event)
            handler(event['data'])
            self.after_command(event)
            if event['kind']!='opening': self.cash_check()
            self.validate()
            self.db.execute('INSERT INTO snapshots VALUES(?,?,?)',(self.event,self.day,encode(self.snapshot())))
            self.db.commit()
            return True
        except Exception:
            self.db.rollback()
            raise

    def before_command(self, event):
        pass

    def after_command(self, event):
        pass

    def cmd_opening(self, data):
        require(not self.rows('SELECT * FROM meta'),'이미 초기화되었습니다')
        cfg=data['config']
        for key in ('cash','equipment','monthly_depreciation','labor_per_minute','overhead_per_minute','payment_days'):
            require(type(cfg[key]) is int and cfg[key]>=0,'기준정보 금액·기간은 0 이상 정수')
        require(cfg['overhead_per_minute']>0,'예정 간접비율은 양수')
        for details in cfg['items'].values():
            require(type(details['price']) is int and details['price']>0,'품목 단가는 양의 정수 원')
            require(type(details.get('initial_qty',0)) is int and details.get('initial_qty',0)>=0,'초기 수량 오류')
            require(type(details.get('lead',0)) is int and details.get('lead',0)>=0,'리드타임 오류')
        require(all(type(x) is int and x>0 for x in cfg['capacity'].values()),'작업장 능력은 양의 정수 분')
        require(all(type(x) is int and x>0 for row in cfg['bom'].values() for x in row.values()),'BOM 수량 오류')
        require(all(type(x) is int and x>0 for row in cfg['routing'].values() for x in row.values()),'공정 소요시간 오류')
        self.db.execute('INSERT INTO meta VALUES(?,?)',('config',encode(cfg)))
        for center,capacity in cfg['capacity'].items():
            self.db.execute('INSERT INTO centers VALUES(?,?)',(center,capacity))
        raw_total=0
        for item,details in cfg['items'].items():
            self.db.execute('INSERT INTO items VALUES(?,?,?,?,?,?,?)',
                (item,details['name'],details['kind'],details['unit'],details['price'],details.get('supplier'),details.get('lead',0)))
            qty=details.get('initial_qty',0)
            if qty:
                require(details['kind']=='raw','초기 완제품은 이번 모형에서 제외')
                amount=qty*details['price']; raw_total+=amount
                self.move('RM',item,item,qty,amount)
        for product,components in cfg['bom'].items():
            for component,qty in components.items():
                self.db.execute('INSERT INTO bom VALUES(?,?,?)',(product,component,qty))
        for product,operations in cfg['routing'].items():
            for seq,(operation,minutes) in enumerate(operations.items(),1):
                self.db.execute('INSERT INTO routing VALUES(?,?,?,?)',(product,operation,seq,minutes))
        self.create_document(data['document'],'opening',None,'posted',{})
        total=cfg['cash']+cfg['equipment']+raw_total
        self.journal([('CASH',cfg['cash'],0),('RM',raw_total,0),('EQUIPMENT',cfg['equipment'],0),('CAPITAL',0,total)])

    def cmd_order(self, data):
        require(data['customer'] in self.config()['customers'],'미등록 고객')
        self.create_document(data['order'],'order',None,'confirmed',data)
        for line in data['lines']:
            require(type(line['qty']) is int and line['qty']>0,'수주 수량 오류')
            item=self.one('SELECT * FROM items WHERE id=?',(line['product'],))
            require(item['kind']=='finished','완제품 수주만 허용')
            require(data['due']>=self.day,'수주 납기 오류')
            self.db.execute('INSERT INTO order_lines VALUES(?,?,?,?,?,?)',
                (line['id'],data['order'],line['product'],line['qty'],item['price'],data['due']))

    def cmd_plan(self, data):
        order=self.document(data['order'])
        require(order['status']=='confirmed','계획은 최초 확정 주문에만 생성; 자동 재계획은 후속 범위')
        for schedule in data['work_orders']:
            line=self.one('SELECT * FROM order_lines WHERE id=?',(schedule['line'],))
            require(line['order_id']==data['order'],'계획 주문행 불일치')
            operations=schedule['operations']
            route=self.rows('SELECT * FROM routing WHERE product=? ORDER BY sequence',(line['product'],))
            require(len(operations)==len(route),'계획 공정 누락')
            prev=None
            for op,r in zip(operations,route):
                require(op['center']==r['operation'] and workday(op['date']),'계획 공정·근무일 오류')
                require(op['date']>=self.day and (prev is None or op['date']>prev),'계획 선후관계 오류')
                minutes=line['qty']*r['minutes']
                used=self.db.execute('SELECT COALESCE(SUM(minutes),0) FROM plan WHERE date=? AND center=?',(op['date'],op['center'])).fetchone()[0]
                cap=self.one('SELECT capacity FROM centers WHERE id=?',(op['center'],))[0]
                require(used+minutes<=cap,'계획 능력 초과')
                prev=op['date']
            require(prev<=line['due'],'계획 납기 초과')
            wo=schedule['id']
            self.create_document(wo,'work_order',data['order'],'released',{'line':line['id']})
            self.db.execute('INSERT INTO work_orders(id,line_id,product,qty) VALUES(?,?,?,?)',(wo,line['id'],line['product'],line['qty']))
            for i,(op,r) in enumerate(zip(operations,route)):
                self.db.execute('INSERT INTO plan(wo,date,center,minutes,completion_qty) VALUES(?,?,?,?,?)',
                    (wo,op['date'],op['center'],line['qty']*r['minutes'],line['qty'] if i==len(route)-1 else 0))
            for bom in self.rows('SELECT * FROM bom WHERE product=?',(line['product'],)):
                self.db.execute('INSERT INTO requirements VALUES(?,?,?,?)',(wo,bom['component'],bom['qty']*line['qty'],operations[0]['date']))
        require(len(data['work_orders'])==len(self.rows('SELECT * FROM order_lines WHERE order_id=?',(data['order'],))),'전 주문행을 계획해야 합니다')
        for row in self.rows('SELECT item,SUM(qty) gross FROM requirements GROUP BY item ORDER BY item'):
            available=self.stock('RM',row['item'])[0]
            self.db.execute('INSERT INTO mrp VALUES(?,?,?,?)',(row['item'],row['gross'],available,max(0,row['gross']-available)))
            remaining=available
            for req in self.rows('SELECT * FROM requirements WHERE item=? ORDER BY need_date,wo',(row['item'],)):
                qty=min(remaining,req['qty'])
                if qty:
                    self.db.execute('INSERT INTO allocations VALUES(?,?,?,?)',(req['wo'],row['item'],'STOCK',qty))
                    remaining-=qty
        self.status(data['order'],'planned')

    def cmd_purchase(self, data):
        require(workday(self.day),'발주 근무일 오류')
        require(data['supplier'] in self.config()['suppliers'],'미등록 공급업체')
        self.create_document(data['po'],'purchase',data['order'],'released',data)
        self.link(data['order'],'demand_origin')
        for item in data['items']:
            master=self.one('SELECT * FROM items WHERE id=?',(item,))
            require(master['supplier']==data['supplier'],'자재 공급업체 불일치')
            mrp=self.one('SELECT * FROM mrp WHERE item=?',(item,))
            existing=self.db.execute('SELECT COALESCE(SUM(qty),0) FROM po_lines WHERE item=?',(item,)).fetchone()[0]
            qty=mrp['shortage']-existing
            require(qty>0,'발주 부족량 없음 또는 중복 발주')
            expected=add_workdays(self.day,master['lead'])
            self.db.execute('INSERT INTO po_lines(po,item,qty,price,expected) VALUES(?,?,?,?,?)',
                            (data['po'],item,qty,master['price'],expected))
            remain=qty
            for req in self.rows('SELECT * FROM requirements WHERE item=? ORDER BY need_date,wo',(item,)):
                assigned=self.db.execute('SELECT COALESCE(SUM(qty),0) FROM allocations WHERE wo=? AND item=?',(req['wo'],item)).fetchone()[0]
                need=min(remain,req['qty']-assigned)
                if need:
                    require(expected<=req['need_date'],'입고예정이 자재 필요일보다 늦습니다')
                    self.db.execute('INSERT INTO allocations VALUES(?,?,?,?)',(req['wo'],item,data['po'],need))
                    remain-=need
            require(remain==0,'수요·공급 할당 불일치')

    def cmd_receipt(self, data):
        require(workday(self.day),'입고 근무일 오류')
        po=self.document(data['po'])
        require(po['status']=='released','입고 가능한 발주 상태가 아닙니다')
        self.create_document(data['receipt'],'receipt',data['po'],'posted',{})
        total=0
        for line in self.rows('SELECT * FROM po_lines WHERE po=?',(data['po'],)):
            require(self.day>=line['expected'],'발주 리드타임 이전 입고 금지')
            qty=line['qty']-line['received']; amount=qty*line['price']
            require(qty>0,'입고 잔량 없음')
            self.move('RM',line['item'],line['item'],qty,amount)
            self.db.execute('UPDATE po_lines SET received=qty WHERE po=? AND item=?',(data['po'],line['item']))
            total+=amount
        partner=json.loads(po['data'])['supplier']
        self.db.execute('INSERT INTO open_items VALUES(?,?,?,?,?,?,?)',(data['receipt'],'AP',data['po'],partner,total,due_date(self.day,self.config()['payment_days']),self.event))
        self.journal([('RM',total,0),('AP',0,total)])
        self.status(data['po'],'received')

    def cmd_issue(self, data):
        require(workday(self.day),'투입 근무일 오류')
        wo=self.one('SELECT * FROM work_orders WHERE id=?',(data['wo'],))
        require(self.document(wo['id'])['status']=='released','이미 투입되었거나 미승인 작업지시')
        total=0
        for req in self.rows('SELECT * FROM requirements WHERE wo=? ORDER BY item',(wo['id'],)):
            assigned=self.db.execute('SELECT COALESCE(SUM(qty),0) FROM allocations WHERE wo=? AND item=?',(wo['id'],req['item'])).fetchone()[0]
            require(assigned==req['qty'],'자재 예약 불충분')
            qty,amount=self.stock('RM',req['item'])
            # Only stock-backed allocations of other demands restrict physical stock;
            # all purchased allocations are stock-backed once their PO is received.
            reserved_other=0
            for a in self.rows('SELECT a.* FROM allocations a JOIN work_orders w ON w.id=a.wo WHERE a.item=? AND a.wo!=? AND w.start_date IS NULL',(req['item'],wo['id'])):
                if a['source']=='STOCK' or self.document(a['source'])['status'] in ('received','closed'):
                    reserved_other+=a['qty']
            require(qty-reserved_other>=req['qty'],'자재 부족 또는 다른 주문 예약 침해')
            for a in self.rows("SELECT * FROM allocations WHERE wo=? AND item=? AND source!='STOCK'",(wo['id'],req['item'])):
                require(self.document(a['source'])['status'] in ('received','closed'),'예약 자재 미입고')
            used=amount if qty==req['qty'] else amount*req['qty']//qty
            self.move('RM',req['item'],req['item'],-req['qty'],-used,wo['id'])
            total+=used
        self.move('WIP',wo['product'],wo['id'],wo['qty'],total,wo['id'])
        self.cost(wo['id'],'material',total)
        self.journal([('WIP',total,0),('RM',0,total)])
        self.db.execute('UPDATE work_orders SET start_date=? WHERE id=?',(self.day,wo['id']))
        self.status(wo['id'],'started')
        order=self.one('SELECT order_id FROM order_lines WHERE id=?',(wo['line_id'],))[0]
        self.status(order,'in_production')

    def cmd_operation(self, data):
        require(workday(self.day),'작업 근무일 오류')
        wo=self.one('SELECT * FROM work_orders WHERE id=?',(data['wo'],))
        require(wo['start_date'] is not None and not wo['complete_date'],'투입 후 미완료 작업지시만 실적 가능')
        require(self.document(wo['id'])['status']!='hold','검사 보류 상태')
        route=self.one('SELECT * FROM routing WHERE product=? AND operation=?',(wo['product'],data['center']))
        expected=wo['qty']*route['minutes']
        done=self.db.execute('SELECT COALESCE(SUM(minutes),0) FROM operations WHERE wo=? AND center=?',(wo['id'],data['center'])).fetchone()[0]
        minutes=data.get('minutes',expected-done)
        require(type(minutes) is int and 0<minutes<=expected-done,'실적시간 초과 또는 잘못된 실적')
        prev=self.db.execute('SELECT * FROM routing WHERE product=? AND sequence=?',(wo['product'],route['sequence']-1)).fetchone()
        if prev:
            r=self.one('SELECT COALESCE(SUM(minutes),0) minutes,MAX(date) finish FROM operations WHERE wo=? AND center=?',(wo['id'],prev['operation']))
            require(r['minutes']==wo['qty']*prev['minutes'] and r['finish']<self.day,'공정 역전 또는 동일일 다음 공정 시작 금지')
        cap=self.one('SELECT capacity FROM centers WHERE id=?',(data['center'],))[0]
        used=self.db.execute('SELECT COALESCE(SUM(minutes),0) FROM operations WHERE date=? AND center=?',(self.day,data['center'])).fetchone()[0]
        require(used+minutes<=cap,'작업장 일일 능력 초과')
        passed=data.get('passed',True)
        require(type(passed) is bool,'검사 결과는 bool')
        self.db.execute('INSERT INTO operations VALUES(?,?,?,?,?,?)',(self.event,self.day,wo['id'],data['center'],minutes,int(passed)))
        labor=minutes*self.config()['labor_per_minute']; oh=minutes*self.config()['overhead_per_minute']
        self.cost(wo['id'],'labor',labor); self.cost(wo['id'],'overhead',oh)
        self.move('WIP',wo['product'],wo['id'],0,labor+oh,wo['id'])
        self.journal([('WIP',labor+oh,0),('CASH',0,labor),('OH_APPLIED',0,oh)])
        status='hold' if not passed else ('assembled' if route['sequence']==1 and done+minutes==expected else 'inspected' if route['sequence']==2 and done+minutes==expected else self.document(wo['id'])['status'])
        self.status(wo['id'],status)

    def cmd_complete(self, data):
        require(workday(self.day),'완제품 입고 근무일 오류')
        wo=self.one('SELECT * FROM work_orders WHERE id=?',(data['wo'],))
        require(not wo['complete_date'] and self.document(wo['id'])['status']!='hold','완료 불가 상태')
        for route in self.rows('SELECT * FROM routing WHERE product=?',(wo['product'],)):
            done=self.db.execute('SELECT COALESCE(SUM(minutes),0) FROM operations WHERE wo=? AND center=? AND passed=1',(wo['id'],route['operation'])).fetchone()[0]
            require(done==wo['qty']*route['minutes'],'전 공정 합격·완료 필요')
        qty,amount=self.stock('WIP',wo['product'],wo['id'])
        require(qty==wo['qty'] and amount>0,'재공 잔액 오류')
        self.move('WIP',wo['product'],wo['id'],-qty,-amount,wo['id'])
        self.move('FG',wo['product'],wo['id'],qty,amount,wo['id'])
        self.db.execute('INSERT INTO completions VALUES(?,?,?,?,?)',(wo['id'],self.event,self.day,qty,amount))
        self.db.execute('UPDATE work_orders SET complete_date=? WHERE id=?',(self.day,wo['id']))
        self.journal([('FG',amount,0),('WIP',0,amount)])
        self.status(wo['id'],'completed')
        order=self.one('SELECT order_id FROM order_lines WHERE id=?',(wo['line_id'],))[0]
        incomplete=self.rows('SELECT w.id FROM work_orders w JOIN order_lines l ON l.id=w.line_id WHERE l.order_id=? AND w.complete_date IS NULL',(order,))
        if not incomplete: self.status(order,'ready')

    def cmd_ship(self, data):
        order=self.document(data['order'])
        require(order['status']=='ready','전량 완료 후 출하 가능')
        require('qty' not in data,'부분·초과 출하 수량 지정 미지원')
        self.create_document(data['shipment'],'shipment',order['id'],'posted',{})
        revenue=cost=0
        for line in self.rows('SELECT * FROM order_lines WHERE order_id=? ORDER BY id',(order['id'],)):
            wo=self.one('SELECT * FROM work_orders WHERE line_id=?',(line['id'],))
            qty,amount=self.stock('FG',line['product'],wo['id'])
            require(qty==line['qty'],'출하 재고 부족 또는 초과')
            self.move('FG',line['product'],wo['id'],-qty,-amount,wo['id'])
            revenue+=line['qty']*line['price']; cost+=amount
            self.db.execute('UPDATE work_orders SET shipped_date=? WHERE id=?',(self.day,wo['id']))
            self.link(wo['id'],'shipped_lot')
        customer=json.loads(order['data'])['customer']
        self.db.execute('INSERT INTO open_items VALUES(?,?,?,?,?,?,?)',(data['shipment'],'AR',order['id'],customer,revenue,due_date(self.day,self.config()['payment_days']),self.event))
        self.journal([('AR',revenue,0),('SALES',0,revenue),('COGS',cost,0),('FG',0,cost)])
        self.status(order['id'],'shipped')

    def outstanding(self, open_id, day=None):
        item=self.one('SELECT * FROM open_items WHERE id=?',(open_id,))
        total=self.db.execute('SELECT COALESCE(SUM(s.amount),0) FROM settlements s JOIN events e ON e.id=s.event_id WHERE s.open_id=? AND e.date<=?',(open_id,day or self.day or '9999-12-31')).fetchone()[0]
        return item['amount']-total

    def cmd_settle(self, data):
        item=self.one('SELECT * FROM open_items WHERE id=?',(data['open_item'],))
        require(self.day>=item['due'],'만기 이전 결제는 이번 모형에서 허용하지 않습니다')
        amount=self.outstanding(item['id'])
        require(amount>0,'이미 결제 완료')
        require('amount' not in data or data['amount']==amount,'부분·초과 결제 미지원')
        self.db.execute('INSERT INTO settlements VALUES(?,?,?)',(self.event,item['id'],amount))
        if item['kind']=='AP': self.journal([('AP',amount,0),('CASH',0,amount)])
        else: self.journal([('CASH',amount,0),('AR',0,amount)])
        self.status(item['document_id'],'closed')
        self.link(item['document_id'],'settlement')

    def depreciation(self):
        cfg=self.config()
        net=balances(self.db,self.day)['EQUIPMENT']+balances(self.db,self.day)['ACC_DEP']
        return min(cfg['monthly_depreciation'],max(0,net))

    def cmd_close(self, data):
        month=self.day[:7]
        require(self.day==month_end(month),'월말 날짜만 결산 가능')
        require(not self.rows('SELECT * FROM periods WHERE month=?',(month,)),'이미 마감된 월')
        opening=self.one("SELECT MIN(date) FROM events WHERE kind='opening'")[0][:7]
        require(month==opening or bool(self.rows('SELECT * FROM periods WHERE month=?',(previous_month(month),))),'전월 미마감')
        dep=self.depreciation()
        minutes=self.db.execute('SELECT COALESCE(SUM(minutes),0) FROM operations WHERE date LIKE ?',(month+'%',)).fetchone()[0]
        applied=minutes*self.config()['overhead_per_minute']
        extra=data.get('extra_cash_overhead',0)
        require(type(extra) is int and extra>=0,'추가 간접비는 0 이상 정수')
        if minutes:
            cash=max(0,applied-dep)+extra; actual=dep+cash
            self.journal([('OH_CONTROL',actual,0),('CASH',0,cash),('ACC_DEP',0,dep)])
            self.journal([('OH_APPLIED',applied,0),('OH_CONTROL',0,applied)])
            difference=actual-applied
            if difference:
                weights=[(r['wo'],r['amount']) for r in self.rows("SELECT wo,SUM(amount) amount FROM costs WHERE date LIKE ? AND category='overhead' GROUP BY wo ORDER BY wo",(month+'%',))]
                for wo_id,part in split_amount(difference,weights):
                    if not part: continue
                    wo=self.one('SELECT * FROM work_orders WHERE id=?',(wo_id,))
                    target='COGS' if wo['shipped_date'] else 'FG' if wo['complete_date'] else 'WIP'
                    self.cost(wo_id,'overhead_adjustment',part)
                    if target!='COGS': self.move(target,wo['product'],wo_id,0,part,wo_id)
                    if wo['complete_date']:
                        self.db.execute('UPDATE completions SET cost=cost+? WHERE wo=?',(part,wo_id))
                    self.journal([(target,part,0),('OH_CONTROL',0,part)] if part>0 else [('OH_CONTROL',-part,0),(target,0,-part)])
        else:
            if dep+extra:
                self.journal([('IDLE',dep+extra,0),('ACC_DEP',0,dep),('CASH',0,extra)])
        self.db.execute('INSERT INTO periods VALUES(?,?)',(month,self.event))

    def cmd_year_close(self, data):
        year=self.day[:4]
        require(self.day==year+'-12-31','연말일만 이익 대체 가능')
        require(len(self.rows('SELECT * FROM periods WHERE month LIKE ?',(year+'%',)))==12,'12개월 마감 필요')
        require(not self.rows('SELECT * FROM year_closes WHERE year=?',(year,)),'이미 연말 대체 완료')
        b=balances(self.db,self.day)
        from .accounting import ACCOUNTS
        lines=[]
        for account,(_,kind) in ACCOUNTS.items():
            if kind in ('income','expense') and b[account]:
                value=b[account]
                lines.append((account,max(0,-value),max(0,value)))
        net=sum(d-c for _,d,c in lines)
        if net: lines.append(('RETAINED',max(0,-net),max(0,net)))
        if lines: self.journal(lines)
        self.db.execute('INSERT INTO year_closes VALUES(?,?)',(year,self.event))

    def cmd_expense(self, data):
        """Explicit miscellaneous expense; only for learning corrections, not base scenario."""
        amount=data['amount']; require(type(amount) is int and amount>0,'비용 정수 금액 필요')
        self.journal([('OTHER_EXPENSE',amount,0),('CASH',0,amount)])

    def cmd_reverse(self, data):
        original=self.one('SELECT * FROM events WHERE id=?',(data['reversal_of'],))
        require(original['kind'] in ('expense','settle'),'역분개는 비용·결제만 지원; 재고 관련 거래는 보상 업무 설계 필요')
        require(not self.rows('SELECT * FROM events WHERE reversal_of=? AND id!=?',(original['id'],self.event)),'이미 역분개됨')
        journal=self.rows('SELECT * FROM journal WHERE event_id=?',(original['id'],))
        self.journal([(r['account'],r['credit'],r['debit']) for r in journal])
        if original['kind']=='settle':
            settlement=self.one('SELECT * FROM settlements WHERE event_id=?',(original['id'],))
            self.db.execute('INSERT INTO settlements VALUES(?,?,?)',(self.event,settlement['open_id'],-settlement['amount']))
            item=self.one('SELECT * FROM open_items WHERE id=?',(settlement['open_id'],))
            self.status(item['document_id'],'received' if item['kind']=='AP' else 'shipped')

    def snapshot(self):
        return {'balances':balances(self.db,self.day), 'position':position(self.db,self.day),
                'stock':{loc:{'qty':self.stock(loc,day=self.day)[0],'amount':self.stock(loc,day=self.day)[1]} for loc in ('RM','WIP','FG')},
                'raw_qty':{r['id']:self.stock('RM',r['id'],day=self.day)[0] for r in self.rows("SELECT * FROM items WHERE kind='raw' ORDER BY id")}}

    def validate(self):
        day=self.day or '9999-12-31'
        b=balances(self.db,day)
        require(sum(b.values())==0,'시산표 불일치')
        for location in ('RM','WIP','FG'):
            require(self.stock(location,day=day)[1]==b[location],location+' 보조부·원장 불일치')
        for kind in ('AR','AP'):
            subtotal=0
            for r in self.rows('SELECT o.* FROM open_items o JOIN events e ON e.id=o.event_id WHERE o.kind=? AND e.date<=?',(kind,day)):
                amount=self.outstanding(r['id'],day)
                require(0<=amount<=r['amount'],'채권·채무 미결금액 오류')
                subtotal+=amount
            require(subtotal==(b[kind] if kind=='AR' else -b[kind]),kind+' 보조부·원장 불일치')
        require(not self.rows('SELECT event_id FROM journal GROUP BY event_id HAVING SUM(debit)!=SUM(credit)'),'개별 전표 불일치')
        p=position(self.db,day)
        require(p['assets']==p['liabilities']+p['equity'],'재무상태표 불일치')
        return True
