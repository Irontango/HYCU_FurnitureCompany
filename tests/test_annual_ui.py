import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from streamlit.testing.v1 import AppTest
from abc_furniture.experiment import ExperimentStore
ROOT=Path(__file__).resolve().parents[1]

class AnnualUITests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.env=patch.dict(os.environ,{'ABC_DATA_DIR':self.tmp.name+'/legacy','ABC_ANNUAL_DIR':self.tmp.name+'/annual'});self.env.start();self.addCleanup(self.env.stop)
        self.store=ExperimentStore(self.tmp.name+'/annual')
    def app(self):
        a=AppTest.from_file(ROOT/'app.py',default_timeout=60).run();a.radio(key='nav').set_value('연간·반복 실험').run();self.ok(a);return a
    def ok(self,a):self.assertEqual([],[(e.message) for e in a.exception])
    def test_create_progress_refresh_and_service_metrics(self):
        a=self.app();a.date_input(key='annual_end').set_value(__import__('datetime').date(2027,1,31))
        a.button(key='annual_create_submit').click().run();self.ok(a)
        self.assertEqual(1,len(self.store.list()));identity=self.store.list()[0]['id']
        a.button(key='annual_progress').click().run();self.ok(a)
        r=self.store.runs(identity)[0];self.assertEqual('ok',r['status'])
        saved=json.loads((self.store.folder(r['id'])/'summary.json').read_text(encoding='utf-8'));self.assertEqual(r['summary'],saved)
        # All displayed stats are generated from the same service report.
        profit=self.store.report(identity)['statistics'][0]['mean'];self.assertEqual(saved['profit'],profit)
        self.assertTrue(any('profit' in str(d.value) for d in a.dataframe));before=r['elapsed'];a.run();self.ok(a);self.assertEqual(before,self.store.runs(identity)[0]['elapsed'])
        a.button(key='annual_details').click().run();self.ok(a);self.assertTrue((self.store.folder(r['id'])/'reports'/'journals.csv').exists())
    def test_comparison_and_errors_render(self):
        c=json.loads((ROOT/'data/annual_config.json').read_text(encoding='utf-8'));c.update(end='2027-01-31',replications=1)
        identity=self.store.create(c);self.store.progress(identity,3)
        a=self.app();self.ok(a);self.assertTrue(any('baseline' in str(d.value) for d in a.dataframe))
        self.assertTrue(any('baseline' in str(d.value) for d in a.dataframe))
        # Invalid inputs leave the existing three run databases intact.
        a.text_area(key='annual_config').set_value('{bad json');a.button(key='annual_create_submit').click().run();self.ok(a);self.assertTrue(a.error)
        self.assertEqual(1,len(self.store.list()));self.assertEqual(3,len(self.store.runs(identity)))
