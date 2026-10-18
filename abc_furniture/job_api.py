"""Annual job HTTP adapter, sharing v6 authentication and server-side roles."""
import io,json,zipfile
from typing import Annotated,Literal
from fastapi import Depends,Header,Request
from fastapi.responses import Response
from pydantic import Field
from .api_security import ApiFault,digest
from .jobs import JobStore

def install_jobs(app,root,current,permitted,StrictModel):
 from pydantic import StrictInt
 from .api_app import Mutation
 class CreateJob(StrictModel):
  kind:Literal['single','comparison']
  config:dict
 class JobControl(Mutation):pass
 class ReportJob(StrictModel):run_id:Annotated[str,Field(pattern=r'^[a-f0-9]{32}$')]
 JobID=Annotated[str,Field(pattern=r'^[a-f0-9]{32}$')]
 store=JobStore(root/'jobs');app.state.jobs=store
 def envelope(req,data):return dict(data=data,request_id=req.state.request_id)
 def operate(req,u,key,op,payload,jid=None):
  permitted(u,'operator');req.state.idem=digest(key) if key else None
  return store.command(u,req.state.request_id,key,op,payload,jid)
 @app.get('/job-template')
 def template(req:Request,u=Depends(current)):
  from pathlib import Path
  return envelope(req,json.loads((Path(__file__).resolve().parents[1]/'data/annual_config.json').read_text(encoding='utf-8')))
 @app.post('/jobs',status_code=202)
 def create_job(body:CreateJob,req:Request,u=Depends(current),key:str|None=Header(None,alias='Idempotency-Key')):return operate(req,u,key,'create',body.model_dump())
 @app.get('/jobs')
 def jobs(req:Request,u=Depends(current)):return envelope(req,store.list())
 @app.get('/jobs/{jid}')
 def detail(jid:JobID,req:Request,u=Depends(current)):return envelope(req,store.info(jid))
 @app.get('/jobs/{jid}/results')
 def results(jid:JobID,req:Request,u=Depends(current)):
  if store.row(jid)['kind']=='report':raise ApiFault(422,'REPORT_JOB','상세 보고서 작업은 다운로드를 사용하세요')
  return envelope(req,store.result(jid))
 @app.get('/jobs/{jid}/audit')
 def audit(jid:JobID,req:Request,u=Depends(current)):return envelope(req,store.history(jid))
 def endpoint(cmd):
  def handler(jid:JobID,body:JobControl,req:Request,u=Depends(current),key:str|None=Header(None,alias='Idempotency-Key')):return operate(req,u,key,cmd,body.model_dump(),jid)
  handler.__name__='job_'+cmd;return handler
 for cmd in ('pause','resume','cancel'):app.add_api_route('/jobs/{jid}/'+cmd,endpoint(cmd),methods=['POST'])
 @app.post('/jobs/{jid}/reports',status_code=202)
 def report(jid:JobID,body:ReportJob,req:Request,u=Depends(current),key:str|None=Header(None,alias='Idempotency-Key')):return operate(req,u,key,'report',body.model_dump(),jid)
 @app.get('/jobs/{jid}/runs/{rid}')
 def run_snapshot(jid:JobID,rid:JobID,req:Request,u=Depends(current)):return envelope(req,store.snapshot(jid,rid))
 @app.get('/jobs/{jid}/runs/{rid}/trace')
 def trace(jid:JobID,rid:JobID,order:str,req:Request,u=Depends(current)):
  j=store.row(jid)
  if not j['experiment'] or not any(r['id']==rid for r in store.annual.runs(j['experiment'])):raise ApiFault(404,'RUN_NOT_FOUND','이 작업의 반복 실행이 아닙니다')
  with store.annual.catalog() as lock:
   lock.execute('BEGIN IMMEDIATE');result=envelope(req,store.annual.trace(rid,order));lock.rollback()
  return result
 @app.get('/jobs/{jid}/download')
 def download(jid:JobID,req:Request,u=Depends(current)):
  j=store.row(jid)
  if j['kind']=='report':
   if not j['artifact']:raise ApiFault(409,'REPORT_NOT_READY','보고서가 아직 생성되지 않았습니다')
   data=(store.root/j['artifact']).read_bytes()
  else:data=store.export(jid)
  return Response(data,media_type='application/zip',headers={'Content-Disposition':'attachment; filename="job-result.zip"'})
