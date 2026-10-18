"""Isolated local runs, copy-on-write progression, idempotent requests and views."""
import copy
import csv
import io
import json
import os
import shutil
import sqlite3
import tempfile
import uuid
import zipfile
from contextlib import contextmanager
from datetime import datetime,date,timedelta,timezone
from pathlib import Path
from .accounting import require,BusinessError
from .db import connect
from .simulation import run
from .live_simulation import run_live
from .planner import fingerprint
from .reports import export
from .advanced_reports import export_live
from .calendar import month_end
from .scenario_editor import preflight,validate,day
from .dashboard_view import read_view,trace

CATALOG='''
CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY,name TEXT NOT NULL,created TEXT NOT NULL,scenario_hash TEXT NOT NULL,start TEXT NOT NULL,end TEXT NOT NULL,clock TEXT,revision INTEGER NOT NULL,status TEXT NOT NULL,error TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS requests(token TEXT PRIMARY KEY,payload TEXT NOT NULL,result TEXT NOT NULL);
'''


def replay(scenario,until):
    db=connect(':memory:')
    try:
        (run_live if scenario.get('mode')=='live' else run)(db,scenario,until)
        return db
    except Exception:db.close();raise


def csv_bytes(records):
    buffer=io.StringIO(newline='')
    if records:
        writer=csv.DictWriter(buffer,fieldnames=list(records[0]));writer.writeheader();writer.writerows(records)
    return buffer.getvalue().encode('utf-8-sig')


class RunStore:
    def __init__(self,root):
        self.root=Path(root).resolve();self.root.mkdir(parents=True,exist_ok=True)
        with self.catalog() as db:db.executescript(CATALOG)

    @contextmanager
    def catalog(self):
        db=sqlite3.connect(self.root/'catalog.sqlite3',timeout=60);db.row_factory=sqlite3.Row
        try:yield db
        finally:db.close()

    def list_runs(self):
        with self.catalog() as db:return [dict(r) for r in db.execute('SELECT * FROM runs ORDER BY created,id')]

    def info(self,run_id):
        with self.catalog() as db:
            row=db.execute('SELECT * FROM runs WHERE id=?',(run_id,)).fetchone()
            require(row is not None,'실행을 찾을 수 없습니다')
            return dict(row)

    def folder(self,run_id):
        self.info(run_id)
        return self.root/run_id

    def scenario(self,run_id):
        info=self.info(run_id)
        value=json.loads((self.root/run_id/'scenario.json').read_text(encoding='utf-8'))
        require(fingerprint(value)==info['scenario_hash'],'저장된 실행 입력이 외부에서 변경되었습니다. 새 실행을 만드세요')
        return value

    def database(self,run_id):
        info=self.info(run_id)
        return self.root/run_id/'revisions'/str(info['revision'])/'simulation.sqlite3'

    def _prior(self,db,token,payload):
        old=db.execute('SELECT * FROM requests WHERE token=?',(token,)).fetchone()
        if old:
            require(old['payload']==payload,'동일 요청 토큰에 다른 입력을 사용할 수 없습니다')
            return json.loads(old['result'])
        return None

    def create(self,scenario,name=None,token=None):
        token=token or str(uuid.uuid4())
        value=validate(scenario);payload=json.dumps(['create',value,name],ensure_ascii=False,sort_keys=True)
        with self.catalog() as catalog:
            old=self._prior(catalog,token,payload)
            if old:return self.info(old['id'])
        # Rehearsal is disposable; invalid input never creates/modifies a real run.
        value=preflight(value)
        with self.catalog() as catalog:
            catalog.execute('BEGIN IMMEDIATE')
            old=self._prior(catalog,token,payload)
            if old:catalog.rollback();return self.info(old['id'])
            identity=uuid.uuid4().hex
            folder=self.root/identity;folder.mkdir()
            try:
                (folder/'scenario.json').write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
                revision=folder/'revisions'/'0';revision.mkdir(parents=True)
                db=connect(str(revision/'simulation.sqlite3'));db.close()
                catalog.execute('INSERT INTO runs VALUES(?,?,?,?,?,?,?,?,?,?)',(identity,name or value.get('name','ABC 실행'),datetime.now(timezone.utc).isoformat(),fingerprint(value),value['start'],value['end'],None,0,'created',''))
                result={'id':identity}
                catalog.execute('INSERT INTO requests VALUES(?,?,?)',(token,payload,json.dumps(result)))
                catalog.commit()
            except Exception:
                catalog.rollback();shutil.rmtree(folder,ignore_errors=True);raise
        return self.info(identity)

    def _target(self,info,scenario,mode,target,db):
        clock=info['clock']
        if mode=='until':
            result=day(target,'진행 목표일')
            require(info['start']<=result<=info['end'],'목표일은 실행 기간 안이어야 합니다')
            require(clock is None or result>=clock,'시계를 뒤로 돌리지 않습니다. 조회 기준일을 바꾸세요')
            return result
        if mode=='all':return info['end']
        if clock is None:return info['start']
        if clock>=info['end']:return info['end']
        tomorrow=(date.fromisoformat(clock)+timedelta(days=1)).isoformat()
        if mode=='day':return tomorrow
        require(mode=='next','지원하지 않는 진행 모드')
        candidates=[e['date'] for e in scenario['events'] if e['date']>clock]
        if scenario.get('mode')=='live':
            candidates.extend(r[0] for r in db.execute("SELECT date FROM queue WHERE status='pending' AND date>?",(clock,)))
            candidates.extend(r[0] for r in db.execute('SELECT expected FROM po_lines WHERE qty>received AND expected>?',(clock,)))
            candidates.extend(r[0] for r in db.execute('SELECT due FROM open_items o WHERE due>? AND amount>COALESCE((SELECT SUM(amount) FROM settlements s WHERE s.open_id=o.id),0)',(clock,)))
            month=tomorrow[:7];candidates.append(month_end(month))
        return min([info['end']]+[c for c in candidates if clock<c<=info['end']])

    def advance(self,run_id,mode='day',target=None,expected_revision=None,token=None):
        token=token or str(uuid.uuid4());payload=json.dumps(['advance',run_id,mode,target,expected_revision],sort_keys=True)
        stage=None
        with self.catalog() as catalog:
            catalog.execute('BEGIN IMMEDIATE')
            prior=self._prior(catalog,token,payload)
            if prior:catalog.rollback();return prior
            row=catalog.execute('SELECT * FROM runs WHERE id=?',(run_id,)).fetchone()
            require(row is not None,'실행을 찾을 수 없습니다');info=dict(row)
            if expected_revision is not None and expected_revision!=info['revision']:
                catalog.rollback();return dict(id=run_id,clock=info['clock'],revision=info['revision'],events=0,stale=True)
            scenario=json.loads((self.root/run_id/'scenario.json').read_text(encoding='utf-8'))
            require(fingerprint(scenario)==info['scenario_hash'],'실행 입력 변경 감지')
            source=self.root/run_id/'revisions'/str(info['revision'])/'simulation.sqlite3'
            existing=sqlite3.connect(source);existing.row_factory=sqlite3.Row
            try:until=self._target(info,scenario,mode,target,existing)
            finally:existing.close()
            if until==info['clock']:
                result=dict(id=run_id,clock=until,revision=info['revision'],events=0,stale=False)
                catalog.execute('INSERT INTO requests VALUES(?,?,?)',(token,payload,json.dumps(result)));catalog.commit();return result
            try:
                stage=Path(tempfile.mkdtemp(prefix='attempt-',dir=self.root/run_id))
                destination=stage/'simulation.sqlite3'
                original=sqlite3.connect(source);candidate=sqlite3.connect(destination)
                try:original.backup(candidate)
                finally:original.close();candidate.close()
                db=connect(str(destination))
                try:
                    count=(run_live if scenario.get('mode')=='live' else run)(db,scenario,until)
                    (export_live if scenario.get('mode')=='live' else export)(db,stage/'reports')
                finally:db.close()
                revision=info['revision']+1
                final=self.root/run_id/'revisions'/str(revision)
                require(not final.exists(),'실행 리비전 경로 충돌')
                stage.rename(final);stage=None
                result=dict(id=run_id,clock=until,revision=revision,events=count,stale=False)
                catalog.execute('UPDATE runs SET clock=?,revision=?,status=?,error=? WHERE id=?',(until,revision,'finished' if until==info['end'] else 'paused','',run_id))
                catalog.execute('INSERT INTO requests VALUES(?,?,?)',(token,payload,json.dumps(result)))
                catalog.commit();return result
            except Exception as exc:
                catalog.rollback()
                if stage:shutil.rmtree(stage,ignore_errors=True)
                catalog.execute('UPDATE runs SET status=?,error=? WHERE id=?',('error',str(exc),run_id));catalog.commit()
                raise BusinessError('진행 실패 — 직전 실행 보존: '+str(exc)) from exc

    def view(self,run_id,asof=None):
        info=self.info(run_id);require(info['clock'] is not None,'먼저 하루 이상 진행하세요')
        asof=asof or info['clock'];day(asof,'조회 기준일')
        require(info['start']<=asof<=info['clock'],'조회일은 이미 진행한 기간 안이어야 합니다')
        scenario=self.scenario(run_id);db=replay(scenario,asof)
        try:
            result=read_view(db,scenario,asof)
            result['run']=info
            result['last_transaction']=db.execute('SELECT MAX(date) FROM events').fetchone()[0]
            result['traces']={o['order']:trace(db,o['order']) for o in result['orders']}
            return result
        finally:db.close()

    def compare(self,identities,asof):
        require(len(identities)>=2,'비교할 실행을 2개 이상 선택하세요')
        infos=[self.info(i) for i in identities]
        require(len({r['start'] for r in infos})==1 and len({r['end'] for r in infos})==1,'비교 대상의 운영 시작일·종료일이 같아야 합니다')
        require(all(r['clock'] and r['clock']>=asof for r in infos),'모든 비교 실행을 같은 기준일까지 먼저 진행하세요')
        views=[self.view(i,asof) for i in identities]
        result=[]
        for view in views:
            row=dict(run_id=view['run']['id'],name=view['run']['name'],through=asof,**{k:view['summary'][k] for k in ['sales','cogs','profit','cash','wip','raw','fg','purchase','delivered','ontime','ontime_rate','late','total_delay']})
            result.append(row)
        return dict(metrics=result,orders=[dict(run_id=v['run']['id'],name=v['run']['name'],**{k:o[k] for k in ['order','qty','due','planned_finish','shipped','delay','forecast_delay']}) for v in views for o in v['orders']],capacity=[dict(run_id=v['run']['id'],name=v['run']['name'],**c) for v in views for c in v['centers']],conditions=[dict(run_id=v['run']['id'],name=v['run']['name'],scenario=self.scenario(v['run']['id'])) for v in views])

    def bundle(self,run_id):
        info=self.info(run_id);scenario=self.scenario(run_id)
        buffer=io.BytesIO()
        with zipfile.ZipFile(buffer,'w',zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('manifest.json',json.dumps(info,ensure_ascii=False,indent=2))
            archive.writestr('scenario.json',json.dumps(scenario,ensure_ascii=False,indent=2))
            archive.write(self.root/run_id/'revisions'/str(info['revision'])/'simulation.sqlite3','simulation.sqlite3')
            reports=self.root/run_id/'revisions'/str(info['revision'])/'reports'
            if reports.exists():
                for f in sorted(reports.glob('*')):
                    if f.is_file():archive.write(f,'reports/'+f.name)
            if info['clock']:
                view=self.view(run_id,info['clock'])
                archive.writestr('dashboard_summary.csv',csv_bytes([{k:v for k,v in view['summary'].items() if k!='counts'}]))
                archive.writestr('dashboard_monthly.csv',csv_bytes(view['financials']))
                archive.writestr('dashboard_trial.csv',csv_bytes(view['trial']))
        return buffer.getvalue()
