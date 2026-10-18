"""Durable local jobs. Experiment catalog owns committed business checkpoints."""
import copy,hashlib,io,json,os,sqlite3,time,uuid,zipfile
from contextlib import contextmanager,closing
from datetime import date,timedelta
from pathlib import Path
from .annual_model import validate,scenario,CASES
from .experiment import ExperimentStore,records,statistics_report,summarize,classify
from .api_security import ApiFault,digest
from .db import connect
from .live_simulation import run_live
from .engine import encode
from .run_service import csv_bytes
from .advanced_reports import export_live

VERSION='7.0.0'
TERMINAL=('completed','failed','cancelled')
SCHEMA='''
CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,kind TEXT NOT NULL,input TEXT NOT NULL,input_hash TEXT NOT NULL,status TEXT NOT NULL,revision INTEGER NOT NULL,created REAL NOT NULL,updated REAL NOT NULL,owner TEXT,heartbeat REAL,attempt INTEGER NOT NULL,experiment TEXT,error TEXT NOT NULL,artifact TEXT);
CREATE TABLE IF NOT EXISTS receipts(identity TEXT PRIMARY KEY,payload_hash TEXT NOT NULL,response TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS audit(seq INTEGER PRIMARY KEY,job TEXT,at REAL NOT NULL,actor TEXT NOT NULL,roles TEXT NOT NULL,request_id TEXT NOT NULL,operation TEXT NOT NULL,key_fingerprint TEXT,attempt INTEGER NOT NULL,outcome TEXT NOT NULL);
'''

def normalize(kind,config):
 try:
  allowed=set(json.loads((Path(__file__).resolve().parents[1]/'data/annual_config.json').read_text(encoding='utf-8')))
  if set(config)!=allowed:raise ValueError()
  c=validate(config)
  if type(c['horizon_days']) is not int or not 3<=c['horizon_days']<=730:raise ValueError()
  if set(c['delay_bps'])!={'S01','S02','S03'}:raise ValueError()
  if any(set(c[k])!={'values','weights'} for k in ('weekly_count','quantity','due_workdays','extra_workdays','notice_workdays')):raise ValueError()
  if kind=='single' and c['replications']!=1:raise ValueError()
  if kind not in ('single','comparison'):raise ValueError()
  return dict(schema_version=1,engine_version=VERSION,kind=kind,config=c,cases=['baseline'] if kind=='single' else list(CASES))
 except (Exception,) as exc:raise ApiFault(422,'INVALID_JOB_INPUT','연간 입력 필드·분포·기간·반복 수를 확인하세요. 단일 실행은 반복1입니다') from exc

class JobStore:
 def __init__(self,root):
  self.root=Path(root).resolve();self.root.mkdir(parents=True,exist_ok=True);self.annual=ExperimentStore(self.root/'annual')
  with self.db() as db:db.executescript(SCHEMA)
 @contextmanager
 def db(self):
  db=sqlite3.connect(self.root/'jobs.sqlite3',timeout=30);db.row_factory=sqlite3.Row
  try:yield db
  finally:db.close()
 def row(self,jid):
  with self.db() as db:r=db.execute('SELECT * FROM jobs WHERE id=?',(jid,)).fetchone()
  if not r:raise ApiFault(404,'JOB_NOT_FOUND','작업을 찾을 수 없습니다')
  r=dict(r);r['input']=json.loads(r['input']);return r
 def audit(self,db,jid,actor,roles,request_id,op,key=None,attempt=0,outcome='OK'):
  db.execute('INSERT INTO audit(job,at,actor,roles,request_id,operation,key_fingerprint,attempt,outcome) VALUES(?,?,?,?,?,?,?,?,?)',(jid,time.time(),actor,encode(roles),request_id,op,digest(key) if key else None,attempt,outcome))
 def command(self,user,request_id,key,op,payload,jid=None):
  if not key or not 1<=len(key)<=128 or any(ord(c)<33 or ord(c)>126 for c in key):raise ApiFault(422,'IDEMPOTENCY_KEY_REQUIRED','멱등성 키가 필요합니다')
  identity=digest(encode([user['username'],jid,op,key]));ph=digest(encode(payload))
  try:
   with self.db() as db:
    db.execute('BEGIN IMMEDIATE');prior=db.execute('SELECT * FROM receipts WHERE identity=?',(identity,)).fetchone()
    if prior:
     if prior['payload_hash']!=ph:raise ApiFault(409,'IDEMPOTENCY_CONFLICT','같은 키의 입력이 다릅니다')
     result=json.loads(prior['response']);result['replayed']=True;return result
    if op=='create':
     value=normalize(payload['kind'],payload['config']);jid=uuid.uuid4().hex;now=time.time()
     db.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(jid,value['kind'],encode(value),digest(encode(value)),'queued',0,now,now,None,None,0,None,'',None))
    elif op=='report':
     parent=self.row(jid)
     if not parent['experiment'] or not any(r['id']==payload['run_id'] and r['clock'] for r in self.annual.runs(parent['experiment'])):raise ApiFault(422,'NO_CHECKPOINT','선택한 실행에 완료된 일 체크포인트가 없습니다')
     source=jid;jid=uuid.uuid4().hex;value=dict(parent=source,run_id=payload['run_id'],schema_version=1,engine_version=VERSION);now=time.time()
     db.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(jid,'report',encode(value),digest(encode(value)),'queued',0,now,now,None,None,0,None,'',None))
    else:
     r=db.execute('SELECT * FROM jobs WHERE id=?',(jid,)).fetchone()
     if not r:raise ApiFault(404,'JOB_NOT_FOUND','작업을 찾을 수 없습니다')
     if payload['expected_revision']!=r['revision']:raise ApiFault(409,'JOB_CONFLICT','작업 상태가 오래됐습니다. 다시 조회하세요')
     status=r['status']
     if op=='pause' and status in ('queued','running'):target='paused' if status=='queued' else 'pause_requested'
     elif op=='resume' and status=='paused':target='queued'
     elif op=='cancel' and status in ('queued','paused','running','pause_requested'):target='cancelled' if status in ('queued','paused') else 'cancel_requested'
     else:raise ApiFault(409,'JOB_TRANSITION','현재 상태에서는 해당 제어를 할 수 없습니다')
     db.execute('UPDATE jobs SET status=?,revision=revision+1,updated=? WHERE id=?',(target,time.time(),jid))
    r=db.execute('SELECT revision,status,attempt FROM jobs WHERE id=?',(jid,)).fetchone();result=dict(job_id=jid,revision=r['revision'],status=r['status'],request_id=request_id,replayed=False)
    self.audit(db,jid,user['username'],user['roles'],request_id,op,key,r['attempt']);db.execute('INSERT INTO receipts VALUES(?,?,?)',(identity,ph,encode(result)));db.commit();return result
  except ApiFault as exc:
   with self.db() as db:self.audit(db,jid,user['username'],user['roles'],request_id,op,key,outcome=exc.code);db.commit()
   raise
 def list(self):
  with self.db() as db:ids=[r[0] for r in db.execute('SELECT id FROM jobs ORDER BY created,id')]
  return [self.info(i,include_runs=False) for i in ids]
 def info(self,jid,include_runs=True):
  r=self.row(jid);runs=self.annual.runs(r['experiment']) if r['experiment'] else []
  if r['kind']!='report':
   c=r['input']['config'];total=c['replications']*len(r['input']['cases']);days=(date.fromisoformat(c['end'])-date.fromisoformat(c['start'])).days+1
   done=sum(x['status']=='ok' for x in runs);failed=sum(x['status'] in ('error','cash_shortfall','planning_impossible') for x in runs);started=sum(bool(x['clock']) and x['status'] in ('pending','paused','running') for x in runs)
   r['progress']=dict(success=done,failed=failed,cancelled=started if r['status']=='cancelled' else 0,in_progress=started if r['status']!='cancelled' else 0,unexecuted=total-len([x for x in runs if x['clock'] or x['status'] not in ('pending','paused')]),total_runs=total,committed_days=sum((date.fromisoformat(x['clock'])-date.fromisoformat(c['start'])).days+1 for x in runs if x['clock']),total_days=days*total,current=next((dict(run_id=x['id'],rep=x['rep'],case=x['case_name'],clock=x['clock']) for x in runs if x['status'] in ('pending','paused','running')),None))
  if include_runs:
   if r['status']=='cancelled':
    runs=copy.deepcopy(runs)
    for x in runs:
     if x['status'] in ('pending','paused','running'):x['status']='cancelled' if x['clock'] else 'not_started'
   r['runs']=runs
  return r
 def result(self,jid):
  j=self.info(jid);runs=j['runs'];cases=j['input'].get('cases',[])
  result=statistics_report([x for x in runs if x['status'] not in ('cancelled','not_started')],cases)
  for f in result['frequencies']:
   group=[x for x in runs if x['case_name']==f['case']];valid=[x for x in group if x['status'] in ('ok','cash_shortfall','planning_impossible')]
   f.update(requested=j['input']['config']['replications'],cancelled=sum(x['status']=='cancelled' for x in group),unexecuted=j['input']['config']['replications']-len([x for x in group if x['clock'] or x['status'] in ('ok','cash_shortfall','planning_impossible','error')]),outcome_sample=len(valid),cash_shortfall_rate=sum(x['status']=='cash_shortfall' for x in valid)/len(valid) if valid else None,rate_condition='observed business outcomes; technical errors/cancelled/unexecuted excluded')
  result.update(job=j,provisional=j['status']!='completed',counts=j.get('progress'),paired_condition='both cases successful with nonmissing metric; difference case minus baseline');return result
 def snapshot(self,jid,rid):
  j=self.row(jid)
  if not j['experiment']:raise ApiFault(422,'NO_CHECKPOINT','확정된 체크포인트가 없습니다')
  con=connect(':memory:')
  try:
   with self.annual.catalog() as cat:
    cat.execute('BEGIN IMMEDIATE');r=cat.execute('SELECT * FROM runs WHERE experiment=? AND id=?',(j['experiment'],rid)).fetchone()
    if not r:raise ApiFault(404,'RUN_NOT_FOUND','이 작업의 반복 실행이 아닙니다')
    if not r['clock']:raise ApiFault(422,'NO_CHECKPOINT','확정된 체크포인트가 없습니다')
    with closing(sqlite3.connect(self.annual.database(rid).as_uri()+'?mode=ro',uri=True)) as src:src.backup(con)
    cat.rollback()
   return summarize(con,self.annual.input(rid))
  finally:con.close()
 def history(self,jid):
  self.row(jid)
  with self.db() as db:return records(db,'SELECT * FROM audit WHERE job=? ORDER BY seq',(jid,))
 def export(self,jid):
  value=self.result(jid);buf=io.BytesIO()
  with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
   z.writestr('result.json',json.dumps(value,ensure_ascii=False,indent=2));z.writestr('input.json',json.dumps(value['job']['input'],ensure_ascii=False,indent=2));z.writestr('audit.csv',csv_bytes(self.history(jid)))
   for k in ('statistics','differences','frequencies','observations','paired_observations'):z.writestr(k+'.csv',csv_bytes(value[k]))
  return buf.getvalue()

class Worker:
 def __init__(self,store):self.store=store;self.owner=uuid.uuid4().hex;self.lock=None
 def __enter__(self):
  self.lock=sqlite3.connect(self.store.root/'worker_exclusive.sqlite3',timeout=0)
  self.lock.execute('CREATE TABLE IF NOT EXISTS singleton(id INTEGER PRIMARY KEY)')
  try:self.lock.execute('BEGIN IMMEDIATE')
  except sqlite3.OperationalError:self.lock.close();raise RuntimeError('다른 worker가 실행 중입니다')
  # Acquiring the OS-managed writer lock proves the previous worker has exited.
  with self.store.db() as db:
   for r in db.execute("SELECT * FROM jobs WHERE status IN ('running','pause_requested','cancel_requested')").fetchall():
    target={'running':'queued','pause_requested':'paused','cancel_requested':'cancelled'}[r['status']];db.execute('UPDATE jobs SET status=?,owner=NULL,revision=revision+1 WHERE id=?',(target,r['id']));self.store.audit(db,r['id'],'worker:'+self.owner,[],'recovery','recover',attempt=r['attempt'],outcome=target)
   db.commit()
  return self
 def __exit__(self,*args):self.lock.rollback();self.lock.close()
 def fault(self,point):pass # tests inject process death or exception only; no public fault API
 def beat(self):
  with self.store.db() as db:db.execute('UPDATE jobs SET heartbeat=? WHERE owner=? AND status IN (\'running\',\'pause_requested\',\'cancel_requested\')',(time.time(),self.owner));db.commit()
 def finish(self,jid,status,error='',artifact=None):
  with self.store.db() as db:
   r=db.execute('SELECT * FROM jobs WHERE id=?',(jid,)).fetchone()
   if r['status']=='cancel_requested':status='cancelled'
   elif r['status']=='pause_requested' and status not in ('completed','failed'):status='paused'
   db.execute('UPDATE jobs SET status=?,revision=revision+1,updated=?,heartbeat=?,error=?,artifact=COALESCE(?,artifact) WHERE id=?',(status,time.time(),time.time(),error,artifact,jid));self.store.audit(db,jid,'worker:'+self.owner,[],'worker',status,attempt=r['attempt'],outcome=error or 'OK');db.commit()
 def step(self):
  with self.store.db() as db:
   db.execute('BEGIN IMMEDIATE');r=db.execute("SELECT * FROM jobs WHERE status IN ('queued','running','pause_requested','cancel_requested') ORDER BY (kind='report') DESC,created,id LIMIT 1").fetchone()
   if not r:return False
   r=dict(r);jid=r['id']
   if r['status'] in ('pause_requested','cancel_requested'):
    target='paused' if r['status']=='pause_requested' else 'cancelled';db.rollback();self.finish(jid,target);return True
   if r['status']=='queued':
    db.execute("UPDATE jobs SET status='running',owner=?,attempt=attempt+1,revision=revision+1,heartbeat=?,updated=? WHERE id=?",(self.owner,time.time(),time.time(),jid));self.store.audit(db,jid,'worker:'+self.owner,[],'worker','claim',attempt=r['attempt']+1)
   db.commit()
  try:
   r=self.store.row(jid)
   if r['input'].get('engine_version')!=VERSION or digest(encode(r['input']))!=r['input_hash']:raise RuntimeError('immutable input/version mismatch')
   if r['kind']=='report':self.report(r);return True
   if not r['experiment']:
    value=r['input'];eid=self.store.annual.create(value['config'],value['cases'],token=jid);self.fault('after_initialize')
    with self.store.db() as db:db.execute('UPDATE jobs SET experiment=? WHERE id=?',(eid,jid));db.commit()
   else:eid=r['experiment']
   self.day(eid);self.fault('after_business_commit');self.beat()
   with self.store.annual.catalog() as cat:
    pending=cat.execute("SELECT COUNT(*) FROM runs WHERE experiment=? AND status IN ('pending','paused','running')",(eid,)).fetchone()[0];errors=cat.execute("SELECT COUNT(*) FROM runs WHERE experiment=? AND status='error'",(eid,)).fetchone()[0]
   if not pending:self.finish(jid,'failed' if errors else 'completed','ENGINE_RUN_ERRORS' if errors else '')
   else:
    current=self.store.row(jid)
    if current['status'] in ('pause_requested','cancel_requested'):self.finish(jid,'paused' if current['status']=='pause_requested' else 'cancelled')
  except Exception as exc:self.finish(jid,'failed','WORKER_ERROR:'+type(exc).__name__)
  return True
 def day(self,eid):
  annual=self.store.annual;config=annual.get(eid)
  with annual.catalog() as cat:
   cat.execute('BEGIN IMMEDIATE');row=cat.execute("SELECT * FROM runs WHERE experiment=? AND status IN ('pending','paused','running') ORDER BY rep,case_name LIMIT 1",(eid,)).fetchone()
   if row is None:return
   r=dict(row);s=annual.input(r['id'])
   if s!=scenario(config['config'],r['rep'],r['case_name']):raise RuntimeError('immutable scenario changed')
   day=s['start'] if not r['clock'] else (date.fromisoformat(r['clock'])+timedelta(days=1)).isoformat();con=connect(':memory:');folder=annual.folder(r['id']);source=folder/r['dbfile'];candidate=folder/('day-'+uuid.uuid4().hex+'.sqlite3');started=time.monotonic()
   with closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True)) as src:src.backup(con)
   try:
    run_live(con,s,day);status='ok' if day==s['end'] else 'paused';summary=summarize(con,s) if status=='ok' else None
    with closing(sqlite3.connect(candidate)) as target:con.backup(target)
    self.fault('before_business_commit')
    cat.execute('UPDATE runs SET status=?,clock=?,summary=?,dbfile=?,elapsed=elapsed+? WHERE id=?',(status,day,json.dumps(summary) if summary else None,candidate.name,time.monotonic()-started,r['id']));cat.commit()
   except Exception as exc:
    cat.rollback()
    if candidate.exists():candidate.unlink()
    # Last complete day remains authoritative; failed day's private memory is discarded.
    cat.execute('UPDATE runs SET status=?,error=?,elapsed=elapsed+? WHERE id=?',(classify(exc),type(exc).__name__+': '+str(exc) if classify(exc)!='error' else 'ENGINE_ERROR:'+type(exc).__name__,time.monotonic()-started,r['id']));cat.commit()
   finally:con.close()
   if candidate.exists() and source.name!='simulation.sqlite3':
    try:source.unlink(missing_ok=True)
    except OSError:pass # committed catalog is authoritative; cleanup may be retried offline
 def report(self,r):
  value=r['input'];parent=self.store.row(value['parent']);annual=self.store.annual;rid=value['run_id'];source=annual.database(rid);folder=self.store.root/'reports'/r['id'];folder.mkdir(parents=True,exist_ok=True);con=connect(':memory:')
  try:
   with closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True)) as src:src.backup(con)
   export_live(con,folder);summary=summarize(con,annual.input(rid))
   for label,rows in [('orders',summary['orders']),('monthly',summary['monthly']),('capacity',summary['capacity'])]:(folder/(label+'.csv')).write_bytes(csv_bytes(rows))
   (folder/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8');(folder/'scenario.json').write_text(json.dumps(annual.input(rid),ensure_ascii=False),encoding='utf-8')
   with closing(sqlite3.connect(folder/'checkpoint.sqlite3')) as target:con.backup(target)
   path=folder/'details.zip'
   with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as z:
    for p in sorted(folder.iterdir()):
     if p!=path and p.is_file():z.write(p,p.name)
   self.finish(r['id'],'completed',artifact=str(path.relative_to(self.store.root)))
  finally:con.close()
