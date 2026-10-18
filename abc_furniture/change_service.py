"""Controlled operating runs. Every published revision is immutable and self-contained."""
import copy,json,sqlite3,uuid,io,zipfile
from contextlib import contextmanager
from datetime import date,timedelta
from pathlib import Path
from .db import connect
from .advanced_db import install as planning_install
from .change_domain import ChangeEngine,install,eligible,validate_patch,order_state,business_hash,audit,rows
from .change_view import snapshot,impact,view
from .engine import encode
from .accounting import require,BusinessError
from .live_simulation import run_live,event
from .planner import fingerprint,build
from .calendar import add_workdays,workday
from .scenario_editor import validate
from .run_service import csv_bytes
from .advanced_reports import export_live

CATALOG='''
CREATE TABLE IF NOT EXISTS controlled_runs(id TEXT PRIMARY KEY,name TEXT NOT NULL,scenario_hash TEXT NOT NULL,clock TEXT NOT NULL,revision INTEGER NOT NULL,origin TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS controlled_revisions(run_id TEXT,revision INTEGER,clock TEXT,file TEXT,PRIMARY KEY(run_id,revision));
'''

class ChangeStore:
    def __init__(self,root):
        self.root=Path(root).resolve();self.root.mkdir(parents=True,exist_ok=True)
        with self.catalog() as db:db.executescript(CATALOG)
    @contextmanager
    def catalog(self):
        db=sqlite3.connect(self.root/'control.sqlite3',timeout=120);db.row_factory=sqlite3.Row
        try:yield db
        finally:db.close()
    def list(self):
        with self.catalog() as db:return rows(db,'SELECT * FROM controlled_runs ORDER BY rowid')
    def info(self,rid):
        with self.catalog() as db:r=db.execute('SELECT * FROM controlled_runs WHERE id=?',(rid,)).fetchone()
        require(r is not None,'운영 실행을 찾을 수 없습니다');return dict(r)
    def scenario(self,rid):
        i=self.info(rid);s=json.loads((self.root/rid/'scenario.json').read_text(encoding='utf-8'));require(fingerprint(s)==i['scenario_hash'],'불변 시나리오 변경 감지');return s
    def database(self,rid,asof=None):
        info=self.info(rid)
        with self.catalog() as db:
            if asof is None:r=db.execute('SELECT file FROM controlled_revisions WHERE run_id=? AND revision=?',(rid,info['revision'])).fetchone()
            else:
                date.fromisoformat(asof);require(asof<=info['clock'],'미래 날짜 실제 조회 불가')
                r=db.execute('SELECT file FROM controlled_revisions WHERE run_id=? AND clock<=? ORDER BY revision DESC LIMIT 1',(rid,asof)).fetchone()
        require(r is not None,'운영 복사본 생성일 이전은 원본 실행에서 조회하세요');return self.root/rid/r[0]
    def _load(self,path):
        memory=connect(':memory:');source=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)
        try:source.backup(memory)
        finally:source.close()
        return memory
    def _publish(self,cat,rid,db,clock,revision):
        filename='revision-'+uuid.uuid4().hex+'.sqlite3';dest=sqlite3.connect(self.root/rid/filename)
        try:db.backup(dest)
        finally:dest.close()
        check=sqlite3.connect((self.root/rid/filename).as_uri()+'?mode=ro',uri=True)
        try:require(check.execute('PRAGMA integrity_check').fetchone()[0]=='ok','저장 원장 무결성 실패')
        finally:check.close()
        cat.execute('INSERT INTO controlled_revisions VALUES(?,?,?,?)',(rid,revision,clock,filename))
        cat.execute('UPDATE controlled_runs SET clock=?,revision=? WHERE id=?',(clock,revision,rid))
    def create(self,scenario,until,name='변경 통제 실습'):
        s=validate(scenario);require(s.get('mode')=='live','v5 운영은 자동계획 live 사례를 복사해 사용합니다. v1 고정사례는 원형 유지')
        date.fromisoformat(until);require(s['start']<=until<=s['end'],'생성일 범위 오류')
        db=connect(':memory:')
        try:run_live(db,s,until);return self._register(db,s,name,'new:'+until)
        finally:db.close()
    def fork(self,scenario,database,name='기존 실행의 변경 운영 복사본',origin='existing'):
        require(scenario.get('mode')=='live','자동계획 실행만 운영 복사 가능')
        db=self._load(Path(database).resolve())
        try:
            require(db.execute("SELECT value FROM meta WHERE key='live_scenario_hash'").fetchone()[0]==fingerprint(scenario),'원본 DB/시나리오 불일치')
            return self._register(db,scenario,name,origin)
        finally:db.close()
    def _register(self,db,s,name,origin):
        planning_install(db);install(db)
        clock=db.execute("SELECT value FROM meta WHERE key='clock'").fetchone()[0]
        require(db.execute('SELECT MAX(date) FROM events').fetchone()[0]<=clock,'완료 시계 이후 거래가 있는 임시/실패 DB는 운영 원본으로 사용할 수 없습니다')
        checker=ChangeEngine(db);checker.day=clock;checker.validate()
        rid=uuid.uuid4().hex
        (self.root/rid).mkdir();(self.root/rid/'scenario.json').write_text(json.dumps(s,ensure_ascii=False,indent=2),encoding='utf-8')
        with self.catalog() as cat:
            cat.execute('BEGIN IMMEDIATE');cat.execute('INSERT INTO controlled_runs VALUES(?,?,?,?,?,?)',(rid,name,fingerprint(s),clock,0,origin));self._publish(cat,rid,db,clock,0);cat.commit()
        return rid
    def _edit(self,rid,fn,token=None,payload=None):
        self.scenario(rid)
        with self.catalog() as cat:
            cat.execute('BEGIN IMMEDIATE');info=dict(cat.execute('SELECT * FROM controlled_runs WHERE id=?',(rid,)).fetchone())
            path=cat.execute('SELECT file FROM controlled_revisions WHERE run_id=? AND revision=?',(rid,info['revision'])).fetchone()[0]
            db=self._load(self.root/rid/path)
            try:
                if token:
                    prior=db.execute('SELECT * FROM change_tokens WHERE token=?',(token,)).fetchone()
                    if prior:require(prior['payload']==encode(payload),'동일 토큰의 다른 입력');return json.loads(prior['result'])
                result,clock=fn(db,info['clock'])
                if token:
                    with db:db.execute('INSERT INTO change_tokens VALUES(?,?,?)',(token,encode(payload),encode(result)))
                self._publish(cat,rid,db,clock,info['revision']+1);cat.commit();return result
            finally:db.close()
    def request(self,rid,order,action,patch,reason,actor,token=None):
        require(bool(reason.strip()) and bool(actor.strip()),'요청자와 사유 필요')
        def op(db,clock):
            s=eligible(db,order);validate_patch(s,action,patch);identity='CR-'+uuid.uuid4().hex[:16]
            with db:
                db.execute('INSERT INTO change_requests(id,order_id,action,patch,reason,requester,status,requested_day,order_version) VALUES(?,?,?,?,?,?,?,?,?)',(identity,order,action,encode(patch),reason,actor,'draft',clock,s['version']))
                audit(db,identity,clock,actor,'request',None,'draft',dict(before=s,patch=patch,reason=reason))
            return identity,clock
        return self._edit(rid,op,token,['request',order,action,patch,reason,actor])
    def transition(self,rid,request,action,actor,reason='',token=None):
        require(bool(actor.strip()),'처리자 필요')
        def op(db,clock):
            r=db.execute('SELECT * FROM change_requests WHERE id=?',(request,)).fetchone();require(r is not None,'변경 요청 없음')
            old=r['status'];new=None
            if action=='submit':
                require(old=='draft','초안만 제출 가능');eligible(db,r['order_id'])
                require(not db.execute("SELECT 1 FROM change_requests WHERE order_id=? AND id!=? AND status IN ('submitted','approved','needs_reanalysis')",(r['order_id'],request)).fetchone(),'동일 주문의 활성 요청과 충돌: 기존 요청을 완료/철회하세요')
                require(order_state(db,r['order_id'])['version']==r['order_version'],'주문 버전 충돌: 새 요청 필요');new='submitted'
            elif action in ('reject','withdraw'):
                require(old in (('submitted','needs_reanalysis') if action=='reject' else ('draft','submitted','approved','needs_reanalysis')),'허용되지 않은 상태 전이')
                require(bool(reason.strip()),'반려/철회 사유 필요');new='rejected' if action=='reject' else 'withdrawn'
            elif action=='approve':
                require(old=='submitted' and r['analysis'] is not None,'제출 후 영향 분석이 있어야 승인 가능')
                require(actor!=r['requester'],'요청자와 승인자는 다른 실습 사용자로 지정하세요')
                eligible(db,r['order_id']);require(business_hash(db)==r['analysis_hash'],'분석 후 업무 상태 변경: 재분석 필요')
                require(r['effective']>clock,'적용 예정일 경과: 재분석 필요');require(order_state(db,r['order_id'])['version']==r['order_version'],'주문 버전 충돌')
                new='approved'
            else:raise BusinessError('지원하지 않는 상태 전이')
            with db:
                db.execute('UPDATE change_requests SET status=?,approver=CASE WHEN ?=\'approved\' THEN ? ELSE approver END WHERE id=?',(new,new,actor,request))
                audit(db,request,clock,actor,action,old,new,dict(reason=reason))
            return dict(request=request,status=new),clock
        return self._edit(rid,op,token,['transition',request,action,actor,reason])
    def analyze(self,rid,request,actor='planner',token=None):
        scenario=self.scenario(rid)
        def op(db,clock):
            r=db.execute('SELECT * FROM change_requests WHERE id=?',(request,)).fetchone();require(r is not None and r['status'] in ('submitted','needs_reanalysis'),'제출/재분석 대기 요청만 분석 가능')
            eligible(db,r['order_id']);require(order_state(db,r['order_id'])['version']==r['order_version'],'주문 버전 충돌: 새 요청 필요')
            effective=add_workdays(clock,1);require(effective<=scenario['end'],'운영기간 이후 적용 불가')
            require(not db.execute('SELECT 1 FROM periods WHERE month=?',(effective[:7],)).fetchone(),'적용월 마감')
            digest=business_hash(db);baseline=snapshot(db);temp=connect(':memory:');db.backup(temp)
            try:
                with temp:temp.execute("UPDATE change_requests SET status='approved',effective=?,analysis_hash=?,approver=? WHERE id=?",(effective,digest,'preview',request))
                ChangeEngine(temp).execute(event('APPLY-'+request,effective,'apply_change',r['order_id'],request=request,horizon_days=scenario.get('horizon_days',180)))
                result=impact(baseline,snapshot(temp));result.update(known_through=clock,effective=effective,business_hash=digest,assumption='현재 알려진 정보만 사용. 적용일 신규 주문/통지는 미리 반영하지 않음. 실제 적용 전 재검증')
            finally:temp.close()
            with db:
                db.execute("UPDATE change_requests SET status='submitted',effective=?,analysis_hash=?,analysis=?,approver=NULL,error='' WHERE id=?",(effective,digest,encode(result),request))
                audit(db,request,clock,actor,'analyze',r['status'],'submitted',dict(effective=effective,business_hash=digest))
            return result,clock
        return self._edit(rid,op,token,['analyze',request,actor])
    def advance_day(self,db,s,day):
        def hook(engine,today):
            for r in list(db.execute("SELECT * FROM change_requests WHERE status='approved' AND effective<=? ORDER BY rowid",(today,))):
                try:engine.execute(event('APPLY-'+r['id'],today,'apply_change',r['order_id'],request=r['id'],horizon_days=s.get('horizon_days',180)))
                except BusinessError as exc:
                    with db:
                        db.execute("UPDATE change_requests SET status='needs_reanalysis',error=? WHERE id=?",(str(exc),r['id']))
                        audit(db,r['id'],today,'system','blocked','approved','needs_reanalysis',dict(reason=str(exc)))
        run_live(db,s,day,engine_class=ChangeEngine,after_news=hook)
    def advance(self,rid,until):
        s=self.scenario(rid);date.fromisoformat(until);clock=self.info(rid)['clock'];require(clock<=until<=s['end'],'진행일 범위/역행 오류')
        while clock<until:
            day=(date.fromisoformat(clock)+timedelta(days=1)).isoformat()
            def op(db,current):
                self.advance_day(db,s,day)
                return dict(clock=day),day
            self._edit(rid,op,token='day:'+day,payload=['day',day]);clock=day
        return self.info(rid)
    def view(self,rid,asof=None):
        clock=asof or self.info(rid)['clock'];db=self._load(self.database(rid,clock))
        try:return view(db,clock)
        finally:db.close()
    def export(self,rid):
        folder=self.root/rid/'reports';folder.mkdir(exist_ok=True);db=self._load(self.database(rid))
        try:
            export_live(db,folder)
            for name,table in [('change_requests','change_requests'),('change_audit','change_audit')]:
                (folder/(name+'.csv')).write_bytes(csv_bytes(rows(db,'SELECT * FROM '+table+' ORDER BY rowid')))
            v=view(db,self.info(rid)['clock'])
            (folder/'controlled_orders.csv').write_bytes(csv_bytes([{k:x for k,x in o.items() if k not in ('lines','work_orders')} for o in v['orders']]))
            connections=[]
            for r in v['requests']:
                a=json.loads(r['analysis']) if r['analysis'] else None
                wos=[w['id'] for o in v['orders'] if o['order']==r['order_id'] for w in o['work_orders']]
                supplies=sorted({x['source'] for part in ('before','after') for x in (a[part]['reservations'] if a else []) if x['wo'] in wos})
                connections.append(dict(request=r['id'],order=r['order_id'],status=r['status'],effective=r['effective'],applied_event=r['applied_event'],plan_version=r['plan_version'],work_orders=';'.join(wos),supplies=';'.join(supplies)))
            (folder/'change_links.csv').write_bytes(csv_bytes(connections))
            (folder/'change_state.json').write_text(json.dumps(view(db,self.info(rid)['clock']),ensure_ascii=False,indent=2),encoding='utf-8')
        finally:db.close()
        return folder
    def bundle(self,rid):
        self.export(rid);buffer=io.BytesIO()
        with zipfile.ZipFile(buffer,'w',zipfile.ZIP_DEFLATED) as z:
            z.write(self.database(rid),'current.sqlite3');z.write(self.root/rid/'scenario.json','scenario.json')
            for p in (self.root/rid/'reports').glob('*'):z.write(p,'reports/'+p.name)
        return buffer.getvalue()
