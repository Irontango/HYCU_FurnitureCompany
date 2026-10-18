import json,os,unittest
from unittest.mock import patch
from streamlit.testing.v1 import AppTest
from api_harness import RunningAPI
from abc_furniture.jobs import JobStore,Worker
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class JobPortalTests(unittest.TestCase):
 def setUp(self):
  self.server=RunningAPI().__enter__();self.addCleanup(lambda:self.server.__exit__());e=patch.dict(os.environ,{'ABC_API_URL':self.server.url});e.start();self.addCleanup(e.stop)
 def login(self,a,user):
  a.text_input(key='login_username').set_value(user);a.text_input(key='login_password').set_value(self.server.passwords[user]);a.button(key='login_submit').click().run();self.assertFalse(a.exception)
 def app(self):return AppTest.from_file(ROOT/'portal_app.py',default_timeout=60).run()
 def test_operator_create_pause_resume_report_and_viewer_boundary(self):
  a=self.app();self.login(a,'operator');a.radio(key='api_mode').set_value('연간 작업').run();self.assertFalse(a.exception);c=json.loads(a.text_area(key='job_config_single').value);c['end']='2027-01-03';a.text_area(key='job_config_single').set_value(json.dumps(c));a.button(key='job_create').click().run();self.assertFalse(a.exception)
  s=JobStore(self.server.root/'jobs');jid=s.list()[0]['id'];self.assertEqual('queued',s.row(jid)['status']);a.button(key='job_pause').click().run();self.assertEqual('paused',s.row(jid)['status']);a.button(key='job_resume').click().run();self.assertEqual('queued',s.row(jid)['status'])
  with Worker(s) as w:
   while w.step():pass
  a.run();self.assertFalse(a.exception);a.button(key='job_report').click().run();self.assertFalse(a.exception)
  with Worker(s) as w:
   while w.step():pass
  a.run();a.button(key='api_logout').click().run();self.login(a,'viewer');a.radio(key='api_mode').set_value('연간 작업').run();self.assertFalse(a.exception);self.assertFalse(any(b.key in ('job_create','job_pause','job_resume','job_cancel') for b in a.button))
 def test_invalid_json_and_cancel_do_not_touch_business(self):
  a=self.app();self.login(a,'operator');a.radio(key='api_mode').set_value('연간 작업').run();a.text_area(key='job_config_single').set_value('{bad');a.button(key='job_create').click().run();self.assertTrue(a.error);self.assertFalse(a.exception);s=JobStore(self.server.root/'jobs');self.assertEqual([],s.list())
  c=json.loads((ROOT/'data/annual_config.json').read_text(encoding='utf-8'));c.update(replications=1,end='2027-01-02');a.text_area(key='job_config_single').set_value(json.dumps(c));a.button(key='job_create').click().run();a.button(key='job_cancel').click().run();self.assertFalse(a.exception);self.assertEqual('cancelled',s.list()[0]['status']);self.assertEqual([],s.info(s.list()[0]['id'])['runs'])
