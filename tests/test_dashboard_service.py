"""v3 services: isolated runs, historical views, editing, export and CLI parity."""
import copy
import csv
import io
import json
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from abc_furniture.run_service import RunStore
from abc_furniture.scenario_editor import validate,preflight,tables,from_tables
from abc_furniture.simulation import load_scenario,run
from abc_furniture.live_simulation import run_live
from abc_furniture.advanced import AdvancedEngine
from abc_furniture.accounting import balances,BusinessError
from abc_furniture.db import connect

ROOT=Path(__file__).resolve().parents[1]

class DashboardServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=RunStore(self.temp.name)
        self.scenario=load_scenario(ROOT/'data/multi_order.json')

    def create(self,scenario=None,name='test',token=None):return self.store.create(scenario or self.scenario,name,token)

    def test_service_matches_cli_business_tables_for_both_modes(self):
        for filename in ['scenario.json','multi_order.json']:
            scenario=load_scenario(ROOT/'data'/filename)
            info=self.create(scenario,filename);self.store.advance(info['id'],'all')
            cli=connect(':memory:')
            try:
                (run_live if scenario.get('mode')=='live' else run)(cli,scenario)
                db=sqlite3.connect(self.store.database(info['id']))
                try:
                    for table in ['events','journal','movements','operations','completions','open_items','settlements']:
                        self.assertEqual(list(map(tuple,cli.execute('SELECT * FROM '+table))),db.execute('SELECT * FROM '+table).fetchall(),filename+' '+table)
                finally:db.close()
            finally:cli.close()

    def test_run_isolation_and_copy_immutability(self):
        source=copy.deepcopy(self.scenario)
        a=self.create(name='a');b=self.create(name='b')
        original_b=self.store.database(b['id']).read_bytes()
        self.store.advance(a['id'],'all')
        self.assertEqual(original_b,self.store.database(b['id']).read_bytes())
        self.assertEqual(0,self.store.info(b['id'])['revision'])
        self.assertEqual(source,self.scenario)
        self.assertNotEqual(self.store.database(a['id']),self.store.database(b['id']))

    def test_create_and_progress_request_idempotency_and_stale_revision(self):
        a=self.create(token='create-once');b=self.create(token='create-once')
        self.assertEqual(a['id'],b['id']);self.assertEqual(1,len(self.store.list_runs()))
        r=self.store.advance(a['id'],'day',expected_revision=0,token='day-once')
        self.assertEqual(r,self.store.advance(a['id'],'day',expected_revision=0,token='day-once'))
        self.assertEqual('2027-01-18',self.store.info(a['id'])['clock'])
        stale=self.store.advance(a['id'],'day',expected_revision=0,token='other')
        self.assertTrue(stale['stale']);self.assertEqual(r['revision'],stale['revision'])
        with self.assertRaises(BusinessError):self.store.advance(a['id'],'all',expected_revision=0,token='day-once')

    def test_concurrent_duplicate_day_requests_do_not_skip_a_day(self):
        a=self.create()
        with ThreadPoolExecutor(max_workers=2) as executor:
            results=list(executor.map(lambda _:self.store.advance(a['id'],'day',expected_revision=0,token='concurrent'),range(2)))
        self.assertEqual(results[0],results[1]);self.assertEqual(1,self.store.info(a['id'])['revision'])

    def test_clock_moves_on_empty_days_and_next_event_is_correct(self):
        a=self.create(load_scenario(ROOT/'data/scenario.json'))
        self.store.advance(a['id'],'until','2027-01-02')
        v=self.store.view(a['id']);self.assertEqual('2027-01-02',v['summary']['asof']);self.assertEqual('2027-01-01',v['last_transaction'])
        self.store.advance(a['id'],'day')
        self.assertEqual('2027-01-03',self.store.info(a['id'])['clock'])
        self.assertEqual('2027-01-26',self.store.advance(a['id'],'next')['clock'])
        with self.assertRaises(BusinessError):self.store.advance(a['id'],'until','2027-01-01')

    def test_historical_view_has_no_future_actual_or_mutable_status(self):
        a=self.create();self.store.advance(a['id'],'all')
        current=self.store.view(a['id']);past=self.store.view(a['id'],'2027-01-19')
        self.assertEqual(6,len(current['orders']));self.assertEqual(3,len(past['orders']))
        self.assertEqual(0,past['summary']['sales']);self.assertEqual(0,past['summary']['counts']['paid'])
        self.assertTrue(all(e['date']<='2027-01-19' for e in past['events']))
        self.assertTrue(all(e['date']<='2027-01-19' for e in past['journal']))
        self.assertTrue(all(o['shipped'] is None for o in past['orders']))
        self.assertTrue(all(v['asof']<='2027-01-19' for v in past['versions']))
        jan=self.store.view(a['id'],'2027-01-31');self.assertEqual(1304000,jan['summary']['wip'])
        self.assertEqual(900000,jan['summary']['ar'])
        self.assertEqual(6,self.store.view(a['id'])['summary']['counts']['paid'])
        with self.assertRaises(BusinessError):self.store.view(a['id'],'2027-03-01')

    def test_view_financials_match_ledger_and_existing_csv(self):
        a=self.create();self.store.advance(a['id'],'all');v=self.store.view(a['id'])
        db=connect(str(self.store.database(a['id'])))
        try:self.assertEqual(balances(db),v['balances'])
        finally:db.close()
        csv_path=self.store.database(a['id']).parent/'reports/monthly_financials.csv'
        with csv_path.open(encoding='utf-8-sig') as stream:legacy=list(csv.DictReader(stream))
        for expected,actual in zip(legacy,v['financials']):
            for column,key in [('매출','sales'),('매출원가','cogs'),('순이익','profit'),('현금','cash'),('재공품','wip'),('자산합계','assets')]:self.assertEqual(int(expected[column]),actual[key])
        partial=self.store.view(a['id'],'2027-01-28')
        self.assertEqual('잠정',partial['financials'][0]['state'])
        self.assertEqual('결산',v['financials'][0]['state'])

    def test_edit_copies_all_supported_inputs_and_rejects_inconsistent_supplier_leads(self):
        original=copy.deepcopy(self.scenario);values=tables(original)
        values['orders'][0]['qty']=3;values['orders'][0]['customer']='C03'
        values['orders'][0]['due']='2027-01-25'
        values['capacities'][0]['minutes']=180
        values['materials'][0]['initial_qty']=5
        values['delays'][0]['expected']='2027-01-22'
        edited=from_tables(original,values,'edited')
        self.assertEqual(original,self.scenario)
        self.assertEqual(3,tables(edited)['orders'][0]['qty'])
        self.assertEqual('2027-01-22',tables(edited)['delays'][0]['expected'])
        self.assertEqual(180,next(e['data']['config']['capacity']['A'] for e in edited['events'] if e['kind']=='opening'))
        bad=copy.deepcopy(original);bad['events'][0]['data']['config']['items']['TB']['lead']=3
        with self.assertRaisesRegex(BusinessError,'같은 공급업체'):validate(bad)

    def test_editor_can_copy_v1_to_automatic_mode_without_mutating_fixed_original(self):
        original=load_scenario(ROOT/'data/scenario.json');frozen=copy.deepcopy(original)
        edited=from_tables(original,tables(original),'automatic copy')
        self.assertEqual(frozen,original);self.assertEqual('live',edited['mode'])
        self.assertEqual({'opening','order'},{e['kind'] for e in edited['events']})
        preflight(edited)

    def test_invalid_input_and_failed_preflight_preserve_existing_runs(self):
        a=self.create();self.store.advance(a['id'],'all')
        path=self.store.database(a['id']);before=path.read_bytes();count=len(self.store.list_runs())
        variants=[]
        invalid=copy.deepcopy(self.scenario);invalid['events'][0]['data']['config']['capacity']['A']=0;variants.append(invalid)
        invalid=copy.deepcopy(self.scenario);next(e for e in invalid['events'] if e['kind']=='order')['data']['lines'][0]['qty']=-1;variants.append(invalid)
        invalid=copy.deepcopy(self.scenario);next(e for e in invalid['events'] if e['kind']=='delay_supplier')['data']['purchase_date']='2027-01-17';variants.append(invalid)
        invalid=copy.deepcopy(self.scenario);next(e for e in invalid['events'] if e['kind']=='order')['data']['lines'][0]['product']='UNKNOWN';variants.append(invalid)
        for item in variants:
            with self.assertRaises(BusinessError):self.create(item)
        self.assertEqual(count,len(self.store.list_runs()));self.assertEqual(before,path.read_bytes())

    def test_ambiguous_delay_target_is_rejected_not_silently_first(self):
        scenario=copy.deepcopy(self.scenario)
        for index in range(2):
            scenario['events'].insert(1,dict(id='SEED-'+str(index),date=scenario['start'],kind='seed_purchase',source='SEED-'+str(index),data=dict(po='SEED-'+str(index),supplier='S02',lines=[dict(item='LG',qty=8)])))
        with self.assertRaisesRegex(BusinessError,'정확히 1건'):preflight(scenario)
        self.assertEqual([],self.store.list_runs())

    def test_runtime_failure_leaves_entire_previous_revision_and_other_run_untouched(self):
        a=self.create();b=self.create(name='other')
        self.store.advance(a['id'],'until','2027-01-19')
        before=self.store.info(a['id']);path=self.store.database(a['id']);data=path.read_bytes()
        other_data=self.store.database(b['id']).read_bytes()
        original=AdvancedEngine.after_command
        def failure(engine,event):
            original(engine,event)
            if event['kind']=='operation':raise BusinessError('injected_failure')
        with patch.object(AdvancedEngine,'after_command',failure):
            with self.assertRaisesRegex(BusinessError,'직전 실행 보존'):self.store.advance(a['id'],'all')
        after=self.store.info(a['id'])
        self.assertEqual(before['clock'],after['clock']);self.assertEqual(before['revision'],after['revision'])
        self.assertEqual(data,path.read_bytes());self.assertEqual(other_data,self.store.database(b['id']).read_bytes())
        self.assertEqual('error',after['status'])
        self.store.advance(a['id'],'all');self.assertEqual(2112000,self.store.view(a['id'])['summary']['profit'])

    def test_comparison_period_and_common_cutoff_guards(self):
        base=self.create(name='base');strong=self.create(load_scenario(ROOT/'data/capacity_increase.json'),'strong')
        self.store.advance(base['id'],'all');self.store.advance(strong['id'],'until','2027-01-31')
        with self.assertRaisesRegex(BusinessError,'같은 기준일'):self.store.compare([base['id'],strong['id']],'2027-02-28')
        result=self.store.compare([base['id'],strong['id']],'2027-01-31')
        self.assertEqual({'2027-01-31'},{r['through'] for r in result['metrics']})
        old=self.create(load_scenario(ROOT/'data/scenario.json'));self.store.advance(old['id'],'all')
        with self.assertRaisesRegex(BusinessError,'시작일'):self.store.compare([old['id'],base['id']],'2027-02-28')

    def test_three_comparison_cases_and_no_invented_roi(self):
        identities=[]
        for filename in ['multi_order.json','capacity_increase.json','supply_improvement.json']:
            r=self.create(load_scenario(ROOT/'data'/filename),filename);self.store.advance(r['id'],'all');identities.append(r['id'])
        comparison=self.store.compare(identities,'2027-02-28')
        self.assertEqual([1,3,2],[r['ontime'] for r in comparison['metrics']])
        self.assertEqual([23,11,8],[r['total_delay'] for r in comparison['metrics']])
        self.assertTrue(all(r['profit']==2112000 for r in comparison['metrics']))
        self.assertTrue(all('roi' not in r for r in comparison['metrics']))

    def test_export_contains_db_scenario_csv_and_trace_links(self):
        a=self.create();self.store.advance(a['id'],'all');v=self.store.view(a['id'])
        trace=v['traces']['O02']
        self.assertIn('WO-O02/10',trace['documents'])
        self.assertTrue(any(j['event_id'] in trace['events'] and j['account']=='COGS' for j in v['journal']))
        with zipfile.ZipFile(io.BytesIO(self.store.bundle(a['id']))) as archive:
            self.assertIsNone(archive.testzip())
            self.assertIn('simulation.sqlite3',archive.namelist());self.assertIn('scenario.json',archive.namelist())
            self.assertTrue(archive.read('dashboard_summary.csv').startswith(b'\xef\xbb\xbf'))
            self.assertEqual(self.scenario,json.loads(archive.read('scenario.json')))

if __name__=='__main__':unittest.main()
