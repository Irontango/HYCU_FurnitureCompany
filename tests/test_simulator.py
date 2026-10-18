"""Independent acceptance values from the business definition, not engine targets."""
import copy
import csv
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from abc_furniture.db import connect
from abc_furniture.engine import Engine
from abc_furniture.accounting import BusinessError,balances,profit,position,split_amount,post
from abc_furniture.simulation import load_scenario,run
from abc_furniture.reports import export
from abc_furniture.calendar import add_workdays,due_date

ROOT=Path(__file__).resolve().parents[1]
SCENARIO=ROOT/'data/scenario.json'

class SimulationTests(unittest.TestCase):
    def setUp(self):
        self.db=connect(':memory:'); self.addCleanup(self.db.close)
        self.engine=Engine(self.db)
        self.scenario=load_scenario(SCENARIO)

    def through(self, identity):
        for event in self.scenario['events']:
            self.engine.execute(copy.deepcopy(event))
            if event['id']==identity: break

    def event(self, identity, day, kind, **data):
        return dict(id=identity,date=day,kind=kind,source=data.get('wo',data.get('order',identity)),data=data)

    def state(self):
        return '\n'.join(self.db.iterdump())

    def reject(self, event, message=None):
        before=self.state()
        with self.assertRaises(BusinessError) as caught:
            self.engine.execute(event)
        if message: self.assertIn(message,str(caught.exception))
        self.assertEqual(before,self.state(),'실패 처리의 원장 또는 상태가 남음')

    def snapshot(self, event):
        return json.loads(self.db.execute('SELECT state FROM snapshots WHERE event_id=?',(event,)).fetchone()[0])

    def test_A01_bom_purchase_and_supply_trace(self):
        self.through('GR-S03')
        expected={'TB':(10,4,6,180000),'TP':(5,2,3,180000),'LG':(60,20,40,200000),'FT':(15,6,9,45000),'PK':(15,6,9,45000)}
        for item,(gross,available,shortage,amount) in expected.items():
            r=self.db.execute('SELECT * FROM mrp WHERE item=?',(item,)).fetchone()
            self.assertEqual((gross,available,shortage),(r['gross'],r['available'],r['shortage']))
            self.assertEqual(amount,self.db.execute('SELECT SUM(qty*price) FROM po_lines WHERE item=?',(item,)).fetchone()[0])
        self.assertEqual(650000,balances(self.db)['RM']-400000)
        for r in self.db.execute('SELECT * FROM requirements'):
            self.assertEqual(r['qty'],self.db.execute('SELECT SUM(qty) FROM allocations WHERE wo=? AND item=?',(r['wo'],r['item'])).fetchone()[0])
        self.assertEqual(3,self.db.execute('SELECT COUNT(*) FROM open_items').fetchone()[0])

    def test_A02_schedule_capacity_due_date(self):
        run(self.db,self.scenario)
        self.assertEqual([('A',600),('I',200),('K',150)],[(r[0],r[1]) for r in self.db.execute('SELECT center,SUM(minutes) FROM operations GROUP BY center ORDER BY center')])
        self.assertEqual(0,self.db.execute('SELECT COUNT(*) FROM (SELECT o.date,o.center,SUM(o.minutes) m,c.capacity FROM operations o JOIN centers c ON c.id=o.center GROUP BY o.date,o.center HAVING m>c.capacity)').fetchone()[0])
        self.assertEqual(15,self.db.execute('SELECT SUM(qty) FROM completions').fetchone()[0])
        self.assertEqual('2027-02-03',self.db.execute("SELECT date FROM events WHERE kind='ship'").fetchone()[0])

    def test_A03_A04_A05_all_event_snapshots(self):
        run(self.db,self.scenario)
        # cash, RM, WIP, FG, AR, AP, WIP qty, FG qty; hand-calculated document checkpoints.
        expected={
          'OPEN':(10000000,400000,0,0,0,0,0,0),
          'GR-S03':(10000000,1050000,0,0,0,650000,0,0),
          'B-A':(9910000,450000,720000,0,0,650000,10,0),
          'CLOSE-01':(9890000,450000,720000,0,0,650000,10,0),
          'B-I':(9770000,0,1330000,0,0,650000,15,0),
          'FG-B':(9710000,0,610000,800000,0,650000,5,10),
          'FG-P':(9695000,0,0,1430000,0,650000,0,15),
          'SHIP':(9695000,0,0,0,2750000,650000,0,0),
          'PAY-S03':(9045000,0,0,0,2750000,0,0,0),
          'RECEIVE':(11795000,0,0,0,0,0,0,0),
          'CLOSE-02':(11740000,0,0,0,0,0,0,0)}
        for event,values in expected.items():
            with self.subTest(event=event):
                s=self.snapshot(event);b=s['balances']
                actual=tuple(b[k] for k in ('CASH','RM','WIP','FG','AR'))+(-b['AP'],s['stock']['WIP']['qty'],s['stock']['FG']['qty'])
                self.assertEqual(values,actual)
        self.assertEqual({'FT':5,'LG':20,'PK':5,'TB':0,'TP':5},self.snapshot('CLOSE-01')['raw_qty'])
        self.assertTrue(all(q==0 for q in self.snapshot('CLOSE-02')['raw_qty'].values()))

    def test_A06_all_events_and_months_reconcile(self):
        run(self.db,self.scenario)
        for row in self.db.execute('SELECT id,date FROM events'):
            s=self.snapshot(row['id']);b=s['balances'];p=s['position']
            self.assertEqual(0,sum(b.values()))
            self.assertEqual(p['assets'],p['liabilities']+p['equity'])
            for loc in ('RM','WIP','FG'):self.assertEqual(b[loc],s['stock'][loc]['amount'])
            self.engine.day=row['date'];self.engine.validate()
        for m in range(1,13):
            s=self.snapshot(f'CLOSE-{m:02d}')
            self.assertEqual(0,s['balances']['OH_CONTROL'])
            self.assertEqual(0,s['balances']['OH_APPLIED'])
        self.assertEqual('ok',self.db.execute('PRAGMA integrity_check').fetchone()[0])
        self.assertEqual([],self.db.execute('PRAGMA foreign_key_check').fetchall())

    def test_A07_replay_and_changed_payload(self):
        self.assertEqual(37,run(self.db,self.scenario))
        before=self.state()
        self.assertEqual(0,run(self.db,self.scenario))
        self.assertEqual(before,self.state())
        changed=copy.deepcopy(self.scenario['events'][1]); changed['data']['lines'][0]['qty']=11
        self.reject(changed,'같은 이벤트 ID')

    def test_A08_shortage_rolls_back_earlier_item_movements(self):
        self.through('PO-S03')
        for identity in ('GR-S02','GR-S03'):
            self.engine.execute(next(e for e in self.scenario['events'] if e['id']==identity))
        # FT, LG, PK are moved before TB is discovered unavailable; whole command rolls back.
        self.reject(self.event('BAD-ISSUE','2027-01-29','issue',wo='WO-B001'),'부족')
        self.assertEqual(0,self.db.execute("SELECT COUNT(*) FROM movements WHERE location='WIP'").fetchone()[0])

    def test_A08_cash_shortage_rolls_back_posted_journal(self):
        self.through('OPEN')
        self.reject(self.event('TOO-MUCH','2027-01-02','expense',amount=10000001),'현금 부족')

    def test_A08_operation_order_same_day_and_missing_completion(self):
        self.through('MI-B')
        self.reject(self.event('REVERSED','2027-01-29','operation',wo='WO-B001',center='I'),'공정 역전')
        self.engine.execute(next(e for e in self.scenario['events'] if e['id']=='B-A'))
        self.reject(self.event('SAME-DAY','2027-01-29','operation',wo='WO-B001',center='I'),'동일일')
        self.reject(self.event('EARLY-FG','2027-01-29','complete',wo='WO-B001'),'전 공정')
        self.reject(self.event('EARLY-SHIP','2027-01-29','ship',order='SO-001',shipment='BAD-SHIP'),'전량 완료')

    def test_A08_actual_capacity_not_just_plan_capacity(self):
        self.through('B-A')
        self.engine.execute(self.event('P-EARLY-ISSUE','2027-01-29','issue',wo='WO-P001'))
        self.reject(self.event('P-OVER-CAP','2027-01-29','operation',wo='WO-P001',center='A'),'일일 능력')

    def test_A08_plan_capacity_and_partial_shipment(self):
        self.through('SO')
        event=copy.deepcopy(next(e for e in self.scenario['events'] if e['id']=='PLAN'))
        event['data']['work_orders'][1]['operations'][0]['date']='2027-01-29'
        self.reject(event,'계획 능력')
        self.engine.execute(next(e for e in self.scenario['events'] if e['id']=='PLAN'))
        for e in self.scenario['events']:
            if e['date']>='2027-01-26' and e['id'] not in ('SO','PLAN'):
                self.engine.execute(e)
                if e['id']=='FG-P':break
        self.reject(self.event('EXCESS-SHIP','2027-02-03','ship',order='SO-001',shipment='BAD',qty=16),'초과 출하')

    def test_A08_closed_period_and_duplicate_month_close(self):
        self.through('CLOSE-01')
        self.reject(self.event('LATE-POST','2027-01-31','expense',amount=100),'마감기간')
        self.reject(self.event('OTHER-CLOSE','2027-01-31','close'),'마감기간')
        self.reject(self.event('BACKDATED','2027-01-30','expense',amount=100),'소급')

    def test_A09_static_duplicate_purchase_and_late_supply(self):
        self.through('PO-S01')
        self.reject(self.event('DUP-PO','2027-01-26','purchase',order='SO-001',po='ANOTHER-PO',supplier='S01',items=['TB','TP']),'중복 발주')
        self.db.close();self.db=connect(':memory:');self.engine=Engine(self.db)
        self.through('PLAN')
        # Supplier promised arrival Jan30->Feb1 would miss Jan29; cannot allocate.
        self.reject(self.event('LATE-PO','2027-01-28','purchase',order='SO-001',po='LATE-PO',supplier='S01',items=['TB','TP']),'필요일')

    def test_A10_resume_month_carry_forward_and_scenario_guard(self):
        run(self.db,self.scenario,'2027-01-31')
        original=self.snapshot('CLOSE-01')
        count=run(self.db,self.scenario)
        self.assertEqual(25,count)
        self.assertEqual(original,self.snapshot('CLOSE-01'))
        b1=balances(self.db,'2027-01-31');b2=balances(self.db,'2027-02-28');movement=balances(self.db,'2027-02-28','2027-02-01')
        self.assertEqual(b2,{a:b1[a]+movement[a] for a in b1})
        changed=copy.deepcopy(self.scenario);changed['name']='changed'
        with self.assertRaisesRegex(BusinessError,'시나리오 변경'):run(self.db,changed)

    def test_A11_year_close_profit_and_next_year(self):
        run(self.db,self.scenario)
        b=balances(self.db)
        self.assertEqual(1220000,profit(self.db,'2027-01-01','2027-12-31'))
        self.assertEqual(1320000,profit(self.db,'2027-02-01','2027-02-28'))
        self.assertEqual(-1220000,b['RETAINED'])
        for a in ('SALES','COGS','IDLE','OTHER_EXPENSE'):self.assertEqual(0,b[a])
        self.assertEqual(12220000,position(self.db,'2027-12-31')['assets'])
        self.assertEqual(12220000,position(self.db,'2028-01-01')['equity'])
        self.reject(self.event('SECOND-YEAR-CLOSE','2027-12-31','year_close'),'이미 연말')
        self.engine.execute(self.event('NEXT-CLOSE','2028-01-31','close'))
        self.assertEqual(-10000,profit(self.db,'2028-01-01','2028-01-31'))
        self.assertEqual(0,profit(self.db,'2028-01-01','2028-01-01'))

    def test_A12_nonzero_overhead_adjustment_to_wip(self):
        self.through('B-A')
        self.engine.execute(self.event('DIFF-CLOSE','2027-01-31','close',extra_cash_overhead=1001))
        self.assertEqual(721001,balances(self.db)['WIP'])
        self.assertEqual(9888999,balances(self.db)['CASH'])
        self.assertEqual(0,balances(self.db)['OH_CONTROL'])
        self.assertEqual(0,balances(self.db)['OH_APPLIED'])

    def test_A12_nonzero_overhead_adjustment_to_cogs(self):
        self.through('RECEIVE')
        self.engine.execute(self.event('DIFF-CLOSE','2027-02-28','close',extra_cash_overhead=1001))
        b=balances(self.db)
        self.assertEqual(1431001,b['COGS']);self.assertEqual(0,b['WIP']);self.assertEqual(0,b['FG'])
        self.assertEqual(1318999,profit(self.db,'2027-02-01','2027-02-28'))
        adjustments=[tuple(r) for r in self.db.execute("SELECT wo,amount FROM costs WHERE category='overhead_adjustment' ORDER BY wo")]
        self.assertEqual([('WO-B001',308),('WO-P001',693)],adjustments)

    def test_A12_nonzero_overhead_adjustment_to_finished_goods(self):
        for event in self.scenario['events']:
            if event['id'] in ('SHIP','RECEIVE'):continue
            if event['id']=='CLOSE-02':break
            self.engine.execute(event)
        self.engine.execute(self.event('FG-DIFF-CLOSE','2027-02-28','close',extra_cash_overhead=1001))
        self.assertEqual(1431001,balances(self.db)['FG'])
        self.assertEqual(0,balances(self.db)['COGS'])
        self.assertEqual(1431001,self.engine.stock('FG')[1])

    def test_low_utilization_depreciation_allocation(self):
        # 1 minute of activity: applied OH=100, actual depreciation=10,000.
        self.through('MI-B')
        self.engine.execute(self.event('PARTIAL','2027-01-29','operation',wo='WO-B001',center='A',minutes=1))
        self.engine.execute(self.event('PARTIAL-CLOSE','2027-01-31','close'))
        self.assertEqual(610300,balances(self.db)['WIP'])
        self.assertEqual(0,balances(self.db)['OH_CONTROL'])

    def test_multiday_partial_operation(self):
        self.through('MI-B')
        self.engine.execute(self.event('HALF','2027-01-29','operation',wo='WO-B001',center='A',minutes=150))
        self.reject(self.event('NOT-FINISHED','2027-02-01','operation',wo='WO-B001',center='I'),'공정 역전')
        self.engine.execute(self.event('SECOND-HALF','2027-02-01','operation',wo='WO-B001',center='A',minutes=150))
        self.engine.execute(self.event('INSPECT','2027-02-02','operation',wo='WO-B001',center='I'))
        self.assertEqual(760000,balances(self.db)['WIP'])

    def test_failed_inspection_holds_work_order(self):
        self.through('CLOSE-01')
        self.engine.execute(self.event('FAILED-INSPECTION','2027-02-01','operation',wo='WO-B001',center='I',passed=False))
        self.assertEqual('hold',self.engine.document('WO-B001')['status'])
        self.reject(self.event('BLOCKED-PACK','2027-02-02','operation',wo='WO-B001',center='K'),'보류')

    def test_reversal_keeps_original_and_reconciles_settlement(self):
        self.through('RECEIVE')
        self.engine.execute(self.event('REV-RECEIVE','2027-02-18','reverse',reversal_of='RECEIVE'))
        self.assertEqual(2750000,balances(self.db)['AR'])
        self.assertEqual('shipped',self.engine.document('SO-001')['status'])
        self.assertEqual(1,self.db.execute("SELECT COUNT(*) FROM events WHERE id='RECEIVE'").fetchone()[0])
        before=self.state()
        with self.assertRaisesRegex(BusinessError,'이미 역분개'):
            self.engine.execute(self.event('DUP-REV','2027-02-18','reverse',reversal_of='RECEIVE'))
        self.assertEqual(before,self.state())
        self.engine.execute(self.event('CORRECT-RECEIVE','2027-02-19','settle',open_item='SH-001'))
        self.assertEqual(0,balances(self.db)['AR'])

    def test_reversal_in_open_month_of_closed_month_expense(self):
        self.through('OPEN')
        self.engine.execute(self.event('WRONG-EXP','2027-01-02','expense',amount=123))
        self.engine.execute(self.event('JAN-CLOSE','2027-01-31','close'))
        self.engine.execute(self.event('CORRECT-EXP','2027-02-01','reverse',reversal_of='WRONG-EXP'))
        self.assertEqual(-10123,profit(self.db,'2027-01-01','2027-01-31'))
        self.assertEqual(123,profit(self.db,'2027-02-01','2027-02-28'))
        self.assertEqual(10000000,balances(self.db)['CASH'])
        self.reject(self.event('UNSAFE-REV','2027-02-01','reverse',reversal_of='OPEN'),'재고 관련')

    def test_reporting_bom_encoding_historical_balances_plan_vs_actual(self):
        run(self.db,self.scenario)
        with tempfile.TemporaryDirectory() as tmp:
            export(self.db,tmp);p=Path(tmp)
            for f in p.glob('*.csv'):self.assertTrue(f.read_bytes().startswith(b'\xef\xbb\xbf'))
            with (p/'monthly_financials.csv').open(encoding='utf-8-sig') as f:rows=list(csv.DictReader(f))
            self.assertEqual(12,len(rows))
            self.assertEqual('9890000',rows[0]['현금'])
            self.assertEqual('12220000',rows[-1]['자산합계'])
            self.assertEqual('1220000',rows[-1]['이익잉여금'])
            self.assertEqual('0',rows[-1]['미대체누적손익'])
            with (p/'plan_vs_actual.csv').open(encoding='utf-8-sig') as f:plans=list(csv.DictReader(f))
            self.assertTrue(all(r['시간차이']=='0' and r['수량차이']=='0' for r in plans))
            self.assertEqual(950,sum(int(r['계획분']) for r in plans if r['구분']=='월'))
            self.assertEqual(950,sum(int(r['계획분']) for r in plans if r['구분']=='주'))
            self.assertEqual(15,sum(int(r['실적완료대수']) for r in plans if r['구분']=='월'))
            with (p/'daily_balances.csv').open(encoding='utf-8-sig') as f:days=list(csv.DictReader(f))
            self.assertEqual(365,len(days))
            self.assertTrue(all(r['자산합계(간접비미정산포함)']==r['부채자본합계'] for r in days))
            with (p/'capacity.csv').open(encoding='utf-8-sig') as f:capacity=list(csv.DictReader(f))
            january=next(r for r in capacity if r['구분']=='월' and r['기간']=='2027-01' and r['작업장']=='A')
            self.assertEqual('10080',january['가용분'])
            self.assertEqual('300',january['실적분'])

    def test_engine_is_not_bound_to_reference_order_quantities(self):
        event=copy.deepcopy(self.scenario['events'][0]);self.engine.execute(event)
        self.engine.execute(self.event('OTHER-ORDER','2027-01-04','order',order='CUSTOM',customer='C02',due='2027-01-08',lines=[{'id':'CUSTOM/1','product':'B','qty':2}]))
        self.engine.execute(self.event('OTHER-PLAN','2027-01-04','plan',order='CUSTOM',work_orders=[{'id':'CUSTOM-WO','line':'CUSTOM/1','operations':[{'center':'A','date':'2027-01-05'},{'center':'I','date':'2027-01-06'},{'center':'K','date':'2027-01-07'}]}]))
        self.engine.execute(self.event('OTHER-ISSUE','2027-01-05','issue',wo='CUSTOM-WO'))
        for i,(day,center) in enumerate([('2027-01-05','A'),('2027-01-06','I'),('2027-01-07','K')]):self.engine.execute(self.event(f'OTHER-OP-{i}',day,'operation',wo='CUSTOM-WO',center=center))
        self.engine.execute(self.event('OTHER-FG','2027-01-07','complete',wo='CUSTOM-WO'))
        self.engine.execute(self.event('OTHER-SHIP','2027-01-07','ship',order='CUSTOM',shipment='CUSTOM-SH'))
        self.assertEqual(300000,-balances(self.db)['SALES'])
        self.assertEqual(160000,balances(self.db)['COGS'])

    def test_calendar_integer_allocation_and_unbalanced_journal(self):
        self.assertEqual('2027-02-02',add_workdays('2027-01-29',2))
        self.assertEqual('2027-02-15',due_date('2027-01-30',14))
        self.assertEqual([('a',333),('b',668)],split_amount(1001,[('a',1),('b',2)]))
        self.assertEqual([('a',-333),('b',-668)],split_amount(-1001,[('a',1),('b',2)]))
        self.through('OPEN')
        with self.assertRaises(BusinessError):post(self.db,'OPEN','2027-01-01',[('CASH',1,0),('CAPITAL',0,2)])

    def test_cli_new_reset_resume_and_partial_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=[sys.executable,'-m','abc_furniture','run','--db',str(Path(tmp)/'sim.db'),'--reports',str(Path(tmp)/'reports')]
            r=subprocess.run(base+['--reset','--until','2027-01-31'],cwd=ROOT,capture_output=True,text=True)
            self.assertEqual(0,r.returncode,r.stderr)
            r=subprocess.run(base+['--resume'],cwd=ROOT,capture_output=True,text=True)
            self.assertEqual(0,r.returncode,r.stderr)
            r=subprocess.run(base+['--resume'],cwd=ROOT,capture_output=True,text=True)
            self.assertIn('신규 처리 이벤트: 0건',r.stdout)
            r=subprocess.run(base,cwd=ROOT,capture_output=True,text=True)
            self.assertNotEqual(0,r.returncode)

if __name__=='__main__':unittest.main()
