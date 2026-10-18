"""Online, non-anticipating daily simulation. Future input is not passed to planner."""
from datetime import date,timedelta
import json
from .advanced import AdvancedEngine
from .advanced_db import install
from .accounting import require
from .engine import encode
from .planner import fingerprint
from .calendar import workday,month_end


def event(identity,day,kind,source,**data):
    return dict(id=identity,date=day,kind=kind,source=source,data=data)


def run_live(db,scenario,until=None,engine_class=None,after_news=None):
    install(db)
    engine=(engine_class or AdvancedEngine)(db)
    digest=fingerprint(scenario)
    old=db.execute("SELECT value FROM meta WHERE key='live_scenario_hash'").fetchone()
    require(old is None or old[0]==digest,'재개 시나리오 변경 감지: 별도 DB 사용')
    notifications={}
    for e in scenario['events']:notifications.setdefault(e['date'],[]).append(e)
    end=min(until or scenario['end'],scenario['end'])
    require(end>=scenario['start'],'시작일 이전 종료일')
    current=date.fromisoformat(scenario['start'])
    before=db.execute('SELECT COUNT(*) FROM events').fetchone()[0]
    while current.isoformat()<=end:
        day=current.isoformat()
        if db.execute('SELECT 1 FROM daily_runs WHERE day=?',(day,)).fetchone():
            current+=timedelta(days=1);continue
        # News first: an expected arrival cannot be received before a same-day delay notice.
        delayed=None
        today=list(notifications.get(day,[]))
        if scenario.get('annual'):
            from .annual_model import supply_news
            today += supply_news(db,scenario,day)
        for incoming in today:
            incoming=json.loads(encode(incoming))
            if incoming['kind']=='delay_supplier':
                spec=incoming['data']
                matches=db.execute("SELECT d.id FROM documents d JOIN events e ON e.id=d.event_id WHERE d.kind='purchase' AND d.status='released' AND json_extract(d.data,'$.supplier')=? AND e.date=? ORDER BY d.id",(spec['supplier'],spec['purchase_date'])).fetchall()
                # On half-day resume the original notice is already in the immutable event log.
                existing=db.execute('SELECT payload FROM events WHERE id=?',(incoming['id'],)).fetchone()
                if existing:incoming=json.loads(existing[0])
                else:
                    require(len(matches)==1,'지연 통지의 미입고 발주를 정확히 1건 식별해야 합니다: '+str(len(matches))+'건')
                    incoming['kind']='supply_delay';incoming['source']=matches[0]['id']
                    incoming['data']={'po':matches[0]['id'],'expected':spec['expected'],'reason':spec.get('reason','supplier_delay')}
                delayed=incoming['data']['po']
            engine.execute(incoming)
        if after_news:after_news(engine,day)
        if old is None and db.execute("SELECT 1 FROM meta WHERE key='config'").fetchone():
            with db:engine.set_meta('live_scenario_hash',digest)
            old=(digest,)
        # Cash settlements and physical arrivals are determined only by current committed state.
        for r in list(db.execute("SELECT o.* FROM open_items o WHERE o.due<=? AND o.amount>COALESCE((SELECT SUM(s.amount) FROM settlements s WHERE s.open_id=o.id),0) ORDER BY o.due,o.id",(day,))):
            engine.execute(event('SETTLE-'+r['id'],day,'settle',r['document_id'],open_item=r['id']))
        if workday(day):
            arrivals=list(db.execute("SELECT p.po,MAX(p.expected) expected FROM po_lines p JOIN documents d ON d.id=p.po WHERE d.status='released' GROUP BY p.po HAVING expected<=? ORDER BY expected,p.po",(day,)))
            for r in arrivals:
                engine.execute(event('RECEIPT-'+r['po'],day,'receipt',r['po'],po=r['po'],receipt='GR-'+r['po']))
            dirty=db.execute("SELECT value FROM meta WHERE key='plan_dirty'").fetchone()
            if dirty and dirty[0]=='1':
                engine.execute(event('PLAN-'+day,day,'replan','PLAN-'+day,reason='supply_delay' if delayed else 'new_order_or_supply',delayed_po=delayed,horizon_days=scenario.get('horizon_days',180)))
            active=db.execute("SELECT value FROM meta WHERE key='active_version'").fetchone()
            if active:
                drafts=db.execute("SELECT 1 FROM purchase_proposals WHERE version=? AND status='planned'",(active[0],)).fetchone()
                if drafts:engine.execute(event('RELEASE-'+active[0],day,'release','PLAN-'+active[0],version=int(active[0])))
            for q in list(db.execute("SELECT * FROM queue WHERE date=? AND status='pending' ORDER BY rank,source,id",(day,))):
                data=json.loads(q['data']);data['_queue']=q['id']
                engine.execute(event('EXEC-'+q['id'],day,q['kind'],q['source'],**data))
        if day==month_end(day[:7]):
            engine.execute(event('CLOSE-'+day[:7],day,'close','CLOSE-'+day[:7]))
        if scenario.get('annual') and day.endswith('-12-31'):
            engine.execute(event('YEAR-'+day[:4],day,'year_close','YEAR-'+day[:4]))
        engine.day=day;engine.validate()
        with db:
            db.execute('INSERT INTO daily_runs VALUES(?,?)',(day,db.execute('SELECT COUNT(*) FROM events').fetchone()[0]))
            engine.set_meta('clock',day)
        current+=timedelta(days=1)
    engine.day=end;engine.validate()
    return db.execute('SELECT COUNT(*) FROM events').fetchone()[0]-before
