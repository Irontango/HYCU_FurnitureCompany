"""Authenticated local API. All mutations use the existing domain/application services."""
import io,json,os,uuid,zipfile
from datetime import date
from pathlib import Path
from typing import Annotated,Any,Literal
from fastapi import FastAPI,Depends,Request,Header
from fastapi.security import HTTPBearer,HTTPAuthorizationCredentials
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse,Response
from starlette.exceptions import HTTPException as StarletteHTTPException
from pydantic import BaseModel,ConfigDict,Field,SecretStr,StrictInt
from .api_security import AuthStore,ApiFault,digest
from .api_service import ApiChangeStore,command_context
from .accounting import BusinessError
from .run_service import csv_bytes

ROOT=Path(__file__).resolve().parents[1]
RunID=Annotated[str,Field(pattern=r'^[a-f0-9]{32}$')]
ChangeID=Annotated[str,Field(pattern=r'^CR-[a-f0-9]{16}$')]
class StrictModel(BaseModel):model_config=ConfigDict(extra='forbid')
class Login(StrictModel):
 username:Annotated[str,Field(min_length=1,max_length=32,pattern=r'^[A-Za-z][A-Za-z0-9_.-]*$')]
 password:Annotated[SecretStr,Field(min_length=1,max_length=128)]
class User(StrictModel):username:str;roles:list[str];actor:str
class LoginResult(StrictModel):access_token:str;token_type:str;expires_at:float;user:User
class Patch(StrictModel):
 quantities:dict[str,Annotated[StrictInt,Field(gt=0)]]|None=None
 due:date|None=None
class Mutation(StrictModel):expected_revision:Annotated[StrictInt,Field(ge=0)]
class NewRequest(Mutation):
 order:Annotated[str,Field(min_length=1,max_length=64,pattern=r'^[A-Za-z0-9_./-]+$')]
 action:Literal['change','cancel']
 patch:Patch=Field(default_factory=Patch)
 reason:Annotated[str,Field(min_length=1,max_length=500)]
class Transition(Mutation):reason:Annotated[str,Field(max_length=500)]=''
class Progress(Mutation):until:date
class Envelope(BaseModel):
 data:Any
 revision:int|None=None
 clock:str|None=None
 request_id:str
 replayed:bool=False
class FaultBody(BaseModel):code:str;message:str
class FaultResponse(BaseModel):error:FaultBody;request_id:str

def api_root(value):
 p=Path(value).resolve()
 legacy=[ROOT/'runtime',ROOT/'annual_runtime',ROOT/'change_runtime']+[Path(os.environ[x]).resolve() for x in ('ABC_DATA_DIR','ABC_ANNUAL_DIR','ABC_CHANGE_DIR') if x in os.environ]
 if any(p==x or p.is_relative_to(x) or x.is_relative_to(p) for x in legacy):raise ValueError('API 운영 영역과 기존 학습 데이터 경로가 겹칩니다')
 return p

def create_app(root=None,session_ttl=1800,clock=None):
 root=api_root(root or os.environ.get('ABC_API_DIR',str(ROOT/'api_runtime')))
 auth=AuthStore(root/'auth.sqlite3',ttl=session_ttl,**({'clock':clock} if clock else {}));store=ApiChangeStore(root/'business')
 app=FastAPI(title='ABC Furniture Operations API',version='7.0.0',description='Local single-company learning API. Bearer session, role/owner checks, atomic business commands.',responses={code:{'model':FaultResponse} for code in (401,403,404,409,422,429,500)})
 app.state.auth=auth;app.state.store=store
 bearer=HTTPBearer(auto_error=False)
 def operation(req):
  route=req.scope.get('route');return req.method+' '+(route.path if route else 'unmatched')
 def fail(req,status,code,message):
  req.state.code=code
  return JSONResponse(status_code=status,content=dict(error=dict(code=code,message=message),request_id=req.state.request_id),headers={'X-Request-ID':req.state.request_id,'Cache-Control':'no-store'})
 @app.middleware('http')
 async def trace(req,call_next):
  req.state.request_id=str(uuid.uuid4());req.state.user=None;req.state.code='OK';req.state.idem=None;req.state.revision=None
  try:response=await call_next(req)
  except Exception:response=fail(req,500,'INTERNAL_ERROR','처리에 실패했습니다. 직전 확정 상태를 확인하고 같은 키로 재시도하세요')
  response.headers['X-Request-ID']=req.state.request_id;response.headers['Cache-Control']='no-store'
  auth.audit(req.state.request_id,req.state.user,operation(req),response.status_code,req.state.code,req.path_params.get('rid') or req.path_params.get('jid'),req.path_params.get('cid'),req.state.idem,req.state.revision)
  return response
 @app.exception_handler(StarletteHTTPException)
 async def http_error(req,exc):return fail(req,exc.status_code,'HTTP_'+str(exc.status_code),'해당 API 경로 또는 메서드를 확인하세요')
 @app.exception_handler(ApiFault)
 async def api_error(req,exc):return fail(req,exc.status,exc.code,exc.message)
 @app.exception_handler(RequestValidationError)
 async def validation_error(req,exc):return fail(req,422,'INVALID_INPUT','입력 형식·필수 필드·허용 필드를 확인하세요')
 @app.exception_handler(BusinessError)
 async def business_error(req,exc):
  text=str(exc)
  if any(x in text for x in ('분석 후','재분석','버전 충돌')):return fail(req,409,'STALE_ANALYSIS','업무 상태가 달라졌습니다. 재분석·재승인하세요')
  if any(x in text for x in ('상태 전이','초안만','승인 가능','분석 가능','활성 요청과 충돌')):return fail(req,409,'INVALID_TRANSITION','현재 상태 또는 활성 요청과 충돌합니다')
  return fail(req,422,'BUSINESS_BLOCKED',text)
 def current(req:Request,credentials:HTTPAuthorizationCredentials|None=Depends(bearer)):
  if credentials is None:raise ApiFault(401,'AUTH_REQUIRED','로그인이 필요합니다')
  u=auth.authenticate(credentials.credentials);u['actor']='api:'+u['username'];req.state.user=u;return u
 def permitted(u,role=None):
  if role and role not in u['roles']:raise ApiFault(403,'FORBIDDEN','이 작업을 수행할 역할이 없습니다')
 def find_run(rid):
  if not any(r['id']==rid for r in store.list()):raise ApiFault(404,'NOT_FOUND','운영 실행을 찾을 수 없습니다')
 def find_change(rid,cid):
  find_run(rid)
  db=store._load(store.database(rid))
  try:r=db.execute('SELECT * FROM change_requests WHERE id=?',(cid,)).fetchone()
  finally:db.close()
  if r is None:raise ApiFault(404,'NOT_FOUND','변경 요청을 찾을 수 없습니다')
  return dict(r)
 def envelope(req,data,rid=None):
  i=store.info(rid) if rid else {};return dict(data=data,revision=i.get('revision'),clock=i.get('clock'),request_id=req.state.request_id,replayed=False)
 def mutate(req,u,rid,op,model,key,fn,cid=None):
  if key is None or not 1<=len(key)<=128 or any(ord(x)<33 or ord(x)>126 for x in key):raise ApiFault(422,'IDEMPOTENCY_KEY_REQUIRED','1~128자 멱등성 키가 필요합니다')
  find_run(rid);req.state.idem=digest(key)
  context=dict(user=u,request_id=req.state.request_id,operation=op,key=key,expected=model.expected_revision,payload=model.model_dump(mode='json'),change_id=cid)
  with command_context(context):result=fn()
  req.state.revision=result['revision'];return result
 @app.get('/health')
 def health():return {'status':'ok'}
 @app.post('/auth/login',response_model=LoginResult)
 def login(body:Login,req:Request):
  result=auth.login(body.username,body.password.get_secret_value(),req.client.host if req.client else 'local');result['user']['actor']='api:'+result['user']['username'];req.state.user=result['user'];return result
 @app.post('/auth/logout',response_model=Envelope)
 def logout(req:Request,u=Depends(current),credentials=Depends(bearer)):
  auth.logout(credentials.credentials);return envelope(req,{'logged_out':True})
 @app.get('/auth/me',response_model=User)
 def me(u=Depends(current)):return u
 @app.get('/runs',response_model=Envelope)
 def runs(req:Request,u=Depends(current)):return envelope(req,store.list())
 @app.get('/runs/{rid}',response_model=Envelope)
 def get_run(rid:RunID,req:Request,u=Depends(current)):
  find_run(rid)
  with store.catalog() as lock:
   lock.execute('BEGIN IMMEDIATE');result=envelope(req,store.info(rid),rid);lock.rollback()
  return result
 @app.get('/runs/{rid}/view',response_model=Envelope)
 def get_view(rid:RunID,req:Request,asof:date|None=None,u=Depends(current)):
  find_run(rid)
  with store.catalog() as lock:
   lock.execute('BEGIN IMMEDIATE');result=envelope(req,store.view(rid,asof.isoformat() if asof else None),rid);lock.rollback()
  return result
 @app.get('/runs/{rid}/audit',response_model=Envelope)
 def get_audit(rid:RunID,req:Request,asof:date|None=None,u=Depends(current)):
  find_run(rid);day=asof.isoformat() if asof else None
  with store.catalog() as lock:
   lock.execute('BEGIN IMMEDIATE');v=store.view(rid,day);result=envelope(req,dict(domain=v['audit'],commands=store.command_audit(rid,day),access=[] if asof else auth.audit_rows(rid)),rid);lock.rollback()
  return result
 @app.post('/runs/{rid}/requests',response_model=Envelope)
 def new_request(rid:RunID,body:NewRequest,req:Request,u=Depends(current),key:str|None=Header(default=None,alias='Idempotency-Key')):
  permitted(u,'sales');patch=body.patch.model_dump(mode='json',exclude_none=True)
  return mutate(req,u,rid,'create_request',body,key,lambda:store.request(rid,body.order,body.action,patch,body.reason,u['actor']))
 def change_command(rid,cid,cmd,body,req,u,key):
  permitted(u,{'submit':'sales','withdraw':'sales','analyze':'planner','approve':'approver','reject':'approver'}[cmd]);r=find_change(rid,cid)
  if not r['requester'].startswith('api:'):raise ApiFault(409,'LEGACY_REQUEST_READONLY','원본 학습 도구의 요청은 이 API에서 변경하지 않습니다')
  if cmd in ('submit','withdraw') and r['requester']!=u['actor']:raise ApiFault(403,'NOT_OWNER','본인 요청만 제출·철회할 수 있습니다')
  if cmd=='approve' and r['requester']==u['actor']:raise ApiFault(403,'SELF_APPROVAL','자기 요청은 승인할 수 없습니다')
  fn=(lambda:store.analyze(rid,cid,u['actor'])) if cmd=='analyze' else (lambda:store.transition(rid,cid,cmd,u['actor'],body.reason))
  return mutate(req,u,rid,cmd+':'+cid,body,key,fn,cid)
 def endpoint(cmd):
  def handler(rid:RunID,cid:ChangeID,body:Transition,req:Request,u=Depends(current),key:str|None=Header(default=None,alias='Idempotency-Key')):
   return change_command(rid,cid,cmd,body,req,u,key)
  handler.__name__='request_'+cmd;return handler
 for cmd in ('submit','withdraw','analyze','approve','reject'):app.add_api_route('/runs/{rid}/requests/{cid}/'+cmd,endpoint(cmd),methods=['POST'],response_model=Envelope)
 @app.post('/runs/{rid}/advance',response_model=Envelope)
 def advance(rid:RunID,body:Progress,req:Request,u=Depends(current),key:str|None=Header(default=None,alias='Idempotency-Key')):
  permitted(u,'operator');return mutate(req,u,rid,'advance',body,key,lambda:store.advance(rid,body.until.isoformat()))
 @app.get('/runs/{rid}/export')
 def export(rid:RunID,req:Request,format:Literal['zip','orders_csv']='zip',u=Depends(current)):
  find_run(rid)
  # Serialize read/export against catalog publications; old immutable files remain intact.
  with store.catalog() as lock:
   lock.execute('BEGIN IMMEDIATE')
   if format=='orders_csv':
    v=store.view(rid);data=csv_bytes([{k:x for k,x in r.items() if k not in ('lines','work_orders')} for r in v['orders']]);media='text/csv';filename='orders.csv'
   else:
    data=store.bundle(rid)
    buffer=io.BytesIO(data)
    with zipfile.ZipFile(buffer,'a',zipfile.ZIP_DEFLATED) as archive:
     archive.writestr('api_access_audit.csv',csv_bytes(auth.audit_rows(rid)))
     archive.writestr('api_commands.csv',csv_bytes(store.command_audit(rid)))
     archive.writestr('api_manifest.json',json.dumps(dict(run_id=rid,revision=store.info(rid)['revision'],request_id=req.state.request_id),ensure_ascii=False))
    data=buffer.getvalue();media='application/zip';filename='run.zip'
   lock.rollback()
  return Response(data,media_type=media,headers={'Content-Disposition':'attachment; filename='+filename})
 from .job_api import install_jobs
 install_jobs(app,root,current,permitted,StrictModel)
 return app
