import copy,io,json,secrets,sqlite3,subprocess,sys,tempfile,time,unittest,uuid,zipfile
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from abc_furniture.api_app import create_app
from abc_furniture.jobs import JobStore,Worker
from abc_furniture.api_security import ApiFault
from abc_furniture.db import connect
from abc_furniture.annual_model import scenario
from abc_furniture.live_simulation import run_live
from abc_furniture.experiment import summarize,statistics_report
ROOT=Path(__file__).resolve().parents[1]
class PowerLoss(BaseException):pass
class JobTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name);self.app=create_app(self.root);self.store=self.app.state.jobs;self.client=TestClient(self.app);self.addCleanup(self.client.close);self.passwords={};self.headers={}
  for user,roles in [('op',['operator']),('second',['operator']),('viewer',['viewer']),('sales',['sales']),('planner',['planner']),('approver',['approver'])]:
   p=secrets.token_urlsafe(24);self.passwords[user]=p;self.app.state.auth.create_user(user,p,roles);r=self.client.post('/auth/login',json=dict(username=user,password=p));self.headers[user]={'Authorization':'Bearer '+r.json()['access_token']}
  self.config=json.loads((ROOT/'data/annual_config.json').read_text(encoding='utf-8'));self.config.update(replications=1,end='2027-02-02')
 def request(self,path,body,user='op',key=None):return self.client.post(path,json=body,headers=dict(self.headers[user],**{'Idempotency-Key':key or uuid.uuid4().hex}))
 def create(self,kind='single',config=None):
  r=self.request('/jobs',dict(kind=kind,config=config or self.config));self.assertEqual(202,r.status_code,r.text);return r.json()['job_id']
 def control(self,jid,op,user='op',key=None,revision=None):return self.request('/jobs/'+jid+'/'+op,dict(expected_revision=self.store.row(jid)['revision'] if revision is None else revision),user,key)
 def drain(self):
  with Worker(self.store) as w:
   while w.step():pass
 def test_register_waits_without_worker_and_input_immutable(self):
  j=self.create();self.assertEqual('queued',JobStore(self.store.root).row(j)['status']);self.assertEqual([],self.store.info(j)['runs']);self.assertFalse(self.store.row(j)['experiment']);self.assertEqual(0,self.store.info(j)['progress']['committed_days'])
  value=self.store.row(j);self.assertEqual(64,len(value['input_hash']));self.assertEqual('7.0.0',value['input']['engine_version'])
 def test_roles_authentication_actor_spoof_and_other_operator_policy(self):
  self.assertEqual(401,self.client.get('/jobs').status_code);j=self.create()
  for user in ('viewer','sales','planner','approver'):
   self.assertEqual(200,self.client.get('/jobs/'+j,headers=self.headers[user]).status_code)
   self.assertEqual(403,self.request('/jobs',dict(kind='single',config=self.config),user).status_code)
   for cmd in ('pause','resume','cancel'):self.assertEqual(403,self.control(j,cmd,user).status_code)
  self.assertEqual(200,self.control(j,'pause','second').status_code)
  r=self.request('/jobs',dict(kind='single',config=self.config,actor='op'));self.assertEqual(422,r.status_code)
 def test_creation_retry_conflict_and_control_cas(self):
  body=dict(kind='single',config=self.config);a=self.request('/jobs',body,key='same');b=self.request('/jobs',body,key='same');self.assertEqual(a.json()['job_id'],b.json()['job_id']);self.assertTrue(b.json()['replayed'])
  body['config']=dict(self.config,master_seed=2);self.assertEqual(409,self.request('/jobs',body,key='same').status_code);j=a.json()['job_id'];r=self.control(j,'pause',key='pause',revision=0);self.assertEqual(200,r.status_code);self.assertTrue(self.control(j,'pause',key='pause',revision=0).json()['replayed']);self.assertEqual(409,self.control(j,'resume',revision=0).status_code)
 def test_pause_resume_matches_direct_and_month_balance(self):
  j=self.create()
  with Worker(self.store) as w:
   for _ in range(8):w.step()
   self.control(j,'pause');w.step();self.assertEqual('paused',self.store.row(j)['status']);prior=self.store.info(j)['progress']['committed_days'];self.assertFalse(w.step());self.assertEqual(prior,self.store.info(j)['progress']['committed_days']);self.control(j,'resume')
   while w.step():pass
  run=self.store.info(j)['runs'][0];db=connect(':memory:');s=scenario(self.config,0);run_live(db,s);self.assertEqual(summarize(db,s),run['summary']);db.close();self.assertTrue(all(x['balanced'] for x in run['summary']['monthly']))
 def test_death_after_business_commit_before_job_update_recovers(self):
  j=self.create()
  with Worker(self.store) as w:
   with patch.object(w,'fault',side_effect=lambda p:(_ for _ in ()).throw(PowerLoss()) if p=='after_business_commit' else None):
    with self.assertRaises(PowerLoss):w.step()
  self.assertEqual(1,self.store.info(j)['progress']['committed_days']);self.drain();run=self.store.info(j)['runs'][0];db=connect(':memory:');s=scenario(self.config,0);run_live(db,s);self.assertEqual(summarize(db,s),run['summary']);db.close();self.assertEqual(2,self.store.row(j)['attempt'])
 def test_death_before_pointer_commit_discards_unpublished_day(self):
  j=self.create()
  with Worker(self.store) as w:
   with patch.object(w,'fault',side_effect=lambda p:(_ for _ in ()).throw(PowerLoss()) if p=='before_business_commit' else None):
    with self.assertRaises(PowerLoss):w.step()
  self.assertEqual(0,self.store.info(j)['progress']['committed_days']);self.drain();self.assertEqual('completed',self.store.row(j)['status'])
 def test_initialize_crash_token_does_not_duplicate_experiment(self):
  j=self.create()
  with Worker(self.store) as w:
   with patch.object(w,'fault',side_effect=lambda p:(_ for _ in ()).throw(PowerLoss()) if p=='after_initialize' else None):
    with self.assertRaises(PowerLoss):w.step()
  self.assertIsNone(self.store.row(j)['experiment']);self.drain();self.assertEqual(1,len(self.store.annual.list()))
 def test_exclusive_worker_not_stolen_with_stale_heartbeat(self):
  j=self.create()
  with Worker(self.store) as w:
   w.step()
   with self.store.db() as db:db.execute('UPDATE jobs SET heartbeat=0');db.commit()
   with self.assertRaises((RuntimeError,sqlite3.OperationalError)):
    with Worker(self.store):pass
   self.assertEqual('running',self.store.row(j)['status'])
 def test_actual_worker_process_kill_and_recovery(self):
  j=self.create();cmd=[sys.executable,'run_worker.py','--root',str(self.root),'--tick-seconds','.05'];p=subprocess.Popen(cmd,cwd=ROOT,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
  try:
   end=time.monotonic()+15
   while self.store.info(j)['progress']['committed_days']<2:
    if time.monotonic()>end:raise AssertionError('worker did not advance')
    time.sleep(.03)
   p.kill();p.wait(timeout=5)
  finally:
   if p.poll() is None:p.kill();p.wait()
  before=self.store.info(j)['progress']['committed_days'];self.drain();self.assertGreaterEqual(before,2);self.assertEqual('completed',self.store.row(j)['status'])
 def test_cancel_preserves_completed_runs_and_ledger(self):
  c=dict(self.config,end='2027-01-02',replications=2);j=self.create('comparison',c)
  with Worker(self.store) as w:
   for _ in range(3):w.step()
   info=self.store.info(j);eid=info['experiment'];files={r['id']:self.store.annual.database(r['id']).read_bytes() for r in info['runs']};self.control(j,'cancel');w.step();self.assertEqual('cancelled',self.store.row(j)['status']);self.assertFalse(w.step())
  for rid,data in files.items():self.assertEqual(data,self.store.annual.database(rid).read_bytes())
  result=self.store.result(j);self.assertEqual(1,result['counts']['success']);self.assertEqual(1,result['counts']['cancelled']);self.assertEqual(4,result['counts']['unexecuted']);self.assertTrue(result['provisional']);self.assertEqual(409,self.control(j,'resume').status_code)
 def test_completed_not_repeated_after_restart(self):
  j=self.create(config=dict(self.config,end='2027-01-02'));self.drain();run=self.store.info(j)['runs'][0];data=self.store.annual.database(run['id']).read_bytes();self.drain();self.assertEqual(data,self.store.annual.database(run['id']).read_bytes());self.assertEqual(1,self.store.row(j)['attempt'])
 def test_logout_and_api_restart_do_not_cancel_jobs(self):
  j=self.create(config=dict(self.config,end='2027-01-02'));self.client.post('/auth/logout',headers=self.headers['op']);self.assertEqual(401,self.control(j,'pause').status_code);other=create_app(self.root);self.assertEqual('queued',other.state.jobs.row(j)['status']);self.drain();self.assertEqual('completed',self.store.row(j)['status'])
 def test_invalid_config_does_not_create_job(self):
  for c in [dict(self.config,end='bad'),dict(self.config,replications=0),dict(self.config,extra='forbidden'),dict(self.config,quantity={'values':[0],'weights':[1]})]:self.assertEqual(422,self.request('/jobs',dict(kind='single',config=c)).status_code)
  self.assertEqual([],self.store.list())
 def test_report_async_no_engine_reexecution_and_secret_free_exports(self):
  j=self.create(config=dict(self.config,end='2027-01-03'));self.drain();r=self.store.info(j)['runs'][0];data=self.store.annual.database(r['id']).read_bytes();response=self.request('/jobs/'+j+'/reports',dict(run_id=r['id']));self.assertEqual(202,response.status_code);report=response.json()['job_id'];self.assertEqual(409,self.client.get('/jobs/'+report+'/download',headers=self.headers['viewer']).status_code)
  with patch('abc_furniture.jobs.run_live',side_effect=AssertionError('report must not simulate')):self.drain()
  self.assertEqual('completed',self.store.row(report)['status']);self.assertEqual(data,self.store.annual.database(r['id']).read_bytes())
  for jid in (j,report):
   b=self.client.get('/jobs/'+jid+'/download',headers=self.headers['viewer']).content
   with zipfile.ZipFile(io.BytesIO(b)) as z:
    self.assertIsNone(z.testzip());content=b''.join(z.read(n) for n in z.namelist());csvs=[z.read(n) for n in z.namelist() if n.endswith('.csv')];self.assertTrue(all(x.startswith(b'\xef\xbb\xbf') for x in csvs))
   for secret in list(self.passwords.values())+[h['Authorization'].split()[1] for h in self.headers.values()]:self.assertNotIn(secret.encode(),content)
 def test_business_outcomes_separate_from_technical_errors(self):
  c=dict(self.config,initial_cash=0,end='2027-01-31',weekly_count={'values':[1],'weights':[1]});j=self.create(config=c);self.drain();v=self.store.info(j);self.assertEqual('completed',v['status']);self.assertEqual('cash_shortfall',v['runs'][0]['status']);self.assertEqual(0,v['progress']['success']);self.assertEqual(1,v['progress']['failed']);self.assertEqual(1,self.store.result(j)['frequencies'][0]['outcome_sample'])
 def test_engine_exception_keeps_last_day_and_failed_job(self):
  j=self.create()
  with Worker(self.store) as w:
   w.step();r=self.store.info(j)['runs'][0];old=self.store.annual.database(r['id']).read_bytes()
   with patch('abc_furniture.jobs.run_live',side_effect=RuntimeError('private detail')):w.step()
  v=self.store.info(j);self.assertEqual('failed',v['status']);self.assertEqual('error',v['runs'][0]['status']);self.assertEqual(old,self.store.annual.database(r['id']).read_bytes());self.assertNotIn('private detail',str(v))

 def test_partial_statistics_paired_sample_and_count_partition(self):
  c=dict(self.config,end='2027-01-02',replications=2);j=self.create('comparison',c)
  with Worker(self.store) as w:
   for _ in range(5):w.step()
   self.control(j,'cancel');w.step()
  result=self.store.result(j);counts=result['counts'];self.assertEqual(6,sum(counts[x] for x in ('success','failed','cancelled','unexecuted','in_progress')))
  self.assertEqual(2,counts['success']);pairs=[r for r in result['differences'] if r['case']=='capacity' and r['metric']=='profit'];self.assertEqual(1,pairs[0]['n']);self.assertEqual(0,pairs[0]['mean']);self.assertEqual(0,next(r['n'] for r in result['differences'] if r['case']=='supply' and r['metric']=='profit'))
  self.assertEqual(2,len([r for r in result['statistics'] if r['metric']=='profit' and r['n']==1]));self.assertTrue(result['provisional'])
 def test_planning_impossible_is_business_outcome_and_pair_not_zero(self):
  from abc_furniture.accounting import BusinessError
  j=self.create()
  with Worker(self.store) as w:
   with patch('abc_furniture.jobs.run_live',side_effect=BusinessError('계획 불가능')):w.step()
  value=self.store.result(j);self.assertEqual('completed',value['job']['status']);self.assertEqual('planning_impossible',value['job']['runs'][0]['status']);self.assertEqual(0,value['statistics'][0]['n'])

 def test_immutable_input_tamper_and_engine_version_block(self):
  j=self.create()
  with self.store.db() as db:
   value=self.store.row(j)['input'];value['config']['master_seed']=2;db.execute('UPDATE jobs SET input=? WHERE id=?',(json.dumps(value),j));db.commit()
  self.drain();self.assertEqual('failed',self.store.row(j)['status']);self.assertIsNone(self.store.row(j)['experiment'])

 def test_partial_snapshot_trace_prefix_and_readonly(self):
  c=dict(self.config,weekly_count={'values':[1],'weights':[1]});j=self.create(config=c)
  with Worker(self.store) as w:w.step()
  r=self.store.info(j)['runs'][0];old=self.store.annual.database(r['id']).read_bytes();response=self.client.get('/jobs/'+j+'/runs/'+r['id'],headers=self.headers['viewer']);self.assertEqual(200,response.status_code);data=response.json()['data'];self.assertEqual('2027-01-01',data['through']);self.assertEqual(1,len(data['orders']))
  order=data['orders'][0]['order'];trace=self.client.get('/jobs/'+j+'/runs/'+r['id']+'/trace',params={'order':order},headers=self.headers['viewer']);self.assertEqual(200,trace.status_code);self.assertTrue(all(x['date']<='2027-01-01' for x in trace.json()['data']['events']));self.assertEqual(old,self.store.annual.database(r['id']).read_bytes())
