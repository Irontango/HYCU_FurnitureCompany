"""Independent oracles, keyed randomness, online information, carry and batch isolation."""
import copy
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from abc_furniture.annual_model import scenario,draw,supply_news,validate
from abc_furniture.experiment import ExperimentStore,distribution,statistics_report,classify,summarize
from abc_furniture.accounting import BusinessError,balances,profit
from abc_furniture.db import connect
from abc_furniture.advanced import AdvancedEngine
from abc_furniture.live_simulation import run_live,event
from abc_furniture.planner import fingerprint
ROOT=Path(__file__).resolve().parents[1]

def config(end='2027-01-31'):
    c=json.loads((ROOT/'data/annual_config.json').read_text(encoding='utf-8'));c.update(end=end,replications=1)
    return c

def digest(db):return fingerprint(list(db.iterdump()))

def fixed(end='2027-12-31'):
    c=config(end);c['delay_bps']={k:0 for k in c['delay_bps']}
    s=scenario(c,0);s['events']=s['events'][:1]
    s['events'].append(event('ORDER-SMALL','2027-01-04','order','SMALL',order='SMALL',customer='C01',due='2027-01-11',lines=[dict(id='SMALL/10',product='B',qty=2)]))
    return s

class AnnualTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=ExperimentStore(self.temp.name)
    def con(self):
        db=connect(':memory:');from abc_furniture.advanced_db import install;install(db);self.addCleanup(db.close);return db
    def test_independent_deterministic_annual_values(self):
        s=fixed();db=self.con();run_live(db,s);r=summarize(db,s)
        # B2: material 120000 + 100min*300 labor + 100min*100 OH =160000.
        # January 140000 profit; eleven idle months 110000 =>30000 annual profit.
        self.assertEqual((300000,160000,30000,10270000,280000,11030000),(r['sales'],r['cogs'],r['profit'],r['cash'],r['raw'],r['assets']))
        self.assertEqual('2027-01-11',r['orders'][0]['shipment']);self.assertEqual(12,len(r['monthly']))
        self.assertEqual(140000,r['monthly'][0]['profit']);self.assertTrue(all(m['balanced'] for m in r['monthly']))
        self.assertEqual(1,r['year_closes']);self.assertEqual(-30000,balances(db)['RETAINED'])
        self.assertEqual(0,balances(db)['SALES']);self.assertEqual(0,balances(db)['COGS'])
        d=digest(db);run_live(db,s);self.assertEqual(d,digest(db))
    def test_identical_seed_full_log_and_checkpoint_reproduction(self):
        s=scenario(config(),0);a=self.con();b=self.con();run_live(a,s);run_live(b,s,'2027-01-15');run_live(b,s)
        self.assertEqual(digest(a),digest(b));self.assertEqual(summarize(a,s),summarize(b,s))
        c=self.con();run_live(c,scenario(config(),0));self.assertEqual(digest(a),digest(c))
    def test_different_seed_and_separate_stream(self):
        c=config();a=scenario(c,0);c['master_seed']+=1;b=scenario(c,0)
        self.assertNotEqual(a['events'][1:],b['events'][1:]);self.assertNotEqual(draw(1,0,'demand','x'),draw(1,0,'supply','x'))
        self.assertEqual(draw(1,0,'demand','x'),draw(1,0,'demand','x'))
        subprocess_value=subprocess.check_output([sys.executable,'-c',"from abc_furniture.annual_model import draw;print(draw(1,0,'demand','x'))"],cwd=ROOT,text=True)
        self.assertEqual(str(draw(1,0,'demand','x')),subprocess_value.strip())
    def test_common_demand_and_latent_shocks_all_cases(self):
        c=config();ss=[scenario(c,3,k) for k in ('baseline','capacity','supply')]
        self.assertEqual(ss[0]['events'][1:],ss[1]['events'][1:]);self.assertEqual(ss[0]['events'][1:],ss[2]['events'][1:])
        self.assertEqual(240,ss[1]['events'][0]['data']['config']['capacity']['A'])
        # Changing probability does not change the external latent draws or demand.
        c['delay_bps']={k:0 for k in c['delay_bps']};self.assertEqual(ss[0]['events'][1:],scenario(c,3)['events'][1:])
    def test_future_orders_and_delay_notices_not_visible(self):
        s=fixed('2027-01-31');s['annual']['config']['delay_bps']['S01']=10000
        s['events'].append(event('FUTURE','2027-01-25','order','FUTURE',order='FUTURE',customer='C01',due='2027-02-10',lines=[dict(id='FUTURE/10',product='P',qty=10)]))
        a=self.con();b=self.con();without=copy.deepcopy(s);without['events'].pop()
        run_live(a,s,'2027-01-15');run_live(b,without,'2027-01-15')
        self.assertEqual([x for x in a.iterdump() if 'live_scenario_hash' not in x],[x for x in b.iterdump() if 'live_scenario_hash' not in x])
        # Purchase on Jan4; next-workday notice Jan5; no delay visible on Jan4.
        q=self.con();opening=s['events'][0];engine=AdvancedEngine(q);engine.execute(opening)
        engine.execute(event('P','2027-01-04','seed_purchase','PO-EXACT',po='PO-EXACT',supplier='S01',lines=[dict(item='TB',qty=1)]))
        c=s['annual']['config'];c['notice_workdays']={'values':[1],'weights':[1]};c['extra_workdays']={'values':[3],'weights':[1]}
        self.assertEqual([],supply_news(q,s,'2027-01-04'));self.assertEqual(0,q.execute('SELECT COUNT(*) FROM delay_notices').fetchone()[0])
        news=supply_news(q,s,'2027-01-05');self.assertEqual('PO-EXACT',news[0]['source']);self.assertEqual('2027-01-11',news[0]['data']['expected'])
    def test_probability_zero_one_and_zero_delay(self):
        s=fixed('2027-01-31');db=self.con();e=AdvancedEngine(db);e.execute(s['events'][0]);e.execute(event('P','2027-01-04','seed_purchase','P',po='P',supplier='S01',lines=[dict(item='TB',qty=1)]))
        c=s['annual']['config'];c['notice_workdays']={'values':[1],'weights':[1]};c['extra_workdays']={'values':[1],'weights':[1]}
        self.assertEqual([],supply_news(db,s,'2027-01-05'));c['delay_bps']['S01']=10000
        self.assertEqual(1,len(supply_news(db,s,'2027-01-05')));c['extra_workdays']['values']=[0]
        self.assertEqual([],supply_news(db,s,'2027-01-05'))
    def test_exact_multiple_po_ids_and_received_not_targeted(self):
        s=fixed('2027-01-31');c=s['annual']['config'];c['delay_bps']['S01']=10000;c['notice_workdays']={'values':[1],'weights':[1]};c['extra_workdays']={'values':[1],'weights':[1]}
        db=self.con();e=AdvancedEngine(db);e.execute(s['events'][0])
        for k in ('P1','P2'):e.execute(event(k,'2027-01-04','seed_purchase',k,po=k,supplier='S01',lines=[dict(item='TB',qty=1)]))
        self.assertEqual({'P1','P2'},{n['source'] for n in supply_news(db,s,'2027-01-05')})
        with db:db.execute("UPDATE documents SET status='received' WHERE id='P1'")
        self.assertEqual(['P2'],[n['source'] for n in supply_news(db,s,'2027-01-05')])
    def test_experiment_isolation_resume_and_no_duplicate_aggregation(self):
        c=config();c['replications']=2;i=self.store.create(c,('baseline',),token='one')
        self.assertEqual(i,self.store.create(c,('baseline',),token='one'))
        self.store.progress(i,1,'2027-01-15');first=self.store.runs(i)[0];self.assertEqual('paused',first['status'])
        self.assertFalse(self.store.runs(i)[1]['clock']);self.store.progress(i,2)
        done=self.store.runs(i);self.assertTrue(all(r['status']=='ok' for r in done))
        db1=self.store.database(done[0]['id']);blob=db1.read_bytes()
        self.assertEqual([],self.store.progress(i,100));self.assertEqual(blob,db1.read_bytes())
        self.assertEqual(2,self.store.report(i)['statistics'][0]['n']);self.assertNotEqual(done[0]['id'],done[1]['id'])
    def test_failures_preserved_and_not_zero_observations(self):
        c=config();c['initial_cash']=0;c['weekly_count']={'values':[1],'weights':[1]}
        i=self.store.create(c,('baseline',));r=self.store.progress(i)[0];self.assertEqual('cash_shortfall',r['status'])
        run=self.store.runs(i)[0];self.assertTrue((self.store.folder(run['id'])/'failed_attempt.sqlite3').exists())
        self.assertTrue(run['error']);report=self.store.report(i)
        self.assertEqual(0,report['statistics'][0]['n']);self.assertIsNone(report['statistics'][0]['mean']);self.assertEqual(1,report['frequencies'][0]['cash_shortfall_rate'])
        self.assertEqual([],self.store.progress(i));self.assertEqual('cash_shortfall',self.store.progress(i,retry_failed=True)[0]['status'])
    def test_planning_and_runtime_error_classification_and_checkpoint(self):
        self.assertEqual('planning_impossible',classify(BusinessError('탐색기간 3일 내 실행 불가: WO')))
        self.assertEqual('error',classify(RuntimeError('현금 부족')))
        c=config();i=self.store.create(c,('baseline',));self.store.progress(i,1,'2027-01-15');r=self.store.runs(i)[0];path=self.store.database(r['id']);before=path.read_bytes()
        with patch('abc_furniture.experiment.run_live',side_effect=RuntimeError('injected')):
            self.assertEqual('error',self.store.progress(i)[0]['status'])
        self.assertEqual(before,path.read_bytes());self.assertEqual('2027-01-15',self.store.runs(i)[0]['clock'])
        self.assertEqual('ok',self.store.progress(i,retry_failed=True)[0]['status'])
    def test_actual_planning_impossible(self):
        c=config();c['horizon_days']=3;c['weekly_count']={'values':[1],'weights':[1]};c['quantity']={'values':[100],'weights':[1]}
        i=self.store.create(c,('baseline',));self.assertEqual('planning_impossible',self.store.progress(i)[0]['status'])
    def test_hand_statistics_quantiles_failures_and_paired_differences(self):
        d=distribution([10,20,30,40]);self.assertEqual(dict(n=4,mean=25,median=25.0,min=10,max=40,p10=10,p50=20,p90=40),d)
        def run(rep,case,value,status='ok'):
            return dict(rep=rep,case_name=case,status=status,summary={**{k:value for k in __import__('abc_furniture.experiment',fromlist=['METRICS']).METRICS},'delay_occurrence':rep==1} if status=='ok' else None)
        rs=[run(0,'baseline',10),run(1,'baseline',20),run(0,'capacity',15),run(1,'capacity',17),run(2,'capacity',0,'error')]
        r=statistics_report(rs,['baseline','capacity']);d=next(x for x in r['differences'] if x['metric']=='profit')
        self.assertEqual((2,1, -3,5),(d['n'],d['mean'],d['min'],d['max']))
        self.assertEqual(0.5,r['frequencies'][0]['delay_occurrence_rate']);self.assertEqual(1,r['frequencies'][1]['execution_error'])
    def test_annual_end_unfinished_wip_rm_ar_ap_carry_and_yearclose(self):
        s=fixed();s['events']=[s['events'][0]]
        # Independent December boundary: old B2 ships Dec29 unpaid; P10 starts
        # Dec30 (long assembly) and remains WIP; B2 due next Jan stays raw/queued.
        for identity,day,product,qty,due in [('A','2027-12-20','B',2,'2027-12-29'),('B','2027-12-27','P',10,'2028-01-06'),('C','2027-12-30','B',2,'2028-01-14')]:
            s['events'].append(event('ORDER-'+identity,day,'order',identity,order=identity,customer='C01',due=due,lines=[dict(id=identity+'/10',product=product,qty=qty)]))
        db=self.con();run_live(db,s);r=summarize(db,s)
        self.assertGreater(r['ar'],0);self.assertGreater(r['ap'],0);self.assertGreater(r['raw'],0)
        # Force B lot to start before year-end by its due date, while not forcing completion.
        self.assertGreater(r['wip'],0);self.assertGreater(r['unfinished'],0);self.assertGreater(r['pending_events'],0)
        closing=balances(db);self.assertEqual(1,r['year_closes']);before=digest(db);run_live(db,s);self.assertEqual(before,digest(db))
        continued=copy.deepcopy(s);continued['end']='2028-01-01'
        with db:db.execute("UPDATE meta SET value=? WHERE key='live_scenario_hash'",(fingerprint(continued),))
        run_live(db,continued);self.assertEqual(closing,balances(db));self.assertEqual('2028-01-01',db.execute("SELECT value FROM meta WHERE key='clock'").fetchone()[0])
    def test_validation_and_100_reps_config(self):
        c=config();c['replications']=100;self.assertEqual(100,validate(c)['replications'])
        for change in ({'replications':0},{'initial_cash':-1},{'start':'2027-02-01'}):
            bad=copy.deepcopy(c);bad.update(change)
            with self.assertRaises(BusinessError):validate(bad)
    def test_cli_service_and_saved_metrics_same(self):
        c=config();p=Path(self.temp.name)/'input.json';p.write_text(json.dumps(c),encoding='utf-8')
        rid=subprocess.check_output([sys.executable,'run_annual.py','create','--root',self.temp.name,'--config',str(p),'--single'],cwd=ROOT,text=True).strip()
        subprocess.check_call([sys.executable,'run_annual.py','progress','--root',self.temp.name,'--id',rid],cwd=ROOT,stdout=subprocess.DEVNULL)
        run=self.store.runs(rid)[0];saved=json.loads((self.store.folder(run['id'])/'summary.json').read_text(encoding='utf-8'))
        self.assertEqual(saved,run['summary']);self.assertEqual(saved,self.store.details(run['id']))
        self.assertEqual(b'\xef\xbb\xbf',(Path(self.temp.name)/rid/'runs.csv').read_bytes()[:3])

    def test_two_progress_requests_serialize_without_duplicates(self):
        from concurrent.futures import ThreadPoolExecutor
        c=config();i=self.store.create(c,('baseline',))
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _:self.store.progress(i,1),range(2)))
        self.assertEqual(1,sum(len(x) for x in results));self.assertEqual('ok',self.store.runs(i)[0]['status'])
        db=connect(str(self.store.database(self.store.runs(i)[0]['id'])))
        self.addCleanup(db.close);self.assertEqual('ok',db.execute('PRAGMA integrity_check').fetchone()[0])

    def test_checkpoint_catalog_interruption_recovers_prior_pointer(self):
        c=config('2027-02-28');i=self.store.create(c,('baseline',));self.store.progress(i,1,'2027-01-31')
        r=self.store.runs(i)[0];prior=self.store.database(r['id']);snapshot=prior.read_bytes()
        # A hard stop after DB work but before pointer publication cannot replace the prior DB.
        real_run=run_live
        def interrupt(db,s,until):
            real_run(db,s,until)
            raise KeyboardInterrupt('simulated process interruption')
        with patch('abc_furniture.experiment.run_live',side_effect=interrupt):
            with self.assertRaises(KeyboardInterrupt):self.store.progress(i)
        self.assertEqual(snapshot,prior.read_bytes());self.assertEqual(prior,self.store.database(r['id']))
        self.assertEqual('2027-01-31',self.store.runs(i)[0]['clock']);self.assertEqual('ok',self.store.progress(i)[0]['status'])

    def test_carry_service_forks_without_opening_repost(self):
        c=config('2027-12-31');c['weekly_count']={'values':[0],'weights':[1]}
        i=self.store.create(c,('baseline',));self.store.progress(i);r=self.store.runs(i)[0];original=self.store.database(r['id']).read_bytes()
        end=r['summary'];continued=self.store.carry(r['id'],'2028-01-01')
        self.assertEqual(end['assets'],continued['assets']);self.assertEqual(end['equity'],continued['equity']);self.assertEqual(end['events'],continued['events'])
        self.assertEqual(original,self.store.database(r['id']).read_bytes())
        with self.assertRaises(BusinessError):self.store.carry(r['id'],'2028-01-01')

    def test_trace_reads_success_checkpoint_not_initial_empty_database(self):
        c=config();i=self.store.create(c,('baseline',));self.store.progress(i)
        r=self.store.runs(i)[0];order=r['summary']['orders'][0]['order'];trace=self.store.trace(r['id'],order)
        self.assertTrue(trace['events']);self.assertTrue(trace['documents']);self.assertTrue(trace['journal']);self.assertTrue(trace['costs'])
        self.assertIn(order,trace['trace']['documents'])
