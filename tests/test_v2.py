"""v2 acceptance: independent hand calculation, isolation and online scheduling."""
import copy
import csv
import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from collections import defaultdict
from abc_furniture.db import connect
from abc_furniture.advanced_db import install
from abc_furniture.advanced import AdvancedEngine
from abc_furniture.planner import build,fit
from abc_furniture.live_simulation import run_live,event
from abc_furniture.simulation import load_scenario
from abc_furniture.accounting import BusinessError,balances,profit,position
from abc_furniture.engine import encode
from abc_furniture.advanced_reports import export_live

ROOT=Path(__file__).resolve().parents[1]

class V2Tests(unittest.TestCase):
    def setUp(self):
        self.db=connect(':memory:');self.addCleanup(lambda:self.db.close())
        install(self.db);self.engine=AdvancedEngine(self.db)
        self.scenario=load_scenario(ROOT/'data/multi_order.json')

    def dump(self):return '\n'.join(self.db.iterdump())

    def news(self,day='2027-01-18'):
        for e in self.scenario['events']:
            if e['date']==day and e['kind']!='delay_supplier':self.engine.execute(copy.deepcopy(e))

    def execute_queue(self,q):
        data=json.loads(q['data']);data['_queue']=q['id']
        return self.engine.execute(event('EXEC-'+q['id'],q['date'],q['kind'],q['source'],**data))

    def reject(self,e,substring=None):
        before=self.dump()
        with self.assertRaises(BusinessError) as exc:self.engine.execute(e)
        if substring:self.assertIn(substring,str(exc.exception))
        self.assertEqual(before,self.dump())

    def test_reference_schedule_and_financials(self):
        self.assertEqual(90,run_live(self.db,self.scenario))
        # Independent earliest/lateness calculation documented in HAND_CALCULATIONS.md.
        expected={
          'O01':('2027-01-20','2027-01-22'),
          'O02':('2027-01-27','2027-02-01'),
          'O03':('2027-01-29','2027-02-03'),
          'O04':('2027-01-25','2027-01-27'),
          'O05':('2027-01-26','2027-02-04'),
          'O06':('2027-02-02','2027-02-05')}
        for r in self.db.execute('SELECT l.order_id,w.* FROM work_orders w JOIN order_lines l ON l.id=w.line_id'):
            self.assertEqual(expected[r['order_id']],(r['start_date'],r['complete_date']))
            self.assertEqual(r['complete_date'],r['shipped_date'])
        january=balances(self.db,'2027-01-31');february=balances(self.db,'2027-02-28')
        for account,answer in {'CASH':9666000,'RM':240000,'WIP':1304000,'FG':0,'AR':900000,'AP':-1280000,'SALES':-900000,'COGS':480000,'ACC_DEP':-10000}.items():self.assertEqual(answer,january[account],account)
        for account,answer in {'CASH':12532000,'RM':0,'WIP':0,'FG':0,'AR':0,'AP':0,'SALES':-4400000,'COGS':2288000,'ACC_DEP':-20000}.items():self.assertEqual(answer,february[account],account)
        self.assertEqual(420000,profit(self.db,'2027-01-01','2027-01-31'))
        self.assertEqual(1692000,profit(self.db,'2027-02-01','2027-02-28'))
        self.assertEqual(13112000,position(self.db,'2027-02-28')['assets'])
        self.assertEqual(1280000,self.db.execute('SELECT SUM(qty*price) FROM po_lines').fetchone()[0])
        self.assertEqual(1520,self.db.execute('SELECT SUM(minutes) FROM operations').fetchone()[0])
        self.assertEqual(860,self.db.execute("SELECT SUM(minutes) FROM operations WHERE date<'2027-02-01'").fetchone()[0])

    def test_preview_and_plan_do_not_post_or_move_inventory(self):
        self.news()
        before=self.dump();proposal=build(self.db,'2027-01-18')
        self.assertEqual(before,self.dump(),'미리보기가 DB를 변경함')
        facts=lambda:(list(map(tuple,self.db.execute('SELECT * FROM movements'))),list(map(tuple,self.db.execute('SELECT * FROM journal'))))
        before_facts=facts()
        self.engine.execute(event('REPLAN','2027-01-18','replan','P'))
        self.assertEqual(before_facts,facts())
        self.assertTrue(proposal['purchases'])
        self.assertEqual(0,self.db.execute('SELECT COUNT(*) FROM po_lines').fetchone()[0])

    def test_deterministic_replan_and_no_duplicate_purchase(self):
        self.news()
        self.assertEqual(build(self.db,'2027-01-18'),build(self.db,'2027-01-18'))
        self.engine.execute(event('P1','2027-01-18','replan','P'))
        before=self.db.execute('SELECT core FROM plan_versions').fetchone()[0]
        self.engine.execute(event('P2','2027-01-18','replan','P'))
        self.assertEqual(1,self.db.execute('SELECT COUNT(*) FROM plan_versions').fetchone()[0])
        self.assertEqual(before,self.db.execute('SELECT core FROM plan_versions').fetchone()[0])
        self.engine.execute(event('RELEASE','2027-01-18','release','P',version=1))
        total=self.db.execute('SELECT SUM(qty*price) FROM po_lines').fetchone()[0]
        self.engine.execute(event('P3','2027-01-18','replan','P'))
        self.engine.execute(event('RELEASE2','2027-01-18','release','P',version=2))
        self.assertEqual(total,self.db.execute('SELECT SUM(qty*price) FROM po_lines').fetchone()[0])
        self.assertEqual(560000,total)

    def test_unreleased_purchase_proposal_can_be_revised_without_duplicate(self):
        self.news()
        self.engine.execute(event('P1','2027-01-18','replan','P',horizon_days=180))
        sources=[r[0] for r in self.db.execute("SELECT id FROM documents WHERE kind='planned_purchase' ORDER BY id")]
        self.engine.execute(event('P2','2027-01-18','replan','P',horizon_days=30))
        self.assertEqual(sources,[r[0] for r in self.db.execute("SELECT id FROM documents WHERE kind='planned_purchase' ORDER BY id")])
        self.assertEqual(0,self.db.execute('SELECT COUNT(*) FROM po_lines').fetchone()[0])
        self.engine.execute(event('RELEASE','2027-01-18','release','P',version=2))
        self.assertEqual(560000,self.db.execute('SELECT SUM(qty*price) FROM po_lines').fetchone()[0])

    def test_supply_shared_without_overallocation_and_initial_mix(self):
        run_live(self.db,self.scenario,'2027-01-18')
        version=self.db.execute('SELECT MAX(id) FROM plan_versions').fetchone()[0]
        core=json.loads(self.db.execute('SELECT core FROM plan_versions WHERE id=?',(version,)).fetchone()[0])
        capacity={(s['item'],s['source']):s['qty'] for s in core['supplies']}
        reserved=defaultdict(int)
        for a in core['allocations']:
            if a['state']=='reserved':reserved[(a['item'],a['source'])]+=a['qty']
            self.assertLessEqual(a['available'],a['need_date'])
        self.assertTrue(all(qty<=capacity[key] for key,qty in reserved.items()))
        tp=[a for a in core['allocations'] if a['wo']=='WO-O02/10' and a['item']=='TP']
        self.assertEqual([2,2],sorted(a['qty'] for a in tp))
        self.assertEqual(1,sum(a['source']=='STOCK' for a in tp))
        lg=[a for a in core['allocations'] if a['item']=='LG' and a['source']!='STOCK']
        self.assertEqual(1,len({a['source'] for a in lg}))
        self.assertEqual({'WO-O02/10','WO-O03/10'},{a['wo'] for a in lg})

    def test_no_future_order_or_delay_knowledge(self):
        alternative=copy.deepcopy(self.scenario)
        alternative['events'][-1]['data']['lines'][0]['qty']=100
        alternative['events'][-1]['data']['due']='2027-02-26'
        delay=next(e for e in alternative['events'] if e['kind']=='delay_supplier')
        delay['data']['expected']='2027-02-15'
        run_live(self.db,self.scenario,'2027-01-18')
        other=connect(':memory:');self.addCleanup(other.close)
        run_live(other,alternative,'2027-01-18')
        self.assertEqual(self.db.execute('SELECT core FROM plan_versions').fetchone()[0],other.execute('SELECT core FROM plan_versions').fetchone()[0])
        self.assertEqual(3,self.db.execute('SELECT COUNT(*) FROM order_lines').fetchone()[0])
        before=json.loads(self.db.execute('SELECT core FROM plan_versions').fetchone()[0])
        source=next(s for s in before['supplies'] if s['source'].endswith('S02'))
        self.assertEqual('2027-01-20',source['available'])
        run_live(self.db,self.scenario,'2027-01-19')
        after=json.loads(self.db.execute('SELECT core FROM plan_versions ORDER BY id DESC LIMIT 1').fetchone()[0])
        self.assertEqual('2027-01-27',next(s for s in after['supplies'] if s['source'].endswith('S02'))['available'])

    def test_delay_direct_capacity_propagation_and_unchanged_order(self):
        opening=copy.deepcopy(self.scenario['events'][0]);opening['data']['config']['capacity']['A']=60
        opening['data']['config']['items']['TB']['initial_qty']=0
        self.engine.execute(opening)
        for i,qty in [(1,2),(2,2),(3,1)]:
            self.engine.execute(event('SEED'+str(i),'2027-01-18','seed_purchase','PO'+str(i),po='PO'+str(i),supplier='S01',expected='2027-01-20',lines=[dict(item='TB',qty=qty)]))
        for i,qty,due in [(1,2,'2027-01-22'),(2,2,'2027-01-25'),(3,1,'2027-02-01')]:
            self.engine.execute(event('ORDER'+str(i),'2027-01-18','order','T'+str(i),order='T'+str(i),customer='C01',due=due,lines=[dict(id='T'+str(i)+'/10',product='B',qty=qty)]))
        self.engine.execute(event('BEFORE','2027-01-18','replan','P'))
        old=json.loads(self.db.execute('SELECT core FROM plan_versions').fetchone()[0])
        self.engine.execute(event('DELAY','2027-01-19','supply_delay','PO1',po='PO1',expected='2027-01-21'))
        self.engine.execute(event('AFTER','2027-01-19','replan','P',delayed_po='PO1'))
        changes={r['wo']:r for r in self.db.execute('SELECT * FROM plan_changes WHERE version=2')}
        self.assertEqual('DIRECT_MATERIAL',changes['WO-T1/10']['impact'])
        self.assertEqual('CAPACITY_PROPAGATION',changes['WO-T2/10']['impact'])
        self.assertEqual('UNCHANGED',changes['WO-T3/10']['impact'])
        self.assertEqual(('2027-01-21','2027-01-20'),(changes['WO-T2/10']['old_start'],changes['WO-T2/10']['new_start']))
        new=json.loads(self.db.execute('SELECT core FROM plan_versions WHERE id=2').fetchone()[0])
        old_alloc={(a['wo'],a['item'],a['source']):a['qty'] for a in old['allocations']}
        new_alloc={(a['wo'],a['item'],a['source']):a['qty'] for a in new['allocations']}
        self.assertEqual(old_alloc,new_alloc)

    def test_freeze_started_work_and_preserve_accounting_facts(self):
        run_live(self.db,self.scenario,'2027-01-27')
        facts=lambda:{table:list(map(tuple,self.db.execute('SELECT * FROM '+table))) for table in ['operations','movements','journal','po_lines','completions']}
        before=facts()
        wo='WO-O02/10'
        old=[tuple(r) for r in self.db.execute('SELECT wo,date,center,minutes FROM plan WHERE wo=? ORDER BY date,center',(wo,))]
        self.engine.execute(event('FREEZE-PLAN','2027-01-28','replan','P'))
        after=[tuple(r) for r in self.db.execute('SELECT wo,date,center,minutes FROM plan WHERE wo=? ORDER BY date,center',(wo,))]
        self.assertEqual(old,after)
        self.assertEqual(before,facts())
        self.assertTrue(all(r['frozen'] for r in self.db.execute('SELECT frozen FROM version_slots WHERE version=(SELECT MAX(id) FROM plan_versions) AND wo=?',(wo,))))

    def test_superseded_queue_cannot_execute_and_done_not_replayed(self):
        run_live(self.db,self.scenario,'2027-01-18')
        old=self.db.execute("SELECT * FROM queue WHERE kind='issue' AND source='WO-O02/10'").fetchone()
        run_live(self.db,self.scenario,'2027-01-19')
        self.assertEqual('superseded',self.db.execute('SELECT status FROM queue WHERE id=?',(old['id'],)).fetchone()[0])
        data=json.loads(old['data']);data['_queue']=old['id']
        self.reject(event('STALE',old['date'],old['kind'],old['source'],**data),'교체')
        run_live(self.db,self.scenario)
        self.assertEqual(6,self.db.execute('SELECT COUNT(*) FROM completions').fetchone()[0])
        self.assertEqual(6,self.db.execute("SELECT COUNT(*) FROM events WHERE kind='issue'").fetchone()[0])
        before=self.dump();self.assertEqual(0,run_live(self.db,self.scenario));self.assertEqual(before,self.dump())

    def test_failed_plan_rolls_back_and_horizon_terminates(self):
        opening=copy.deepcopy(self.scenario['events'][0]);self.engine.execute(opening)
        self.engine.execute(event('LARGE','2027-01-18','order','BIG',order='BIG',customer='C01',due='2027-01-19',lines=[dict(id='BIG/10',product='B',qty=1000)]))
        self.reject(event('IMPOSSIBLE','2027-01-18','replan','P',horizon_days=3),'탐색기간')
        self.assertEqual(0,self.db.execute('SELECT COUNT(*) FROM plan_versions').fetchone()[0])
        self.assertEqual(0,self.db.execute('SELECT COUNT(*) FROM queue').fetchone()[0])
        self.assertEqual(0,self.db.execute('SELECT COUNT(*) FROM purchase_proposals').fetchone()[0])

    def test_failed_execution_keeps_queue_pending_and_rolls_back(self):
        opening=copy.deepcopy(self.scenario['events'][0]);opening['data']['config']['cash']=1000
        self.engine.execute(opening)
        self.engine.execute(event('SMALL','2027-01-18','order','X',order='X',customer='C01',due='2027-01-22',lines=[dict(id='X/10',product='B',qty=1)]))
        self.engine.execute(event('P','2027-01-18','replan','P'))
        issue=self.db.execute("SELECT * FROM queue WHERE kind='issue'").fetchone();self.execute_queue(issue)
        op=self.db.execute("SELECT * FROM queue WHERE kind='operation' ORDER BY date LIMIT 1").fetchone()
        before=self.dump()
        with self.assertRaisesRegex(BusinessError,'현금 부족'):self.execute_queue(op)
        self.assertEqual(before,self.dump())
        self.assertEqual('pending',self.db.execute('SELECT status FROM queue WHERE id=?',(op['id'],)).fetchone()[0])

    def test_replan_does_not_edit_closed_month(self):
        run_live(self.db,self.scenario,'2027-01-31')
        records=[tuple(r) for r in self.db.execute("SELECT * FROM journal WHERE date<'2027-02-01'")]
        self.reject(event('CLOSED-PLAN','2027-01-31','replan','P'),'마감기간')
        self.engine.execute(event('FEB-PLAN','2027-02-01','replan','P'))
        self.assertEqual(records,[tuple(r) for r in self.db.execute("SELECT * FROM journal WHERE date<'2027-02-01'")])

    def test_no_negative_material_capacity_or_precedence(self):
        run_live(self.db,self.scenario)
        for r in self.db.execute('SELECT * FROM snapshots'):
            s=json.loads(r['state'])
            self.assertTrue(all(v['qty']>=0 and v['amount']>=0 for v in s['stock'].values()))
            self.assertEqual(s['position']['assets'],s['position']['liabilities']+s['position']['equity'])
        for row in self.db.execute('SELECT o.date,o.center,SUM(o.minutes) used,c.capacity FROM operations o JOIN centers c ON c.id=o.center GROUP BY o.date,o.center'):
            self.assertLessEqual(row['used'],row['capacity'])
        for w in self.db.execute('SELECT * FROM work_orders'):
            prev=None
            for route in self.db.execute('SELECT * FROM routing WHERE product=? ORDER BY sequence',(w['product'],)):
                r=self.db.execute('SELECT MIN(date),MAX(date),SUM(minutes) FROM operations WHERE wo=? AND center=?',(w['id'],route['operation'])).fetchone()
                self.assertEqual(w['qty']*route['minutes'],r[2])
                if prev:self.assertGreater(r[0],prev)
                prev=r[1]
        self.assertEqual([],self.db.execute('PRAGMA foreign_key_check').fetchall())
        self.assertEqual('ok',self.db.execute('PRAGMA integrity_check').fetchone()[0])

    def test_resume_matches_uninterrupted_and_hash_guard(self):
        run_live(self.db,self.scenario,'2027-01-23')
        run_live(self.db,self.scenario)
        other=connect(':memory:');self.addCleanup(other.close);run_live(other,self.scenario)
        for table in ['events','plan_versions','allocations','queue','journal','operations','movements','daily_runs']:
            self.assertEqual(list(map(tuple,self.db.execute('SELECT * FROM '+table))),list(map(tuple,other.execute('SELECT * FROM '+table))),table)
        changed=copy.deepcopy(self.scenario);changed['name']='different'
        with self.assertRaisesRegex(BusinessError,'시나리오 변경'):run_live(self.db,changed)

    def test_resume_after_failure_mid_day_matches_clean_run(self):
        original=AdvancedEngine.after_command
        failed=[False]
        def fault(engine,command):
            original(engine,command)
            if command['kind']=='operation' and not failed[0]:
                failed[0]=True
                raise BusinessError('injected_mid_day_failure')
        with patch.object(AdvancedEngine,'after_command',fault):
            with self.assertRaisesRegex(BusinessError,'injected_mid_day_failure'):
                run_live(self.db,self.scenario)
        self.assertEqual(1,self.db.execute("SELECT COUNT(*) FROM events WHERE kind='issue'").fetchone()[0])
        self.assertEqual(0,self.db.execute('SELECT COUNT(*) FROM operations').fetchone()[0])
        run_live(self.db,self.scenario)
        other=connect(':memory:');self.addCleanup(other.close);run_live(other,self.scenario)
        for table in ['events','queue','journal','movements','daily_runs']:
            self.assertEqual(list(map(tuple,self.db.execute('SELECT * FROM '+table))),list(map(tuple,other.execute('SELECT * FROM '+table))),table)

    def test_multi_line_order_ships_once_after_both_products_complete(self):
        scenario=copy.deepcopy(self.scenario)
        scenario['events']=[scenario['events'][0],event('MIXED-ORDER','2027-01-18','order','MIXED',order='MIXED',customer='C01',due='2027-01-22',lines=[dict(id='MIXED/10',product='B',qty=1),dict(id='MIXED/20',product='P',qty=1)])]
        run_live(self.db,scenario)
        self.assertEqual(1,self.db.execute("SELECT COUNT(*) FROM events WHERE kind='ship'").fetchone()[0])
        finishes=[r[0] for r in self.db.execute('SELECT complete_date FROM work_orders')]
        ship=self.db.execute("SELECT date FROM events WHERE kind='ship'").fetchone()[0]
        self.assertEqual(max(finishes),ship)
        self.assertEqual(400000,-balances(self.db)['SALES'])
        self.assertEqual(206000,balances(self.db)['COGS'])

    def test_reports_have_versioned_material_capacity_and_plan_aggregates(self):
        run_live(self.db,self.scenario)
        with tempfile.TemporaryDirectory() as tmp:
            summary=export_live(self.db,tmp);root=Path(tmp)
            self.assertIn('2,112,000',summary)
            for f in root.glob('*.csv'):self.assertTrue(f.read_bytes().startswith(b'\xef\xbb\xbf'))
            def read(name):
                with (root/name).open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))
            forecasts=read('material_projection.csv')
            self.assertTrue(all(int(r['기말예상수량'])>=0 for r in forecasts))
            self.assertTrue(all(r['공급가능일']<=r['필요일'] for r in read('reservation_history.csv') if r['예약상태']=='reserved'))
            aggregates=read('plan_aggregates.csv')
            for version in range(1,6):
                for field in ['계획분','완료대수']:
                    sums=[sum(int(r[field]) for r in aggregates if r['버전']==str(version) and r['구분']==kind) for kind in ['일','주','월']]
                    self.assertEqual(sums[0],sums[1]);self.assertEqual(sums[1],sums[2])
            orders=read('order_fulfillment.csv')
            self.assertEqual(6,len(orders))
            self.assertEqual([0,7,8,1,6,1],[int(r['실제지연일']) for r in orders])
            self.assertEqual(42,len(read('daily_balances.csv')))
            self.assertEqual(2,len(read('monthly_financials.csv')))

if __name__=='__main__':unittest.main()
