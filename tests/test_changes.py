"""Independent change/cancel oracles. Existing 85 tests are untouched."""
import copy,json,sqlite3,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from abc_furniture.change_service import ChangeStore
from abc_furniture.change_domain import business_hash,ChangeEngine
from abc_furniture.accounting import BusinessError,balances
from abc_furniture.live_simulation import event
ROOT=Path(__file__).resolve().parents[1]

def fixture():return json.loads((ROOT/'data/change_scenario.json').read_text(encoding='utf-8'))

class ChangeTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.s=ChangeStore(self.temp.name);self.sc=fixture();self.rid=self.s.create(self.sc,'2027-01-18')
 def db(self,rid=None):
  d=self.s._load(self.s.database(rid or self.rid));self.addCleanup(d.close);return d
 def request(self,action='change',p=None,order='R1'):
  return self.s.request(self.rid,order,action,p if p is not None else {'quantities':{'R1/10':6}},'학습 검증','sales')
 def prepared(self,action='change',p=None,order='R1'):
  q=self.request(action,p,order);self.s.transition(self.rid,q,'submit','sales');self.s.analyze(self.rid,q);return q
 def approve(self,q):self.s.transition(self.rid,q,'approve','manager')
 def test_request_analysis_reject_withdraw_do_not_change_business(self):
  before=business_hash(self.db());q=self.prepared();self.assertEqual(before,business_hash(self.db()))
  self.s.transition(self.rid,q,'reject','manager','납기 협의 미완료');self.assertEqual(before,business_hash(self.db()))
  q=self.request();self.s.transition(self.rid,q,'withdraw','sales','정정');self.assertEqual(before,business_hash(self.db()))
 def test_independent_increase_schedule_material_and_other_order(self):
  q=self.prepared();r=self.s.view(self.rid)['requests'][0];a=json.loads(r['analysis'])
  self.assertEqual([('R1','2027-01-25'),('R2','2027-01-26')],[(o['order'],o['planned']) for o in a['before']['orders']])
  self.assertEqual([('R1','2027-01-27'),('R2','2027-01-25')],[(o['order'],o['planned']) for o in a['after']['orders']])
  self.assertEqual(120000,a['proposed_purchase_after']);self.assertEqual(0,a['proposed_purchase_before'])
  self.approve(q);self.s.advance(self.rid,'2027-01-19');v=self.s.view(self.rid);self.assertEqual('applied',v['requests'][0]['status'])
  self.assertEqual(480000,sum(r['qty']*r['price'] for r in self.db().execute('SELECT * FROM po_lines')))
  self.assertEqual(24,self.db().execute("SELECT qty FROM requirements WHERE wo='WO-R1/10' AND item='LG'").fetchone()[0])
  self.assertFalse([j for j in v['journal'] if j['event_id']=='APPLY-'+q])
 def test_independent_decrease_releases_only_excess_and_keeps_confirmed(self):
  original=[tuple(r) for r in self.db().execute('SELECT po,item,qty,price,expected FROM po_lines ORDER BY po,item')]
  q=self.prepared(p={'quantities':{'R1/10':2}});self.approve(q);self.s.advance(self.rid,'2027-01-19');v=self.s.view(self.rid)
  self.assertEqual(original,[tuple(r) for r in self.db().execute('SELECT po,item,qty,price,expected FROM po_lines ORDER BY po,item')])
  surplus=sum(x['unassigned_future']*self.db().execute('SELECT price FROM items WHERE id=?',(x['item'],)).fetchone()[0] for x in v['confirmed'])+sum(x['unreserved_stock']*self.db().execute('SELECT price FROM items WHERE id=?',(x['item'],)).fetchone()[0] for x in v['materials'])
  self.assertEqual(120000,surplus)
  self.assertEqual([2,2],[o['qty'] for o in v['orders']]);self.assertEqual(['2027-01-25']*2,[o['planned'] for o in v['orders']])
  self.s.advance(self.rid,'2027-02-28');self.assertEqual(120000,balances(self.db())['RM'])
 def test_independent_cancel_preserves_originals_and_monthly_finance(self):
  old=self.db().execute("SELECT data FROM documents WHERE id='R1'").fetchone()[0];q=self.prepared('cancel',{});self.approve(q)
  before=[tuple(r) for r in self.db().execute('SELECT * FROM journal')];self.s.advance(self.rid,'2027-01-19');d=self.db()
  self.assertEqual(before,[tuple(r) for r in d.execute('SELECT * FROM journal')][:len(before)]);self.assertEqual(0,d.execute('SELECT COUNT(*) FROM journal WHERE event_id=?',('APPLY-'+q,)).fetchone()[0]);self.assertEqual(old,d.execute("SELECT data FROM documents WHERE id='R1'").fetchone()[0])
  self.assertEqual(0,d.execute("SELECT COUNT(*) FROM allocations WHERE wo='WO-R1/10'").fetchone()[0]);self.assertEqual(0,d.execute("SELECT COUNT(*) FROM queue WHERE source IN ('R1','WO-R1/10') AND status='pending'").fetchone()[0])
  self.assertGreater(d.execute("SELECT COUNT(*) FROM queue WHERE source='WO-R1/10' AND status='superseded'").fetchone()[0],0)
  self.s.advance(self.rid,'2027-02-28');v=self.s.view(self.rid);b=v['finance']['balances']
  self.assertEqual((9910000,240000,0,0,0),(b['CASH'],b['RM'],b['WIP'],b['AR'],b['AP']));self.assertEqual(130000,v['finance']['profit']);self.assertEqual(10730000,v['finance']['assets'])
 def test_due_history_and_original_promised_date(self):
  q=self.prepared(p={'due':'2027-01-27'});self.approve(q);self.s.advance(self.rid,'2027-01-19');o=self.s.view(self.rid)['orders'][0]
  self.assertEqual(('2027-01-25','2027-01-27','2027-01-27'),(o['original_due'],o['due'],o['planned']))
  a=self.s.view(self.rid)['audit'];self.assertEqual(['request','submit','analyze','approve','apply'],[x['action'] for x in a])
 def test_no_approval_blocks_direct_command_and_invalid_transition(self):
  q=self.prepared();db=self.db();before=list(db.iterdump())
  with self.assertRaises(BusinessError):ChangeEngine(db).execute(event('APPLY-'+q,'2027-01-19','apply_change','R1',request=q))
  self.assertEqual(before,list(db.iterdump()))
  for action in ['submit','undefined']:
   with self.assertRaises(BusinessError):self.s.transition(self.rid,q,action,'manager')
 def test_token_idempotency_no_duplicate_revisions_and_events(self):
  args=(self.rid,'R1','change',{'due':'2027-01-27'},'납기','sales','same-request')
  q=self.s.request(*args);revision=self.s.info(self.rid)['revision'];self.assertEqual(q,self.s.request(*args));self.assertEqual(revision,self.s.info(self.rid)['revision'])
  self.s.transition(self.rid,q,'submit','sales',token='s');self.s.analyze(self.rid,q,token='a');self.s.transition(self.rid,q,'approve','manager',token='p')
  rev=self.s.info(self.rid)['revision'];self.s.transition(self.rid,q,'approve','manager',token='p');self.assertEqual(rev,self.s.info(self.rid)['revision'])
  self.s.advance(self.rid,'2027-01-19');before=list(self.db().iterdump());self.s.advance(self.rid,'2027-01-19');self.assertEqual(before,list(self.db().iterdump()))
  db=self.db();self.assertFalse(ChangeEngine(db).execute(event('APPLY-'+q,'2027-01-19','apply_change','R1',request=q,horizon_days=180)))
 def test_stale_analysis_at_approval_and_after_new_order_on_effective_day(self):
  q=self.prepared();self.s.advance(self.rid,'2027-01-20')
  with self.assertRaises(BusinessError):self.approve(q)
  sc=fixture();sc['events'].append(event('NEWS','2027-01-19','order','R3',order='R3',customer='C02',due='2027-02-01',lines=[dict(id='R3/10',product='B',qty=1)]))
  self.rid=self.s.create(sc,'2027-01-18');q=self.prepared();self.approve(q);self.s.advance(self.rid,'2027-01-19');r=self.s.view(self.rid)['requests'][0]
  self.assertEqual('needs_reanalysis',r['status']);self.assertIn('업무 상태 변경',r['error']);self.assertEqual(4,self.s.view(self.rid)['orders'][0]['qty'])
  self.s.analyze(self.rid,q);self.approve(q);self.s.advance(self.rid,'2027-01-20');self.assertEqual('applied',self.s.view(self.rid)['requests'][0]['status'])
 def test_supply_notice_on_effective_day_invalidates_approval(self):
  sc=fixture();sc['events'].append(event('LATE','2027-01-19','delay_supplier','S01',supplier='S01',purchase_date='2027-01-18',expected='2027-01-25'))
  self.rid=self.s.create(sc,'2027-01-18');q=self.prepared();self.approve(q);self.s.advance(self.rid,'2027-01-19');self.assertEqual('needs_reanalysis',self.s.view(self.rid)['requests'][0]['status'])
 def test_conflicting_requests_and_version_conflict(self):
  a=self.request();b=self.request(p={'due':'2027-01-27'});self.s.transition(self.rid,a,'submit','sales')
  with self.assertRaises(BusinessError):self.s.transition(self.rid,b,'submit','sales')
  self.s.analyze(self.rid,a);self.approve(a);self.s.advance(self.rid,'2027-01-19')
  with self.assertRaises(BusinessError):self.s.transition(self.rid,b,'submit','sales')
 def test_started_order_and_one_started_line_blocks_entire_order(self):
  self.s.advance(self.rid,'2027-01-20');before=business_hash(self.db())
  for action,p in [('change',{'quantities':{'R1/10':6}}),('cancel',{})]:
   with self.assertRaisesRegex(BusinessError,'자재 투입/생산 실적'):self.request(action,p)
  self.assertEqual(before,business_hash(self.db()))
  sc=fixture();sc['events'][1]['data']['lines'].append(dict(id='R1/20',product='P',qty=1));r=self.s.create(sc,'2027-01-18');self.s.advance(r,'2027-01-21')
  with self.assertRaises(BusinessError):self.s.request(r,'R1','change',{'quantities':{'R1/20':2}},'둘째행','sales')
 def test_failed_application_rolls_back_all_order_plan_and_workflow_changes(self):
  q=self.prepared();self.approve(q);path=self.s.database(self.rid);old=path.read_bytes();info=self.s.info(self.rid)
  with patch.object(ChangeEngine,'enqueue',side_effect=RuntimeError('injected halfway')):
   with self.assertRaises(RuntimeError):self.s.advance(self.rid,'2027-01-19')
  self.assertEqual(info,self.s.info(self.rid));self.assertEqual(old,self.s.database(self.rid).read_bytes());self.assertEqual('approved',self.s.view(self.rid)['requests'][0]['status'])
  self.s.advance(self.rid,'2027-01-19');self.assertEqual('applied',self.s.view(self.rid)['requests'][0]['status'])
 def test_direct_engine_transaction_rollback_after_partial_mutation(self):
  q=self.prepared();self.approve(q);db=self.db();old=list(db.iterdump())
  with patch.object(ChangeEngine,'enqueue',side_effect=BusinessError('계획 실패')):
   with self.assertRaises(BusinessError):ChangeEngine(db).execute(event('APPLY-'+q,'2027-01-19','apply_change','R1',request=q))
  self.assertEqual(old,list(db.iterdump()))
 def test_restart_pending_approval_and_application(self):
  q=self.prepared();self.s=ChangeStore(self.temp.name);self.approve(q);self.s=ChangeStore(self.temp.name);self.s.advance(self.rid,'2027-01-19');self.assertEqual('applied',self.s.view(self.rid)['requests'][0]['status'])
 def test_asof_uses_prefix_snapshot_no_future_approval_or_actual(self):
  q=self.prepared();self.approve(q);self.s.advance(self.rid,'2027-01-19');self.s.request(self.rid,'R2','cancel',{},'후속 요청','sales')
  old=self.s.view(self.rid,'2027-01-18');self.assertEqual(4,old['orders'][0]['qty']);self.assertEqual('approved',old['requests'][0]['status']);self.assertEqual(1,len(old['requests']));self.assertFalse([x for x in old['audit'] if x['action']=='apply'])
  self.assertFalse([e for e in old['events'] if e['id']=='APPLY-'+q])
  with self.assertRaises(BusinessError):self.s.view(self.rid,'2027-01-20')
 def test_received_stock_kept_after_cancel_and_reassigned_to_new_order(self):
  sc=fixture()
  # First known receipt Jan20, original due Feb2 so none starts before receipt.
  for e in sc['events'][1:]:e['data']['due']='2027-02-02'
  sc['events'].append(event('NEW','2027-01-22','order','R3',order='R3',customer='C02',due='2027-02-03',lines=[dict(id='R3/10',product='B',qty=2)]))
  self.rid=self.s.create(sc,'2027-01-20');before=balances(self.db());q=self.prepared('cancel',{});self.approve(q);self.s.advance(self.rid,'2027-01-21');after=balances(self.db());self.assertEqual(before,after)
  self.s.advance(self.rid,'2027-01-22');d=self.db();self.assertEqual(360000,d.execute('SELECT SUM(qty*price) FROM po_lines').fetchone()[0]);self.assertEqual(0,d.execute("SELECT COUNT(*) FROM allocations WHERE wo='WO-R1/10'").fetchone()[0]);self.assertEqual(8,d.execute("SELECT qty FROM allocations WHERE wo='WO-R3/10' AND item='LG'").fetchone()[0])
 def test_reject_invalid_patch_self_approval_closed_and_past_due(self):
  for p in [{'quantities':{'R1/10':0}},{'quantities':{'R1/10':1.5}},{'product':'P'},{'quantities':{'UNKNOWN':1}}]:
   with self.assertRaises(BusinessError):self.request(p=p)
  q=self.prepared()
  with self.assertRaises(BusinessError):self.s.transition(self.rid,q,'approve','sales')
  q2=self.request(p={'due':'2027-01-18'});self.s.transition(self.rid,q,'withdraw','sales','차량');self.s.transition(self.rid,q2,'submit','sales')
  with self.assertRaises(BusinessError):self.s.analyze(self.rid,q2)
  d=self.db()
  with d:d.execute("INSERT INTO periods VALUES('2027-01','OPEN-MULTI')")
  with self.assertRaisesRegex(BusinessError,'마감기간'):ChangeEngine(d).execute(event('closed','2027-01-19','apply_change','R1',request=q))
 def test_cli_export_and_service_identical(self):
  # CLI and screen use this exact service; saved view JSON is an independent round-trip.
  result=subprocess.check_output([sys.executable,'run_changes.py','view','--root',self.temp.name,'--id',self.rid],cwd=ROOT,text=True)
  self.assertEqual(self.s.view(self.rid),json.loads(result));folder=self.s.export(self.rid);self.assertEqual(self.s.view(self.rid),json.loads((folder/'change_state.json').read_text(encoding='utf-8')));self.assertEqual(b'\xef\xbb\xbf',(folder/'change_audit.csv').read_bytes()[:3])
 def test_fork_isolation_and_immutable_scenario(self):
  old=self.s.database(self.rid).read_bytes();s=copy.deepcopy(self.sc);r=self.s.fork(s,self.s.database(self.rid));q=self.s.request(r,'R1','cancel',{},'복사본','sales');self.s.transition(r,q,'submit','sales');self.s.analyze(r,q);self.s.transition(r,q,'approve','manager');self.s.advance(r,'2027-01-19')
  self.assertEqual(old,self.s.database(self.rid).read_bytes());self.assertEqual(self.sc,self.s.scenario(r))
 def test_successful_apply_alone_leaves_actual_inventory_and_journal_intact(self):
  for action,p in [('change',{'quantities':{'R1/10':2}}),('cancel',{})]:
   self.rid=self.s.create(fixture(),'2027-01-18');q=self.prepared(action,p);self.approve(q);d=self.db()
   before={t:[tuple(r) for r in d.execute('SELECT * FROM '+t)] for t in ('journal','movements','po_lines','operations','costs','completions','periods')}
   ChangeEngine(d).execute(event('APPLY-'+q,'2027-01-19','apply_change','R1',request=q,horizon_days=180))
   self.assertEqual(before,{t:[tuple(r) for r in d.execute('SELECT * FROM '+t)] for t in before})
 def test_increase_complete_independent_costs_financials(self):
  q=self.prepared();self.approve(q);self.s.advance(self.rid,'2027-02-28');v=self.s.view(self.rid);b=v['finance']['balances']
  self.assertEqual((1200000,640000,550000,10570000),( -b['SALES'],b['COGS'],v['finance']['profit'],b['CASH']))
  costs={r['wo']:r['amount'] for r in self.db().execute('SELECT wo,SUM(amount) amount FROM costs GROUP BY wo')};self.assertEqual({'WO-R1/10':480000,'WO-R2/10':160000},costs)
 def test_concurrent_submit_keeps_one_active_request(self):
  from concurrent.futures import ThreadPoolExecutor
  a=self.request();b=self.request(p={'due':'2027-01-27'})
  def submit(q):
   try:self.s.transition(self.rid,q,'submit','sales');return 'ok'
   except BusinessError:return 'conflict'
  with ThreadPoolExecutor(max_workers=2) as pool:result=list(pool.map(submit,[a,b]))
  self.assertEqual(['conflict','ok'],sorted(result));self.assertEqual(1,sum(r['status']=='submitted' for r in self.s.view(self.rid)['requests']))
 def test_historical_plan_report_keeps_version_promised_due(self):
  import csv
  q=self.prepared(p={'due':'2027-01-27'});self.approve(q);self.s.advance(self.rid,'2027-01-19');folder=self.s.export(self.rid)
  data=list(csv.DictReader((folder/'order_plan_history.csv').open(encoding='utf-8-sig')))
  original=next(r for r in data if r['버전']=='1' and r['수주']=='R1');latest=[r for r in data if r['수주']=='R1'][-1]
  self.assertEqual('2027-01-25',original['약속납기']);self.assertEqual('2027-01-27',latest['약속납기'])
 def test_fork_rejects_partial_failed_attempt_database(self):
  # A failed candidate may contain committed early events after the prior complete day.
  # Import must not label those future facts as an earlier completed clock.
  db=self.db();ChangeEngine(db).execute(event('PARTIAL','2027-01-19','expense','TEMP',amount=1000))
  path=Path(self.temp.name)/'partial.sqlite3';dest=sqlite3.connect(path);db.backup(dest);dest.close()
  count=len(self.s.list())
  with self.assertRaisesRegex(BusinessError,'임시/실패 DB'):self.s.fork(self.sc,path)
  self.assertEqual(count,len(self.s.list()))
