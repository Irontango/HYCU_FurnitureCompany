import ast,json,os,sqlite3,unittest
from pathlib import Path
from unittest.mock import patch
from streamlit.testing.v1 import AppTest
from api_harness import RunningAPI
from abc_furniture.portal_client import PortalClient,PortalError
from abc_furniture.change_service import ChangeStore
ROOT=Path(__file__).resolve().parents[1]

class PortalTests(unittest.TestCase):
 def setUp(self):
  self.server=RunningAPI().__enter__();self.addCleanup(lambda:self.server.__exit__());self.env=patch.dict(os.environ,{'ABC_API_URL':self.server.url});self.env.start();self.addCleanup(self.env.stop)
  self.store=ChangeStore(self.server.root/'business')
 def ok(self,a):self.assertEqual([],[(e.message) for e in a.exception])
 def app(self):
  a=AppTest.from_file(ROOT/'portal_app.py',default_timeout=60).run();self.ok(a);return a
 def login(self,a,user):
  a.text_input(key='login_username').set_value(user);a.text_input(key='login_password').set_value(self.server.passwords[user]);a.button(key='login_submit').click().run();self.ok(a)
 def logout(self,a):a.button(key='api_logout').click().run();self.ok(a)
 def test_login_request_analyze_approve_progress_and_view_roles(self):
  a=self.app();self.login(a,'sales');a.text_area(key='api_patch').set_value('{"quantities":{"R1/10":6}}');a.text_input(key='api_reason').set_value('추가 수량');a.button(key='api_create').click().run();self.ok(a);a.button(key='api_submit').click().run();self.ok(a)
  self.assertFalse(any(b.key=='api_approve' for b in a.button));self.logout(a)
  self.login(a,'planner');a.button(key='api_analyze').click().run();self.ok(a);self.assertTrue(any('changes' in d.value.columns and d.value.iloc[0]['changes']['qty']['after']==6 and d.value.iloc[0]['changes']['planned']['after']=='2027-01-27' for d in a.dataframe));self.logout(a)
  self.login(a,'manager');a.button(key='api_approve').click().run();self.ok(a);self.logout(a)
  self.login(a,'operator');a.button(key='api_advance').click().run();self.ok(a);self.assertEqual('applied',self.store.view(self.server.rid)['requests'][0]['status']);self.logout(a)
  self.login(a,'viewer');self.assertFalse(any(b.key=='api_create' for b in a.button));a.text_input(key='api_asof').set_value('2027-01-18').run();self.ok(a);self.assertTrue(any('requester' in d.value.columns and d.value['status'].tolist()==['approved'] for d in a.dataframe));self.assertFalse(any(b.key=='api_advance' for b in a.button))
 def test_network_lost_response_retry_does_not_duplicate(self):
  a=self.app();self.login(a,'sales');a.text_area(key='api_patch').set_value('{"due":"2027-01-27"}');a.text_input(key='api_reason').set_value('납기 변경')
  real=PortalClient.call;lost=[False]
  def call(client,method,path,*args,**kwargs):
   result=real(client,method,path,*args,**kwargs)
   if method=='POST' and path.endswith('/requests') and not lost[0]:lost[0]=True;raise PortalError(0,'CONNECTION_ERROR','응답 유실 검증')
   return result
  with patch.object(PortalClient,'call',call):a.button(key='api_create').click().run()
  self.ok(a);self.assertTrue(a.error);self.assertEqual(1,len(self.store.view(self.server.rid)['requests']));a.run();a.button(key='api_retry').click().run();self.ok(a);self.assertEqual(1,len(self.store.view(self.server.rid)['requests']));self.assertNotIn('api_pending',a.session_state)
 def test_expired_session_relogin_and_invalid_json(self):
  a=self.app();self.login(a,'sales');a.text_area(key='api_patch').set_value('{bad');a.text_input(key='api_reason').set_value('오류 검증');a.button(key='api_create').click().run();self.ok(a);self.assertTrue(a.error);self.assertEqual(0,len(self.store.view(self.server.rid)['requests']))
  con=sqlite3.connect(self.server.root/'auth.sqlite3');con.execute('UPDATE sessions SET expires=0');con.commit();con.close();a.run();self.ok(a);self.assertTrue(a.error);a.button(key='api_relogin').click().run();self.ok(a);self.assertTrue(a.text_input(key='login_username'))
 def test_http_only_import_boundary(self):
  for name in ('portal_app.py','abc_furniture/portal_client.py'):
   source=(ROOT/name).read_text(encoding='utf-8');tree=ast.parse(source)
   for node in ast.walk(tree):
    if isinstance(node,ast.Import):mods=[a.name for a in node.names]
    elif isinstance(node,ast.ImportFrom):mods=[node.module or '']
    else:continue
    self.assertFalse(any('sqlite' in m or 'change_service' in m or 'api_service' in m or 'api_security' in m for m in mods))
