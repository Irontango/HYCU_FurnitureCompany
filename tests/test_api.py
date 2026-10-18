"""Role, ownership, session, receipt/retry and atomicity tests against the HTTP contract."""
import io,json,secrets,sqlite3,tempfile,unittest,uuid,zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from abc_furniture.api_app import create_app
from abc_furniture.api_security import AuthStore,ApiFault,password_hash,ITERATIONS
from abc_furniture.change_service import ChangeStore
from abc_furniture.change_domain import ChangeEngine,business_hash
ROOT=Path(__file__).resolve().parents[1]

class ApiTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  # Generate salts/hashes once; every test gets isolated copies without shipping credentials.
  cls.template=tempfile.TemporaryDirectory();cls.passwords={};a=AuthStore(Path(cls.template.name)/'auth.sqlite3')
  for name,roles in [('viewer',['viewer']),('sales',['sales']),('other',['sales']),('planner',['planner']),('manager',['approver']),('operator',['operator']),('dual',['sales','approver'])]:
   pwd=secrets.token_urlsafe(24);cls.passwords[name]=pwd;a.create_user(name,pwd,roles)
 @classmethod
 def tearDownClass(cls):cls.template.cleanup()
 def setUp(self):
  import shutil
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);shutil.copyfile(Path(self.template.name)/'auth.sqlite3',self.root/'auth.sqlite3')
  self.store=ChangeStore(self.root/'business');self.rid=self.store.create(json.loads((ROOT/'data/change_scenario.json').read_text(encoding='utf-8')),'2027-01-18')
  self.now=[1000.0];self.app=create_app(self.root,session_ttl=30,clock=lambda:self.now[0]);self.client=TestClient(self.app);self.addCleanup(self.client.close);self.tokens={}
 def token(self,user):
  if user not in self.tokens:
   r=self.client.post('/auth/login',json=dict(username=user,password=self.passwords[user]));self.assertEqual(200,r.status_code,r.text);self.tokens[user]=r.json()['access_token']
  return self.tokens[user]
 def headers(self,user,key=None):
  h={'Authorization':'Bearer '+self.token(user)}
  if key is not None:h['Idempotency-Key']=key
  return h
 def rev(self):return self.store.info(self.rid)['revision']
 def post(self,user,path,body=None,key=None,revision=None):
  if body is None:body={}
  body=dict(body,expected_revision=self.rev() if revision is None else revision)
  return self.client.post('/runs/'+self.rid+path,json=body,headers=self.headers(user,key or uuid.uuid4().hex))
 def request(self,user='sales'):
  r=self.post(user,'/requests',dict(order='R1',action='change',patch={'quantities':{'R1/10':6}},reason='추가 수량'));self.assertEqual(200,r.status_code,r.text);return r.json()['data']
 def prepared(self,user='sales'):
  q=self.request(user);self.assertEqual(200,self.post(user,'/requests/'+q+'/submit').status_code);self.assertEqual(200,self.post('planner','/requests/'+q+'/analyze').status_code);return q
 def test_missing_auth_and_openapi_contract(self):
  for path in ['/runs','/auth/me','/runs/'+self.rid+'/view','/runs/'+self.rid+'/audit','/runs/'+self.rid+'/export']:
   r=self.client.get(path);self.assertEqual(401,r.status_code);self.assertIn('request_id',r.json())
  schema=self.client.get('/openapi.json').json();self.assertIn('HTTPBearer',schema['components']['securitySchemes']);self.assertIn('/runs/{rid}/requests/{cid}/approve',schema['paths'])
 def test_role_matrix_every_mutation_and_read(self):
  q=self.prepared()
  operations=[('/requests',dict(order='R2',action='cancel',patch={},reason='취소'),'sales'),('/requests/'+q+'/submit',{},'sales'),('/requests/'+q+'/withdraw',dict(reason='철회'),'sales'),('/requests/'+q+'/analyze',{},'planner'),('/requests/'+q+'/approve',{},'approver'),('/requests/'+q+'/reject',dict(reason='반려'),'approver'),('/advance',dict(until='2027-01-19'),'operator')]
  roles={'viewer':'viewer','sales':'sales','planner':'planner','manager':'approver','operator':'operator'}
  for user,role in roles.items():
   self.assertEqual(200,self.client.get('/runs/'+self.rid+'/view',headers=self.headers(user)).status_code)
   for path,body,needed in operations:
    if role!=needed:
     r=self.post(user,path,body);self.assertEqual(403,r.status_code,(user,path,r.text));self.assertEqual('FORBIDDEN',r.json()['error']['code'])
 def test_owned_submit_withdraw_and_no_actor_spoof(self):
  q=self.request()
  for cmd in ('submit','withdraw'):
   r=self.post('other','/requests/'+q+'/'+cmd,{'reason':'도용'});self.assertEqual((403,'NOT_OWNER'),(r.status_code,r.json()['error']['code']))
  for field in ('actor','requester','approver'):
   r=self.post('sales','/requests',dict(order='R2',action='cancel',patch={},reason='취소',**{field:'manager'}));self.assertEqual(422,r.status_code);self.assertNotIn('manager',r.text)
  self.assertEqual('api:sales',self.store.view(self.rid)['requests'][0]['requester'])
 def test_self_approval_with_multiple_roles(self):
  q=self.prepared('dual');r=self.post('dual','/requests/'+q+'/approve');self.assertEqual((403,'SELF_APPROVAL'),(r.status_code,r.json()['error']['code']))
  self.assertEqual('submitted',self.store.view(self.rid)['requests'][0]['status'])
 def test_password_hash_salts_and_no_plaintext(self):
  with self.app.state.auth.db() as db:
   r=db.execute("SELECT * FROM users WHERE username='sales'").fetchone();self.assertEqual(64,len(r['password_hash']));self.assertEqual(32,len(r['salt']));self.assertEqual(r['password_hash'],password_hash(self.passwords['sales'],r['salt']))
  self.assertEqual(600000,ITERATIONS)
  b=(self.root/'auth.sqlite3').read_bytes();self.assertNotIn(self.passwords['sales'].encode(),b)
 def test_login_generic_errors_and_rate_boundaries(self):
  for name in ('sales','unknown'):
   r=self.client.post('/auth/login',json=dict(username=name,password=secrets.token_urlsafe(16)));self.assertEqual(401,r.status_code)
   self.assertEqual('INVALID_CREDENTIALS',r.json()['error']['code'])
  for _ in range(4):self.client.post('/auth/login',json=dict(username='sales',password=secrets.token_urlsafe(16)))
  self.assertEqual(429,self.client.post('/auth/login',json=dict(username='sales',password=self.passwords['sales'])).status_code)
  self.now[0]+=61;self.assertEqual(200,self.client.post('/auth/login',json=dict(username='sales',password=self.passwords['sales'])).status_code)
 def test_peer_rate_limit_independent_of_username(self):
  for i in range(20):self.assertEqual(401,self.client.post('/auth/login',json=dict(username='unknown'+str(i),password=secrets.token_urlsafe(16))).status_code)
  self.assertEqual(429,self.client.post('/auth/login',json=dict(username='viewer',password=self.passwords['viewer'])).status_code)
 def test_session_expiry_logout_restart_and_hashed_tokens(self):
  token=self.token('viewer');self.assertNotIn(token.encode(),(self.root/'auth.sqlite3').read_bytes());self.now[0]+=31
  self.assertEqual(401,self.client.get('/auth/me',headers={'Authorization':'Bearer '+token}).status_code)
  self.tokens.clear();token=self.token('viewer');self.assertEqual(200,self.client.post('/auth/logout',headers=self.headers('viewer')).status_code);self.assertEqual(401,self.client.get('/auth/me',headers=self.headers('viewer')).status_code)
  self.tokens.clear();token=self.token('viewer');other=TestClient(create_app(self.root,clock=lambda:self.now[0]));self.addCleanup(other.close);self.assertEqual(401,other.get('/auth/me',headers=self.headers('viewer')).status_code)
 def test_duplicate_creation_after_lost_response(self):
  body=dict(order='R1',action='change',patch={'due':'2027-01-27'},reason='납기');r=self.post('sales','/requests',body,key='network-retry',revision=0);first=r.json();rev=self.rev()
  # Deliberately discard the successful response; retry the original body/key/revision.
  r=self.post('sales','/requests',body,key='network-retry',revision=0);self.assertEqual(first['data'],r.json()['data']);self.assertTrue(r.json()['replayed']);self.assertEqual(rev,self.rev());self.assertEqual(1,len(self.store.view(self.rid)['requests']))
  body['reason']='다른 입력';r=self.post('sales','/requests',body,key='network-retry',revision=0);self.assertEqual((409,'IDEMPOTENCY_CONFLICT'),(r.status_code,r.json()['error']['code']))
 def test_idempotency_scope_user_operation_and_run(self):
  a=self.post('sales','/requests',dict(order='R1',action='cancel',patch={},reason='a'),key='shared');b=self.post('other','/requests',dict(order='R2',action='cancel',patch={},reason='b'),key='shared');self.assertEqual(200,b.status_code);self.assertNotEqual(a.json()['data'],b.json()['data'])
  q=a.json()['data'];self.assertEqual(200,self.post('sales','/requests/'+q+'/submit',key='shared').status_code)
  second=self.store.create(json.loads((ROOT/'data/change_scenario.json').read_text(encoding='utf-8')),'2027-01-18');r=self.client.post('/runs/'+second+'/requests',json=dict(expected_revision=0,order='R1',action='cancel',patch={},reason='a'),headers=self.headers('sales','shared'));self.assertEqual(200,r.status_code);self.assertNotEqual(q,r.json()['data'])
 def test_missing_key_invalid_dates_quantities_and_extra_fields(self):
  body=dict(expected_revision=0,order='R1',action='cancel',patch={},reason='취소');r=self.client.post('/runs/'+self.rid+'/requests',headers=self.headers('sales'),json=body);self.assertEqual(422,r.status_code)
  for patch in [{'quantities':{'R1/10':0}},{'quantities':{'R1/10':2.5}},{'due':'bad'}]:
   self.assertEqual(422,self.post('sales','/requests',dict(order='R1',action='change',patch=patch,reason='bad')).status_code)
 def test_stale_expected_revision_and_read_consistency(self):
  q=self.request();r=self.post('sales','/requests/'+q+'/submit',revision=0);self.assertEqual((409,'STATE_CONFLICT'),(r.status_code,r.json()['error']['code']))
  v=self.client.get('/runs/'+self.rid+'/view',headers=self.headers('viewer')).json();self.assertEqual(self.rev(),v['revision']);self.assertEqual(1,len(v['data']['requests']))
 def test_simultaneous_approvals_same_key(self):
  q=self.prepared();rev=self.rev();headers=self.headers('manager','same-approval');url='/runs/'+self.rid+'/requests/'+q+'/approve';body={'expected_revision':rev,'reason':''}
  with ThreadPoolExecutor(2) as pool:rs=list(pool.map(lambda _:self.client.post(url,headers=headers,json=body),range(2)))
  self.assertEqual([200,200],[r.status_code for r in rs]);self.assertEqual([False,True],sorted(r.json()['replayed'] for r in rs));self.assertEqual(rev+1,self.rev())
 def test_simultaneous_progress_distinct_keys_once(self):
  q=self.prepared();self.post('manager','/requests/'+q+'/approve');rev=self.rev();self.token('operator')
  with ThreadPoolExecutor(2) as pool:rs=list(pool.map(lambda i:self.post('operator','/advance',dict(until='2027-01-19'),key='day'+str(i),revision=rev),range(2)))
  self.assertEqual([200,409],sorted(r.status_code for r in rs));v=self.store.view(self.rid);self.assertEqual('applied',v['requests'][0]['status']);self.assertEqual(1,len([e for e in v['events'] if e['kind']=='apply_change']))
 def test_failed_api_application_rolls_back_receipt_domain_and_plan(self):
  q=self.prepared();self.post('manager','/requests/'+q+'/approve');rev=self.rev();old=self.store.database(self.rid).read_bytes()
  with patch.object(ChangeEngine,'enqueue',side_effect=RuntimeError('injected')):
   r=self.post('operator','/advance',dict(until='2027-01-19'),key='retry-day',revision=rev)
  self.assertEqual(500,r.status_code);self.assertNotIn('injected',r.text);self.assertEqual(rev,self.rev());self.assertEqual(old,self.store.database(self.rid).read_bytes())
  self.assertEqual(200,self.post('operator','/advance',dict(until='2027-01-19'),key='retry-day',revision=rev).status_code)
 def test_http_workflow_audit_service_csv_and_historical(self):
  q=self.prepared();self.post('manager','/requests/'+q+'/approve');before=self.rev();self.post('operator','/advance',dict(until='2027-01-19'))
  v=self.client.get('/runs/'+self.rid+'/view',headers=self.headers('viewer')).json()['data'];self.assertEqual(self.store.view(self.rid),v)
  old=self.client.get('/runs/'+self.rid+'/view?asof=2027-01-18',headers=self.headers('viewer')).json()['data'];self.assertEqual(4,old['orders'][0]['qty']);self.assertEqual('approved',old['requests'][0]['status'])
  a=self.client.get('/runs/'+self.rid+'/audit',headers=self.headers('viewer')).json()['data'];self.assertTrue(a['commands']);self.assertTrue(a['access']);self.assertTrue(any(x['action']=='apply' for x in a['domain']))
  csv=self.client.get('/runs/'+self.rid+'/export?format=orders_csv',headers=self.headers('viewer'));self.assertTrue(csv.content.startswith(b'\xef\xbb\xbf'))
 def test_denials_are_audited_and_no_secrets_in_logs_or_export(self):
  token=self.token('sales');self.post('viewer','/advance',dict(until='2027-01-19'));q=self.request();r=self.post('other','/requests/'+q+'/withdraw',dict(reason='거절'));self.assertEqual(403,r.status_code)
  bad=self.client.post('/auth/login',json=dict(username='sales',password=self.passwords['sales'],actor=token));self.assertEqual(422,bad.status_code);self.assertNotIn(token,bad.text)
  audit=self.app.state.auth.audit_rows(self.rid);self.assertTrue(any(r['code']=='FORBIDDEN' for r in audit));self.assertTrue(any(r['code']=='NOT_OWNER' for r in audit))
  data=self.client.get('/runs/'+self.rid+'/export',headers=self.headers('viewer')).content
  with zipfile.ZipFile(io.BytesIO(data)) as z:contents=b''.join(z.read(n) for n in z.namelist())
  contents+=(self.root/'auth.sqlite3').read_bytes()
  for secret in list(self.passwords.values())+list(self.tokens.values()):self.assertNotIn(secret.encode(),contents)
 def test_isolation_and_legacy_identity_not_claimable(self):
  q=self.store.request(self.rid,'R1','cancel',{},'기존 학습 요청','sales');self.store.transition(self.rid,q,'submit','sales')
  r=self.post('sales','/requests/'+q+'/withdraw',dict(reason='내 이름과 같음'));self.assertEqual((409,'LEGACY_REQUEST_READONLY'),(r.status_code,r.json()['error']['code']))
  for forbidden in [ROOT/'change_runtime',ROOT,ROOT/'change_runtime/inside']:
   with self.assertRaises(ValueError):create_app(forbidden)
 def test_authorized_withdraw_reject_and_stale_analysis_code(self):
  q=self.request();self.assertEqual(200,self.post('sales','/requests/'+q+'/withdraw',dict(reason='철회')).status_code)
  q=self.prepared();self.assertEqual(200,self.post('manager','/requests/'+q+'/reject',dict(reason='반려')).status_code)
  q=self.prepared();self.assertEqual(200,self.post('operator','/advance',dict(until='2027-01-19')).status_code)
  r=self.post('manager','/requests/'+q+'/approve');self.assertEqual((409,'STALE_ANALYSIS'),(r.status_code,r.json()['error']['code']))

 def test_simultaneous_approvals_distinct_keys_once(self):
  q=self.prepared();rev=self.rev();self.token('manager')
  with ThreadPoolExecutor(2) as pool:rs=list(pool.map(lambda i:self.post('manager','/requests/'+q+'/approve',key='approval-'+str(i),revision=rev),range(2)))
  self.assertEqual([200,409],sorted(r.status_code for r in rs));self.assertEqual(rev+1,self.rev());self.assertEqual('approved',self.store.view(self.rid)['requests'][0]['status'])
