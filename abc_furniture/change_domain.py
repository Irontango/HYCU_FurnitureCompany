"""Order change command: original documents/events stay immutable; current projections change."""
import json
from datetime import date,datetime,timezone
from .advanced import AdvancedEngine
from .engine import encode
from .planner import fingerprint
from .accounting import require

SCHEMA='''
CREATE TABLE IF NOT EXISTS change_requests(id TEXT PRIMARY KEY,order_id TEXT NOT NULL,action TEXT NOT NULL,patch TEXT NOT NULL,reason TEXT NOT NULL,requester TEXT NOT NULL,status TEXT NOT NULL,requested_day TEXT NOT NULL,effective TEXT,approver TEXT,analysis TEXT,analysis_hash TEXT,order_version INTEGER NOT NULL,applied_event TEXT,plan_version INTEGER,error TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS change_audit(seq INTEGER PRIMARY KEY,request_id TEXT NOT NULL,day TEXT NOT NULL,wall_time TEXT NOT NULL,actor TEXT NOT NULL,action TEXT NOT NULL,before_state TEXT,after_state TEXT,detail TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS change_versions(order_id TEXT PRIMARY KEY,version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS change_tokens(token TEXT PRIMARY KEY,payload TEXT NOT NULL,result TEXT NOT NULL);
'''
BUSINESS_TABLES=('meta','events','documents','links','items','bom','routing','centers','order_lines','work_orders','requirements','mrp','allocations','po_lines','operations','movements','costs','completions','open_items','settlements','journal','periods','year_closes','plan','plan_versions','version_slots','version_allocations','purchase_proposals','plan_changes','allocation_changes','queue','delay_notices')

def rows(db,sql,args=()):return [dict(r) for r in db.execute(sql,args)]

def install(db):db.executescript(SCHEMA)

def business_hash(db,exclude_event=None):
    result={}
    for t in BUSINESS_TABLES:
        entries=rows(db,'SELECT * FROM '+t+' ORDER BY rowid')
        if t=='events' and exclude_event:entries=[r for r in entries if r['id']!=exclude_event]
        if t=='meta':entries=[r for r in entries if r['key']!='clock']
        result[t]=entries
    return fingerprint(result)

def audit(db,request,day,actor,action,before,after,detail):
    db.execute('INSERT INTO change_audit(request_id,day,wall_time,actor,action,before_state,after_state,detail) VALUES(?,?,?,?,?,?,?,?)',(request,day,datetime.now(timezone.utc).isoformat(),actor,action,before,after,encode(detail)))

def order_state(db,order):
    d=db.execute("SELECT * FROM documents WHERE id=? AND kind='order'",(order,)).fetchone();require(d is not None,'수주 문서를 찾을 수 없습니다: '+order)
    return dict(order=order,status=d['status'],original=json.loads(d['data']),lines=rows(db,'SELECT * FROM order_lines WHERE order_id=? ORDER BY id',(order,)),work_orders=rows(db,'SELECT w.* FROM work_orders w JOIN order_lines l ON l.id=w.line_id WHERE l.order_id=? ORDER BY w.id',(order,)),version=(db.execute('SELECT version FROM change_versions WHERE order_id=?',(order,)).fetchone() or [0])[0])

def eligible(db,order):
    s=order_state(db,order);require(s['status'] not in ('cancelled','shipped','closed','ready'),'변경 불가: 주문 상태 '+s['status'])
    for w in s['work_orders']:
        actual=db.execute('SELECT 1 FROM operations WHERE wo=?',(w['id'],)).fetchone()
        material=db.execute('SELECT 1 FROM movements WHERE wo=?',(w['id'],)).fetchone()
        require(not(w['start_date'] or actual or material),'변경 불가: '+w['id']+' 자재 투입/생산 실적 존재. 착수 후 변경은 보상 거래 설계가 필요합니다')
    require(bool(s['work_orders']),'자동계획 작업지시가 없는 고정 일정/미계획 주문은 지원하지 않습니다')
    return s

def validate_patch(state,action,patch):
    require(isinstance(patch,dict),'변경 내용은 JSON 객체여야 합니다')
    require(action in ('change','cancel'),'전체 변경 또는 전체 취소만 허용')
    require(set(patch)<= {'quantities','due'},'제품 변경·부분 취소 등 미지원 필드')
    if action=='cancel':require(not patch,'전체 취소에는 수량/납기 변경을 섞지 않습니다');return
    require(bool(patch),'변경 내용이 없습니다')
    qs=patch.get('quantities',{});require(isinstance(qs,dict),'수량은 주문행별 객체')
    known={l['id']:l['qty'] for l in state['lines']}
    require(set(qs)<=set(known),'등록되지 않은 주문행')
    require(all(type(q) is int and q>0 for q in qs.values()),'수량은 양의 정수; 0/부분 취소 미지원')
    if 'due' in patch:date.fromisoformat(patch['due'])
    require(any(q!=known[k] for k,q in qs.items()) or ('due' in patch and any(l['due']!=patch['due'] for l in state['lines'])),'실제 변경값이 없습니다')

class ChangeEngine(AdvancedEngine):
    def cmd_apply_change(self,data):
        r=self.one('SELECT * FROM change_requests WHERE id=?',(data['request'],))
        require(r['status']=='approved','승인된 요청만 적용 가능')
        require(self.day==r['effective'],'승인된 적용일과 불일치')
        require(business_hash(self.db,self.event)==r['analysis_hash'],'분석 후 업무 상태 변경: 재분석·재승인 필요')
        before=eligible(self.db,r['order_id']);require(before['version']==r['order_version'],'주문 버전 충돌')
        patch=json.loads(r['patch']);validate_patch(before,r['action'],patch)
        if 'due' in patch:require(patch['due']>=self.day,'적용일 이전의 새 납기 불가')
        for w in before['work_orders']:
            if r['action']=='cancel':
                self.db.execute('DELETE FROM allocations WHERE wo=?',(w['id'],));self.db.execute('DELETE FROM requirements WHERE wo=?',(w['id'],));self.status(w['id'],'cancelled')
            else:
                qty=patch.get('quantities',{}).get(w['line_id'],w['qty'])
                self.db.execute('UPDATE work_orders SET qty=? WHERE id=?',(qty,w['id']))
                self.db.execute('UPDATE order_lines SET qty=? WHERE id=?',(qty,w['line_id']))
                if 'due' in patch:self.db.execute('UPDATE order_lines SET due=? WHERE id=?',(patch['due'],w['line_id']))
                # Keep earliest existing commitments up to the changed requirement.
                # Only this unstarted order may release excess; other orders remain fixed.
                for b in self.rows('SELECT * FROM bom WHERE product=? ORDER BY component',(w['product'],)):
                    needed=b['qty']*qty
                    self.db.execute('UPDATE requirements SET qty=? WHERE wo=? AND item=?',(needed,w['id'],b['component']))
                    allocated=self.rows("SELECT a.*,CASE WHEN a.source='STOCK' THEN '0000' ELSE COALESCE((SELECT expected FROM po_lines p WHERE p.po=a.source AND p.item=a.item),'9999') END availability FROM allocations a WHERE wo=? AND item=? ORDER BY availability,source",(w['id'],b['component']))
                    for a in allocated:
                        kept=min(needed,a['qty']);needed-=kept
                        if kept:self.db.execute('UPDATE allocations SET qty=? WHERE wo=? AND item=? AND source=?',(kept,w['id'],b['component'],a['source']))
                        else:self.db.execute('DELETE FROM allocations WHERE wo=? AND item=? AND source=?',(w['id'],b['component'],a['source']))
        self.status(r['order_id'],'cancelled' if r['action']=='cancel' else 'planned')
        self.db.execute('INSERT INTO change_versions VALUES(?,?) ON CONFLICT(order_id) DO UPDATE SET version=excluded.version',(r['order_id'],before['version']+1))
        after=order_state(self.db,r['order_id'])
        self.create_document(r['id'],'order_change',r['order_id'],'applied',dict(before=before,after=after,reason=r['reason'],requester=r['requester'],approver=r['approver'],effective=self.day))
        self.cmd_replan(dict(reason='approved_change:'+r['id'],horizon_days=data.get('horizon_days',180)))
        version=int(self.one("SELECT value FROM meta WHERE key='active_version'")[0])
        self.db.execute("UPDATE change_requests SET status='applied',applied_event=?,plan_version=?,error='' WHERE id=?",(self.event,version,r['id']))
        audit(self.db,r['id'],self.day,'system','apply','approved','applied',dict(event=self.event,plan_version=version,before=before,after=after))
