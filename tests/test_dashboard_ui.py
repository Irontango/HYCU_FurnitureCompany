"""Real Streamlit script execution through its official AppTest harness."""
import os
import tempfile
import unittest
from pathlib import Path
from datetime import date
from unittest.mock import patch
try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest=None
from abc_furniture.run_service import RunStore
from abc_furniture.simulation import load_scenario

ROOT=Path(__file__).resolve().parents[1]

@unittest.skipUnless(AppTest is not None,'Install requirements.txt to execute Streamlit UI tests')
class DashboardUITests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.environment=patch.dict(os.environ,{'ABC_DATA_DIR':self.temp.name});self.environment.start();self.addCleanup(self.environment.stop)
        self.store=RunStore(self.temp.name)

    def seed(self,filename='multi_order.json',name='기준'):
        r=self.store.create(load_scenario(ROOT/'data'/filename),name);self.store.advance(r['id'],'all');return r

    def app(self):
        app=AppTest.from_file(ROOT/'app.py',default_timeout=45).run();self.ok(app);return app

    def ok(self,app):self.assertEqual([],[(e.message) for e in app.exception])

    def test_create_progress_refresh_resume_and_reopen(self):
        app=self.app()
        app.text_input(key='new_run_name').set_value('UI 실습')
        app.button(key='create_run_submit').click().run();self.ok(app)
        self.assertEqual(1,len(self.store.list_runs()));identity=app.session_state['selected_run']
        app.button(key='advance_day').click().run();self.ok(app)
        self.assertEqual('2027-01-18',self.store.info(identity)['clock'])
        revision=self.store.info(identity)['revision'];app.run();self.ok(app)
        self.assertEqual(revision,self.store.info(identity)['revision'])
        app.button(key='advance_next').click().run();self.ok(app)
        self.assertEqual('2027-01-19',self.store.info(identity)['clock'])
        app.button(key='advance_all').click().run();self.ok(app)
        self.assertEqual('2027-02-28',self.store.info(identity)['clock'])
        reopened=self.app();self.assertEqual(identity,reopened.session_state['selected_run'])
        self.assertTrue(reopened.button(key='advance_all').disabled)

    def test_all_nine_pages_render_without_exceptions(self):
        self.seed();app=self.app()
        for page in ['운영 요약','수주·납기','생산계획·실적','자재·구매','생산·출하 이력','원가·회계','시나리오 편집','시나리오 비교','내보내기']:
            app.radio(key='nav').set_value(page).run();self.ok(app)
            self.assertIn(page,app.title[0].value)

    def test_historical_date_changes_metrics_without_advancing_run(self):
        r=self.seed();app=self.app()
        app.date_input(key='asof_'+r['id']+'_1').set_value(date(2027,1,19)).run();self.ok(app)
        metrics={m.label:m.value for m in app.metric}
        self.assertEqual('0원',metrics['매출']);self.assertEqual('3건',metrics['접수 누계']);self.assertEqual('0건',metrics['수금 완료'])
        self.assertEqual('2027-02-28',self.store.info(r['id'])['clock'])

    def test_order_to_journal_and_back_navigation(self):
        self.seed();app=self.app()
        app.radio(key='nav').set_value('수주·납기').run()
        app.selectbox(key='order_picker').set_value('O02').run()
        app.button(key='to_finance').click().run();self.ok(app)
        self.assertEqual('원가·회계',app.radio(key='nav').value)
        self.assertTrue(app.checkbox(key='finance_order_filter').value)
        choices=app.selectbox(key='journal_event').options
        target=next(x for x in choices if x!='전체')
        app.selectbox(key='journal_event').set_value(target).run()
        app.button(key='journal_to_event').click().run();self.ok(app)
        self.assertEqual('생산·출하 이력',app.radio(key='nav').value)
        self.assertEqual(target,app.selectbox(key='history_event').value)

    def test_editor_saves_new_run_and_original_is_unchanged(self):
        old=self.seed();original=self.store.database(old['id']).read_bytes();app=self.app()
        app.radio(key='nav').set_value('시나리오 편집').run()
        app.button(key='save_edited').click().run();self.ok(app)
        self.assertEqual(2,len(self.store.list_runs()))
        new=app.session_state['selected_run'];self.assertNotEqual(old['id'],new)
        self.assertEqual(original,self.store.database(old['id']).read_bytes())
        self.assertIsNone(self.store.info(new)['clock'])
        app.button(key='save_edited').click().run();self.ok(app)
        self.assertEqual(2,len(self.store.list_runs()),'같은 저장 요청이 새 실행을 중복 생성')

    def test_three_case_comparison_renders_metrics_and_download(self):
        for filename,name in [('multi_order.json','기준'),('capacity_increase.json','능력 증대'),('supply_improvement.json','공급 개선')]:self.seed(filename,name)
        app=self.app();app.radio(key='nav').set_value('시나리오 비교').run();self.ok(app)
        self.assertGreaterEqual(len(app.dataframe),3)
        self.assertEqual([23,11,8],list(app.dataframe[0].value['total_delay']))
        self.assertTrue(any('ROI' in e.value for e in app.caption))

if __name__=='__main__':unittest.main()
