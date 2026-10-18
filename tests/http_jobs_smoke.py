"""Real API + separate worker, safe control, 31 annual inputs; sanitized evidence."""
import io,json,os,subprocess,sys,time,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))
from api_harness import RunningAPI
from abc_furniture.portal_client import PortalClient
from abc_furniture.experiment import ExperimentStore,summarize
from abc_furniture.db import connect
from abc_furniture.annual_model import scenario
from abc_furniture.live_simulation import run_live
from abc_furniture.run_service import csv_bytes

def main():
 started=time.monotonic();folder=ROOT/'output/validation';folder.mkdir(parents=True,exist_ok=True);checks=[];comparisons=[]
 with RunningAPI() as server:
  def login(name):
   data=PortalClient(server.url).call('POST','/auth/login',dict(username=name,password=server.passwords[name]));return PortalClient(server.url,data['access_token'])
  op=login('operator');reader=login('viewer')
  def create(c,kind,key):return op.call('POST','/jobs',dict(kind=kind,config=c),key)['job_id']
  def info(j):return reader.call('GET','/jobs/'+j)['data']
  def control(j,cmd):return op.call('POST','/jobs/'+j+'/'+cmd,dict(expected_revision=info(j)['revision']),cmd+'-'+str(time.monotonic_ns()))
  def wait(j,states,timeout=30):
   end=time.monotonic()+timeout
   while True:
    value=info(j)
    if value['status'] in states:return value
    if time.monotonic()>end:raise AssertionError('job timeout '+value['status'])
    time.sleep(.05)
  c=json.loads((ROOT/'data/annual_config.json').read_text(encoding='utf-8'));c.update(replications=1,end='2027-02-05');t=time.monotonic();j=create(c,'single','http-small');latency=time.monotonic()-t;assert info(j)['status']=='queued';assert create(c,'single','http-small')==j
  cmd=[sys.executable,'run_worker.py','--root',str(server.root),'--tick-seconds','.02'];worker=subprocess.Popen(cmd,cwd=ROOT,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
  try:
   while info(j)['progress']['committed_days']<3:time.sleep(.03)
   control(j,'pause');paused=wait(j,{'paused'});days=paused['progress']['committed_days'];time.sleep(.15);assert info(j)['progress']['committed_days']==days
   op.call('POST','/auth/logout',{});assert info(j)['status']=='paused';op=login('operator');control(j,'resume');done=wait(j,{'completed','failed'});assert done['status']=='completed'
   db=connect(':memory:');s=scenario(c,0);run_live(db,s);assert done['runs'][0]['summary']==summarize(db,s);db.close()
   snapshot=reader.call('GET','/jobs/'+j+'/runs/'+done['runs'][0]['id'])['data'];assert snapshot==done['runs'][0]['summary']
   report=op.call('POST','/jobs/'+j+'/reports',dict(run_id=done['runs'][0]['id']),'details')['job_id'];assert wait(report,{'completed','failed'})['status']=='completed'
   data=reader.call('GET','/jobs/'+report+'/download',binary=True)
   with zipfile.ZipFile(io.BytesIO(data)) as z:assert z.testzip() is None;content=b''.join(z.read(n) for n in z.namelist())
   for v in list(server.passwords.values())+[op.token,reader.token]:assert v.encode() not in content
   (folder/'v7_http_details.zip').write_bytes(data);(folder/'v7_http_summary.zip').write_bytes(reader.call('GET','/jobs/'+j+'/download',binary=True))
   checks.append(dict(flow='register-pause-logout-resume-complete-report-download',result='PASS',registration_seconds=latency,paused_committed_days=days))
  finally:worker.terminate();worker.wait(timeout=5)
  if '--small-only' in sys.argv:
   result=dict(result='PASS',actual_http=True,separate_worker=True,checks=checks,total_elapsed=time.monotonic()-started);(folder/'v7_http_small.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(result,ensure_ascii=False));return 0
  old=ExperimentStore(ROOT/'annual_runtime');index=json.loads((old.root/'demo_index.json').read_text(encoding='utf-8'));jobs=[]
  for label,eid in index.items():
   e=old.get(eid);jid=create(e['config'],'single' if len(e['cases'])==1 else 'comparison','annual-'+label);jobs.append((label,eid,jid))
  begin=time.monotonic();worker=subprocess.Popen([sys.executable,'run_worker.py','--root',str(server.root),'--drain','--tick-seconds','0'],cwd=ROOT,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
  try:
   while worker.poll() is None:
    progress=[info(jid) for _,_,jid in jobs];print('annual progress',[(p['status'],p['progress']['success'],p['progress']['committed_days']) for p in progress],flush=True);time.sleep(3)
   assert worker.returncode==0
   for label,eid,jid in jobs:
    actual=info(jid);assert actual['status']=='completed',actual['error'];lookup={(r['rep'],r['case_name']):r for r in old.runs(eid)}
    for r in actual['runs']:
     equal=r['summary']==lookup[(r['rep'],r['case_name'])]['summary'];assert equal
     comparisons.append(dict(experiment=label,rep=r['rep'],case=r['case_name'],equal=equal,profit=r['summary']['profit'],cash=r['summary']['cash'],events=r['summary']['events']))
    (folder/('v7_'+label+'_results.zip')).write_bytes(reader.call('GET','/jobs/'+jid+'/download',binary=True))
   elapsed=time.monotonic()-begin;checks.append(dict(flow='single annual + three cases x 10',result='PASS',runs=len(comparisons),elapsed=elapsed))
  finally:
   if worker.poll() is None:worker.kill();worker.wait()
  # Keep only credential-free job/annual files as an actual runnable result sample.
  from abc_furniture.jobs import JobStore
  store=JobStore(server.root/'jobs');dest=ROOT/'job_examples'
  import shutil
  if dest.exists():shutil.rmtree(dest)
  shutil.copytree(store.root,dest,ignore=shutil.ignore_patterns('worker_exclusive.sqlite3','*.sqlite3-journal'))
 (folder/'v7_annual_comparison.csv').write_bytes(csv_bytes(comparisons));result=dict(result='PASS',actual_http=True,separate_worker=True,checks=checks,total_elapsed=time.monotonic()-started)
 (folder/'v7_http_jobs.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(result,ensure_ascii=False))
 return 0
if __name__=='__main__':sys.exit(main())
