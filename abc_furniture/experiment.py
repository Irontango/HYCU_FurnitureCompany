"""Annual run/batch service. Monetary transactions remain in the domain engine."""
import copy
import io
import json
import math
import shutil
import sqlite3
import statistics
import time
import uuid
import zipfile
from contextlib import contextmanager
from datetime import date,timedelta
from pathlib import Path
from .accounting import ACCOUNTS,BusinessError,balances,profit,position,require
from .annual_model import CASES,scenario,validate,external_conditions
from .advanced import AdvancedEngine
from .engine import Engine
from .db import connect
from .live_simulation import run_live
from .calendar import month_end
from .planner import fingerprint
from .run_service import csv_bytes
from .advanced_reports import export_live

METRICS=('profit','cash','sales','cogs','purchase','raw','wip','fg','ar','ap','delivered','unfinished','overdue','ontime_rate','total_delay','received_qty','shipped_qty','unfinished_qty')
SCHEMA='''
CREATE TABLE IF NOT EXISTS experiments(id TEXT PRIMARY KEY,config TEXT NOT NULL,cases TEXT NOT NULL,created TEXT NOT NULL,token TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY,experiment TEXT NOT NULL,rep INTEGER NOT NULL,case_name TEXT NOT NULL,status TEXT NOT NULL,clock TEXT,error TEXT NOT NULL,elapsed REAL NOT NULL,summary TEXT,dbfile TEXT NOT NULL DEFAULT 'simulation.sqlite3',UNIQUE(experiment,rep,case_name));
'''

def records(db,sql,args=()):return [dict(r) for r in db.execute(sql,args)]

def summarize(db,s):
    end=db.execute("SELECT value FROM meta WHERE key='clock'").fetchone()[0]
    b=balances(db,end);op=balances(db,end,s['start'],True);pos=position(db,end)
    orders=[]
    for r in db.execute("SELECT d.id,d.data,SUM(w.qty) qty,COUNT(*) lines,COUNT(w.complete_date) completed,COUNT(w.shipped_date) shipped,MAX(w.shipped_date) shipment,MAX(w.complete_date) completion FROM documents d JOIN order_lines l ON l.order_id=d.id JOIN work_orders w ON w.line_id=l.id WHERE d.kind='order' GROUP BY d.id ORDER BY d.id"):
        x=json.loads(r['data']);shipped=r['shipment'] if r['shipped']==r['lines'] else None
        late=max(0,(date.fromisoformat(shipped)-date.fromisoformat(x['due'])).days) if shipped else None
        overdue=max(0,(date.fromisoformat(end)-date.fromisoformat(x['due'])).days) if not shipped else 0
        orders.append(dict(order=r['id'],customer=x['customer'],due=x['due'],qty=r['qty'],completed=r['completed']==r['lines'],shipment=shipped,delay=late,overdue=overdue))
    delivered=[o for o in orders if o['shipment']];ontime=sum(o['delay']==0 for o in delivered)
    current=date.fromisoformat(s['start']);workdays=0
    while current.isoformat()<=end:
        workdays+=current.weekday()<5;current+=timedelta(days=1)
    capacity=[]
    for r in db.execute('SELECT * FROM centers ORDER BY id'):
        used=db.execute('SELECT COALESCE(SUM(minutes),0) FROM operations WHERE center=?',(r['id'],)).fetchone()[0]
        capacity.append(dict(center=r['id'],daily_minutes=r['capacity'],available_minutes=workdays*r['capacity'],used_minutes=used))
    monthly=[];month=s['start'][:7]
    while month<=end[:7]:
        through=min(month_end(month),end);bal=balances(db,through);p=position(db,through)
        # Core historical subledgers, not current-state document flags.
        validator=Engine(db);validator.day=through;validator.validate()
        monthly.append(dict(month=month,through=through,closed=bool(db.execute('SELECT 1 FROM periods WHERE month=?',(month,)).fetchone()),profit=profit(db,month+'-01',through),cash=bal['CASH'],raw=bal['RM'],wip=bal['WIP'],fg=bal['FG'],ar=bal['AR'],ap=-bal['AP'],assets=p['assets'],liabilities=p['liabilities'],equity=p['equity'],balanced=p['assets']==p['liabilities']+p['equity']))
        y,m=map(int,month.split('-'));month=f'{y+1}-01' if m==12 else f'{y}-{m+1:02d}'
    result=dict(through=end,received=len(orders),completed=sum(o['completed'] for o in orders),delivered=len(delivered),unfinished=len(orders)-len(delivered),received_qty=sum(o['qty'] for o in orders),completed_qty=sum(o['qty'] for o in orders if o['completed']),shipped_qty=sum(o['qty'] for o in delivered),unfinished_qty=sum(o['qty'] for o in orders if not o['shipment']),ontime=ontime,ontime_rate=100*ontime/len(delivered) if delivered else None,late=len(delivered)-ontime,overdue=sum(o['overdue']>0 for o in orders),total_delay=sum(o['delay'] for o in delivered),delay_occurrence=bool(any(o['delay'] for o in delivered) or any(o['overdue']>0 for o in orders)),profit=profit(db,s['start'],end),sales=-op['SALES'],cogs=op['COGS'],cash=b['CASH'],raw=b['RM'],wip=b['WIP'],fg=b['FG'],ar=b['AR'],ap=-b['AP'],purchase=db.execute('SELECT COALESCE(SUM(qty*price),0) FROM po_lines').fetchone()[0],**pos)
    result.update(orders=orders,capacity=capacity,monthly=monthly,events=db.execute('SELECT COUNT(*) FROM events').fetchone()[0],year_closes=db.execute('SELECT COUNT(*) FROM year_closes').fetchone()[0],pending_events=db.execute("SELECT COUNT(*) FROM queue WHERE status='pending'").fetchone()[0])
    return result

def distribution(values):
    """Nearest-rank empirical quantiles. Stats may have fractional means, never postings."""
    xs=sorted(values)
    if not xs:return dict(n=0,mean=None,median=None,min=None,max=None,p10=None,p50=None,p90=None)
    return dict(n=len(xs),mean=statistics.mean(xs),median=statistics.median(xs),min=xs[0],max=xs[-1],**{f'p{p}':xs[max(0,math.ceil(len(xs)*p/100)-1)] for p in (10,50,90)})

def statistics_report(runs,cases):
    output=[];differences=[];frequencies=[];observations=[];paired_observations=[]
    for case in cases:
        group=[r for r in runs if r['case_name']==case];ok=[r for r in group if r['status']=='ok']
        terminal=[r for r in group if r['status'] not in ('pending','running','paused')]
        for metric in METRICS:
            vals=[r['summary'][metric] for r in ok if r['summary'][metric] is not None]
            observations.extend(dict(case=case,rep=r['rep'],metric=metric,value=r['summary'][metric]) for r in ok if r['summary'][metric] is not None)
            output.append(dict(case=case,metric=metric,condition='successful runs; nonmissing metric',**distribution(vals)))
        frequencies.append(dict(case=case,requested=len(group),terminal=len(terminal),success=len(ok),cash_shortfall=sum(r['status']=='cash_shortfall' for r in terminal),planning_impossible=sum(r['status']=='planning_impossible' for r in terminal),execution_error=sum(r['status']=='error' for r in terminal),pending=len(group)-len(terminal),cash_shortfall_rate=sum(r['status']=='cash_shortfall' for r in terminal)/len(terminal) if terminal else None,delay_sample=len(ok),delay_occurrence_rate=sum(r['summary']['delay_occurrence'] for r in ok)/len(ok) if ok else None))
    lookup={(r['rep'],r['case_name']):r for r in runs if r['status']=='ok'}
    for case in cases:
        if case=='baseline':continue
        pairs=[(r,lookup[(rep,case)]) for (rep,k),r in lookup.items() if k=='baseline' and (rep,case) in lookup]
        for metric in METRICS:
            vals=[b['summary'][metric]-a['summary'][metric] for a,b in pairs if a['summary'][metric] is not None and b['summary'][metric] is not None]
            paired_observations.extend(dict(case=case,rep=a['rep'],metric=metric,difference=b['summary'][metric]-a['summary'][metric]) for a,b in pairs if a['summary'][metric] is not None and b['summary'][metric] is not None)
            differences.append(dict(case=case,metric=metric,condition='paired successful runs; case minus baseline',**distribution(vals)))
    return dict(statistics=output,differences=differences,frequencies=frequencies,observations=observations,paired_observations=paired_observations)

def classify(exc):
    message=str(exc)
    if isinstance(exc,BusinessError) and '현금 부족' in message:return 'cash_shortfall'
    if isinstance(exc,BusinessError) and any(x in message for x in ('탐색기간','계획 불가능','배치할 수','계획기간 내','일정 배치 불가')):return 'planning_impossible'
    return 'error'

class ExperimentStore:
    def __init__(self,root):
        self.root=Path(root).resolve();self.root.mkdir(parents=True,exist_ok=True)
        with self.catalog() as db:
            db.executescript(SCHEMA)
            if 'dbfile' not in [r[1] for r in db.execute('PRAGMA table_info(runs)')]:
                db.execute("ALTER TABLE runs ADD COLUMN dbfile TEXT NOT NULL DEFAULT 'simulation.sqlite3'");db.commit()
    @contextmanager
    def catalog(self):
        db=sqlite3.connect(self.root/'experiments.sqlite3',timeout=120);db.row_factory=sqlite3.Row
        try:yield db
        finally:db.close()
    def list(self):
        with self.catalog() as db:return records(db,'SELECT * FROM experiments ORDER BY created,id')
    def get(self,identity):
        with self.catalog() as db:r=db.execute('SELECT * FROM experiments WHERE id=?',(identity,)).fetchone()
        require(r is not None,'실험을 찾을 수 없습니다')
        result=dict(r);result['config']=json.loads(result['config']);result['cases']=json.loads(result['cases']);return result
    def runs(self,identity):
        self.get(identity)
        with self.catalog() as db:rows=records(db,'SELECT * FROM runs WHERE experiment=? ORDER BY rep,case_name',(identity,))
        for r in rows:r['summary']=json.loads(r['summary']) if r['summary'] else None
        return rows
    def folder(self,run_id):
        with self.catalog() as db:row=db.execute('SELECT experiment FROM runs WHERE id=?',(run_id,)).fetchone()
        require(row is not None,'반복 실행을 찾을 수 없습니다')
        return self.root/row[0]/run_id
    def database(self,run_id):
        with self.catalog() as db:r=db.execute('SELECT dbfile FROM runs WHERE id=?',(run_id,)).fetchone()
        require(r is not None,'실행 없음');return self.folder(run_id)/r[0]
    def input(self,run_id):return json.loads((self.folder(run_id)/'scenario.json').read_text(encoding='utf-8'))
    def create(self,config,cases=CASES,token=None):
        config=validate(config);cases=list(cases)
        require(bool(cases) and len(set(cases))==len(cases) and all(c in CASES for c in cases),'비교 사례 오류')
        with self.catalog() as db:
            db.execute('BEGIN IMMEDIATE')
            if token:
                row=db.execute('SELECT * FROM experiments WHERE token=?',(token,)).fetchone()
                if row:
                    require(json.loads(row['config'])==config and json.loads(row['cases'])==cases,'요청 토큰 입력 불일치')
                    return row['id']
            identity=uuid.uuid4().hex;folder=self.root/identity;folder.mkdir()
            try:
                db.execute('INSERT INTO experiments VALUES(?,?,?,?,?)',(identity,json.dumps(config),json.dumps(cases),time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),token))
                for rep in range(config['replications']):
                    (folder/f'exogenous-{rep:04d}.json').write_text(json.dumps(external_conditions(config,rep),ensure_ascii=False,indent=2),encoding='utf-8')
                    for case in cases:
                        rid=uuid.uuid4().hex;path=folder/rid;path.mkdir()
                        s=scenario(config,rep,case);(path/'scenario.json').write_text(json.dumps(s,ensure_ascii=False,indent=2),encoding='utf-8')
                        con=connect(str(path/'simulation.sqlite3'));con.close()
                        db.execute('INSERT INTO runs(id,experiment,rep,case_name,status,clock,error,elapsed,summary) VALUES(?,?,?,?,?,?,?,?,?)',(rid,identity,rep,case,'pending',None,'',0,None))
                (folder/'config.json').write_text(json.dumps(config,ensure_ascii=False,indent=2),encoding='utf-8');db.commit()
            except Exception:db.rollback();shutil.rmtree(folder,ignore_errors=True);raise
        return identity
    def progress(self,identity,max_runs=1,until=None,retry_failed=False):
        # Dedicated SQLite lock survives month checkpoint commits and is released
        # automatically by the OS on process interruption (no stale lockfiles).
        lock=sqlite3.connect(self.root/'worker_lock.sqlite3',timeout=120)
        try:
            lock.execute('BEGIN IMMEDIATE')
            return self._progress(identity,max_runs,until,retry_failed)
        finally:lock.rollback();lock.close()

    def _progress(self,identity,max_runs=1,until=None,retry_failed=False):
        """One synchronous chunk at a time. Successful month checkpoints survive interruption.
        SQLite writer lock serializes concurrent requests. Completed runs are never rerun.
        """
        experiment=self.get(identity);done=[]
        require(type(max_runs) is int and max_runs>=1,'진행할 반복 수는 양수')
        if until:require(experiment['config']['start']<=until<=experiment['config']['end'],'진행일 범위 오류')
        for _ in range(max_runs):
            with self.catalog() as cat:
                cat.execute('BEGIN IMMEDIATE')
                statuses="('pending','running','paused','cash_shortfall','planning_impossible','error')" if retry_failed else "('pending','running','paused')"
                row=cat.execute(f'SELECT * FROM runs WHERE experiment=? AND status IN {statuses} '+('AND (clock IS NULL OR clock<?) ' if until else '')+'ORDER BY rep,case_name LIMIT 1',(identity,until) if until else (identity,)).fetchone()
                if not row:break
                r=dict(row);folder=self.root/identity/r['id'];s=json.loads((folder/'scenario.json').read_text(encoding='utf-8'))
                require(s==scenario(experiment['config'],r['rep'],r['case_name']),'저장된 입력 변경 감지')
                end=until or s['end'];start_time=time.monotonic();clock=r['clock'];summary=None
                status='paused';error=''
                dbfile=r['dbfile']
                while clock is None or clock<end:
                    nextday=s['start'] if clock is None else (date.fromisoformat(clock)+timedelta(days=1)).isoformat()
                    target=min(month_end(nextday[:7]),end)
                    candidate=folder/('checkpoint-'+uuid.uuid4().hex+'.sqlite3')
                    # Work in an isolated SQLite database. Persist via backup only
                    # after successful validation; no hot journal travels with a checkpoint.
                    con=connect(':memory:')
                    source=sqlite3.connect((folder/dbfile).as_uri()+'?mode=ro',uri=True)
                    try:source.backup(con)
                    finally:source.close()
                    try:
                        run_live(con,s,target);candidate_summary=summarize(con,s)
                        require(con.execute('PRAGMA integrity_check').fetchone()[0]=='ok','메모리 원장 무결성 실패')
                        dest=sqlite3.connect(candidate)
                        try:con.backup(dest)
                        finally:dest.close()
                        check=sqlite3.connect(candidate.as_uri()+'?mode=ro',uri=True)
                        try:require(check.execute('PRAGMA integrity_check').fetchone()[0]=='ok','저장 체크포인트 무결성 실패')
                        finally:check.close()
                        next_status='ok' if target==s['end'] else 'paused'
                        cat.execute('UPDATE runs SET status=?,clock=?,summary=?,dbfile=? WHERE id=?',(next_status,target,json.dumps(candidate_summary,ensure_ascii=False),candidate.name,r['id']))
                        cat.commit();con.close()
                    except Exception as exc:
                        cat.rollback()
                        diagnostic=folder/'failed_attempt.sqlite3'
                        if diagnostic.exists():diagnostic.unlink()
                        dest=sqlite3.connect(diagnostic)
                        try:con.backup(dest)
                        finally:dest.close();con.close()
                        if candidate.exists():candidate.unlink()
                        status=classify(exc);error=f'{type(exc).__name__}: {exc}'
                        cat.execute('BEGIN IMMEDIATE');break
                    except BaseException:
                        con.close();raise
                    oldfile=dbfile;dbfile=candidate.name;clock=target
                    summary=candidate_summary;status=next_status
                    # The committed catalog is authoritative; JSON is a derived cache.
                    (folder/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
                    if oldfile!='simulation.sqlite3':
                        try:(folder/oldfile).unlink()
                        except OSError:pass
                    cat.execute('BEGIN IMMEDIATE')
                elapsed=r['elapsed']+time.monotonic()-start_time
                cat.execute('UPDATE runs SET status=?,clock=?,error=?,elapsed=?,summary=? WHERE id=?',(status,clock,error,elapsed,json.dumps(summary or json.loads(r['summary'])) if (summary or r['summary']) else None,r['id']));cat.commit()
                done.append(dict(id=r['id'],status=status,clock=clock,error=error,elapsed=elapsed))
        self.export_summary(identity);return done
    def report(self,identity):
        e=self.get(identity);runs=self.runs(identity)
        return dict(experiment=e,runs=runs,**statistics_report(runs,e['cases']))
    def export_summary(self,identity):
        result=self.report(identity);folder=self.root/identity
        (folder/'results.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        for key in ('statistics','differences','frequencies','observations','paired_observations'):(folder/(key+'.csv')).write_bytes(csv_bytes(result[key]))
        (folder/'runs.csv').write_bytes(csv_bytes([dict(id=r['id'],rep=r['rep'],case=r['case_name'],status=r['status'],clock=r['clock'],error=r['error'],elapsed=r['elapsed'],**{k:(r['summary'] or {}).get(k) for k in METRICS}) for r in result['runs']]))
        return result
    def details(self,run_id):
        folder=self.folder(run_id);s=self.input(run_id);db=connect(str(self.database(run_id)))
        try:
            require(db.execute("SELECT 1 FROM meta WHERE key='clock'").fetchone(),'진행된 월/일 체크포인트가 없습니다')
            export_live(db,folder/'reports')
            summary=summarize(db,s)
            (folder/'reports'/'annual_orders.csv').write_bytes(csv_bytes(summary['orders']))
            (folder/'reports'/'annual_monthly.csv').write_bytes(csv_bytes(summary['monthly']))
            (folder/'reports'/'annual_capacity.csv').write_bytes(csv_bytes(summary['capacity']))
            return summary
        finally:db.close()
    def trace(self,run_id,order):
        from .dashboard_view import trace
        db=connect(str(self.database(run_id)))
        try:
            ids=trace(db,order)
            return dict(trace=ids,documents=[r for r in records(db,'SELECT * FROM documents') if r['id'] in ids['documents']],events=[r for r in records(db,'SELECT * FROM events') if r['id'] in ids['events']],journal=[r for r in records(db,'SELECT * FROM journal') if r['event_id'] in ids['events']],costs=records(db,'SELECT c.* FROM costs c JOIN work_orders w ON w.id=c.wo JOIN order_lines l ON l.id=w.line_id WHERE l.order_id=?',(order,)))
        finally:db.close()
    def bundle(self,identity):
        self.export_summary(identity);buffer=io.BytesIO()
        with zipfile.ZipFile(buffer,'w',zipfile.ZIP_DEFLATED) as z:
            for p in sorted((self.root/identity).rglob('*')):
                if p.is_file() and p.name not in ('candidate.sqlite3',):z.write(p,p.relative_to(self.root/identity))
        return buffer.getvalue()
    def carry(self,run_id,until):
        """Fork the closing DB, retain actuals/queues/open items; no new demand generated.
        Explicit input-hash transition on the COPY is an audited continuation, not reset.
        """
        source=self.folder(run_id);s=self.input(run_id)
        require(s['end'].endswith('-12-31') and until>s['end'],'연말 이후 종료일 필요')
        date.fromisoformat(until);destination=source/'carry'/until;destination.mkdir(parents=True,exist_ok=True)
        require(not (destination/'simulation.sqlite3').exists(),'같은 이월 실행이 이미 존재합니다')
        oldend=s['end'];s=copy.deepcopy(s);s['end']=until
        db=connect(str(self.database(run_id)))
        require(db.execute('SELECT 1 FROM year_closes WHERE year=?',(oldend[:4],)).fetchone(),'연말대체 완료 후 이월 가능')
        dest=connect(str(destination/'simulation.sqlite3'))
        try:
            db.backup(dest)
            with dest:dest.execute("UPDATE meta SET value=? WHERE key='live_scenario_hash'",(fingerprint(s),))
            (destination/'continuation.json').write_text(json.dumps(dict(from_run=run_id,closing_date=oldend,new_demand=False,scenario=s),ensure_ascii=False,indent=2),encoding='utf-8')
            run_live(dest,s,until);result=summarize(dest,s)
            (destination/'summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
            return result
        finally:db.close();dest.close()
