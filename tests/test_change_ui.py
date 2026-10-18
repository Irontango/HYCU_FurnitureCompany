import json,os,tempfile,unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch
from streamlit.testing.v1 import AppTest
from abc_furniture.change_service import ChangeStore
from abc_furniture.run_service import RunStore
ROOT=Path(__file__).resolve().parents[1]

class ChangeUITests(unittest.TestCase):
 def setUp(self):
  self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup)
  self.env=patch.dict(os.environ,{'ABC_CHANGE_DIR':self.t.name+'/changes','ABC_DATA_DIR':self.t.name+'/runs','ABC_ANNUAL_DIR':self.t.name+'/annual'});self.env.start();self.addCleanup(self.env.stop);self.store=ChangeStore(self.t.name+'/changes')
 def ok(self,a):self.assertEqual([],[(e.message) for e in a.exception])
 def app(self):
  a=AppTest.from_file(ROOT/'app.py',default_timeout=60).run();a.radio(key='nav').set_value('주문 변경·승인').run();self.ok(a);return a
 def test_create_request_analyze_approve_apply_and_past_view(self):
  a=self.app();a.button(key='change_demo_create').click().run();self.ok(a);rid=self.store.list()[0]['id']
  a.text_area(key='change_patch_'+rid+'_R1').set_value('{"quantities":{"R1/10":6}}');a.text_input(key='change_reason').set_value('고객 추가요청');a.button(key='change_request_submit').click().run();self.ok(a)
  q=self.store.view(rid)['requests'][0]['id'];a.button(key='change_submit').click().run();self.ok(a);a.button(key='change_analyze').click().run();self.ok(a)
  self.assertTrue(any('2027-01-27' in str(d.value) for d in a.dataframe));a.button(key='change_approve').click().run();self.ok(a)
  a.date_input(key='change_target_'+rid).set_value(date(2027,1,19));a.button(key='change_advance').click().run();self.ok(a)
  self.assertEqual('applied',self.store.view(rid)['requests'][0]['status']);before=self.store.info(rid)['revision'];a.run();self.ok(a);self.assertEqual(before,self.store.info(rid)['revision'])
  info=self.store.info(rid);a.date_input(key='change_asof_'+rid+'_'+str(info['revision'])).set_value(date(2027,1,18)).run();self.ok(a)
  self.assertEqual(4,self.store.view(rid,'2027-01-18')['orders'][0]['qty']);self.assertFalse(any(b.key=='change_approve' for b in a.button))
 def test_cancel_export_and_blocked_error_message(self):
  rid=self.store.create(json.loads((ROOT/'data/change_scenario.json').read_text(encoding='utf-8')),'2027-01-18');a=self.app()
  a.selectbox(key='change_action').set_value('cancel');a.text_area(key='change_patch_'+rid+'_R1').set_value('{}');a.text_input(key='change_reason').set_value('전체 취소');a.button(key='change_request_submit').click().run();self.ok(a)
  for key in ('change_submit','change_analyze','change_approve'):a.button(key=key).click().run();self.ok(a)
  a.date_input(key='change_target_'+rid).set_value(date(2027,1,19));a.button(key='change_advance').click().run();self.ok(a);a.button(key='change_export').click().run();self.ok(a)
  self.assertTrue((self.store.root/rid/'reports/change_audit.csv').exists());self.assertTrue(any('cancelled' in str(d.value) for d in a.dataframe))
  a.button(key='change_approve').click().run();self.ok(a);self.assertTrue(a.error)
 def test_existing_order_detail_forks_without_changing_original(self):
  old=RunStore(self.t.name+'/runs');s=json.loads((ROOT/'data/change_scenario.json').read_text(encoding='utf-8'));r=old.create(s);old.advance(r['id'],'until','2027-01-18');blob=old.database(r['id']).read_bytes()
  a=AppTest.from_file(ROOT/'app.py',default_timeout=60).run();a.radio(key='nav').set_value('수주·납기').run();a.button(key='fork_control').click().run();self.ok(a)
  self.assertEqual('주문 변경·승인',a.radio(key='nav').value);self.assertEqual(1,len(self.store.list()));self.assertEqual(blob,old.database(r['id']).read_bytes())
