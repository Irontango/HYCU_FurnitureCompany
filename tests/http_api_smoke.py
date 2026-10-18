"""Real localhost HTTP end-to-end, sanitized output only; no auth artifacts retained."""
import io,json,sys,time,zipfile,subprocess,os,socket,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))
from api_harness import RunningAPI
from abc_furniture.portal_client import PortalClient,PortalError

def main():
 started=time.monotonic();steps=[]
 with RunningAPI() as server:
  clients={}
  for user in server.passwords:
   data=PortalClient(server.url).call('POST','/auth/login',dict(username=user,password=server.passwords[user]));clients[user]=PortalClient(server.url,data['access_token'])
  sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1];sock.close()
  env=dict(os.environ,ABC_API_URL=server.url)
  with open(server.root/'portal.log','w',encoding='utf-8') as log:
   process=subprocess.Popen([sys.executable,'-m','streamlit','run','portal_app.py','--server.address=127.0.0.1','--server.port='+str(port),'--server.headless=true','--browser.gatherUsageStats=false'],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
   try:
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}));end=time.monotonic()+20
    while True:
     try:
      with opener.open('http://127.0.0.1:'+str(port)+'/_stcore/health',timeout=1) as response:assert response.status==200
      with opener.open('http://127.0.0.1:'+str(port)+'/',timeout=1) as response:assert b'<html' in response.read()
      break
     except Exception:
      if time.monotonic()>end:raise RuntimeError('portal health failed')
      time.sleep(.1)
   finally:
    process.terminate();process.wait(timeout=10)
  rid=server.rid;root='/runs/'+rid
  def post(user,path,body=None):
   view=clients[user].call('GET',root+'/view');payload=dict(body or {},expected_revision=view['revision']);response=clients[user].call('POST',root+path,payload,'smoke-'+str(len(steps)));steps.append(dict(user=user,operation=path,revision=response['revision'],request_id=response['request_id']));return response['data']
  q=post('sales','/requests',dict(order='R1',action='change',patch={'quantities':{'R1/10':6}},reason='실제 HTTP 추가 수량'))
  post('sales','/requests/'+q+'/submit');post('planner','/requests/'+q+'/analyze');post('manager','/requests/'+q+'/approve');post('operator','/advance',dict(until='2027-01-19'))
  view=clients['viewer'].call('GET',root+'/view')['data'];assert view['requests'][0]['status']=='applied';assert view['orders'][0]['qty']==6
  history=clients['viewer'].call('GET',root+'/view?asof=2027-01-18')['data'];assert history['orders'][0]['qty']==4
  audit=clients['viewer'].call('GET',root+'/audit')['data'];assert len(audit['commands'])==5;assert any(x['action']=='apply' for x in audit['domain'])
  export=clients['viewer'].call('GET',root+'/export',binary=True)
  with zipfile.ZipFile(io.BytesIO(export)) as z:
   assert z.testzip() is None;data=b''.join(z.read(n) for n in z.namelist())
  for value in list(server.passwords.values())+[c.token for c in clients.values()]:assert value.encode() not in data
  folder=ROOT/'output/validation';folder.mkdir(parents=True,exist_ok=True);(folder/'v6_http_run.zip').write_bytes(export)
  clients['viewer'].call('POST','/auth/logout',{})
  try:clients['viewer'].call('GET','/auth/me');raise AssertionError('logout not revoked')
  except PortalError as exc:assert exc.status==401
 result=dict(result='PASS',actual_http=True,portal_localhost_health=True,browser_visual_verified=False,steps=steps,applied=True,previous_day_qty=4,export_secret_scan='PASS',logout_revoked=True,elapsed=time.monotonic()-started)
 folder=ROOT/'output/validation';folder.mkdir(parents=True,exist_ok=True);(folder/'v6_http_smoke.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(result,ensure_ascii=False))
 return 0
if __name__=='__main__':sys.exit(main())
