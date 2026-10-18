"""API application boundary; receipt + domain state + HTTP audit share one published revision."""
import contextvars,json
from contextlib import contextmanager
from .change_service import ChangeStore
from .api_security import ApiFault,digest
from .change_domain import audit
from .engine import encode
from .accounting import require

CONTEXT=contextvars.ContextVar('api_command',default=None)
SCHEMA='''
CREATE TABLE IF NOT EXISTS api_receipts(identity TEXT PRIMARY KEY,payload_hash TEXT NOT NULL,response TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS api_command_audit(seq INTEGER PRIMARY KEY,request_id TEXT NOT NULL,username TEXT NOT NULL,roles TEXT NOT NULL,operation TEXT NOT NULL,idem_fingerprint TEXT NOT NULL,change_id TEXT,domain_audit_from INTEGER,domain_audit_through INTEGER,revision INTEGER NOT NULL);
'''

@contextmanager
def command_context(value):
 token=CONTEXT.set(value)
 try:yield
 finally:CONTEXT.reset(token)

class ApiChangeStore(ChangeStore):
 def _edit(self,rid,fn,token=None,payload=None):
  ctx=CONTEXT.get()
  if ctx is None:raise ApiFault(403,'TRUSTED_BOUNDARY_REQUIRED','API 업무는 인증된 요청 문맥이 필요합니다')
  self.scenario(rid)
  with self.catalog() as cat:
   cat.execute('BEGIN IMMEDIATE')
   row=cat.execute('SELECT * FROM controlled_runs WHERE id=?',(rid,)).fetchone()
   if row is None:raise ApiFault(404,'NOT_FOUND','운영 실행을 찾을 수 없습니다')
   info=dict(row);path=cat.execute('SELECT file FROM controlled_revisions WHERE run_id=? AND revision=?',(rid,info['revision'])).fetchone()[0];db=self._load(self.root/rid/path)
   try:
    db.executescript(SCHEMA)
    identity=digest(encode([ctx['user']['username'],rid,ctx['operation'],ctx['key']]))
    payload_hash=digest(encode(ctx['payload']))
    prior=db.execute('SELECT * FROM api_receipts WHERE identity=?',(identity,)).fetchone()
    if prior:
     if prior['payload_hash']!=payload_hash:raise ApiFault(409,'IDEMPOTENCY_CONFLICT','같은 멱등성 키에 다른 입력을 사용할 수 없습니다')
     result=json.loads(prior['response']);result['replayed']=True;return result
    if ctx['expected']!=info['revision']:raise ApiFault(409,'STATE_CONFLICT','화면 상태가 오래됐습니다. 새로 조회한 뒤 다시 요청하세요')
    start=db.execute('SELECT COALESCE(MAX(seq),0) FROM change_audit').fetchone()[0]
    result,clock=fn(db,info['clock']);end=db.execute('SELECT COALESCE(MAX(seq),0) FROM change_audit').fetchone()[0]
    change=ctx.get('change_id') or (result if isinstance(result,str) and result.startswith('CR-') else None)
    response=dict(data=result,revision=info['revision']+1,clock=clock,request_id=ctx['request_id'],replayed=False)
    with db:
     db.execute('INSERT INTO api_receipts VALUES(?,?,?)',(identity,payload_hash,encode(response)))
     db.execute('INSERT INTO api_command_audit(request_id,username,roles,operation,idem_fingerprint,change_id,domain_audit_from,domain_audit_through,revision) VALUES(?,?,?,?,?,?,?,?,?)',(ctx['request_id'],ctx['user']['username'],encode(ctx['user']['roles']),ctx['operation'],digest(ctx['key']),change,start+1 if end>start else None,end if end>start else None,info['revision']+1))
    self._publish(cat,rid,db,clock,info['revision']+1);cat.commit();return response
   finally:db.close()
 def advance(self,rid,until):
  s=self.scenario(rid)
  def op(db,clock):
   from datetime import date,timedelta
   expected=(date.fromisoformat(clock)+timedelta(days=1)).isoformat()
   require(until==expected and until<=s['end'],'API 진행은 다음 달력 하루만 허용합니다')
   self.advance_day(db,s,until)
   return dict(clock=until),until
  return self._edit(rid,op)
 def command_audit(self,rid,asof=None):
  db=self._load(self.database(rid,asof))
  try:
   if not db.execute("SELECT 1 FROM sqlite_master WHERE name='api_command_audit'").fetchone():return []
   return [dict(r) for r in db.execute('SELECT * FROM api_command_audit ORDER BY seq')]
  finally:db.close()
