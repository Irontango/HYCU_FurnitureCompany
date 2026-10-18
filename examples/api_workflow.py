"""Interactive HTTP example. Credentials are read privately and never printed."""
import getpass,sys,uuid
from datetime import date,timedelta
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from abc_furniture.portal_client import PortalClient,PortalError

def login(role):
 username=input(role+' 사용자명: ').strip();password=getpass.getpass('비밀번호: ')
 response=PortalClient('http://127.0.0.1:8000').call('POST','/auth/login',dict(username=username,password=password))
 return PortalClient('http://127.0.0.1:8000',response['access_token'])
def main():
 rid=input('새 demo 실행 ID: ').strip();root='/runs/'+rid;clients=[]
 try:
  sales=login('영업');clients.append(sales)
  def command(client,path,body=None):
   view=client.call('GET',root+'/view');payload=dict(body or {},expected_revision=view['revision']);result=client.call('POST',root+path,payload,uuid.uuid4().hex);print('완료',path,'revision',result['revision']);return result['data']
  q=command(sales,'/requests',dict(order='R1',action='change',patch={'quantities':{'R1/10':6}},reason='HTTP 역할별 실습'));command(sales,'/requests/'+q+'/submit')
  planner=login('계획');clients.append(planner);command(planner,'/requests/'+q+'/analyze')
  approver=login('승인');clients.append(approver);command(approver,'/requests/'+q+'/approve')
  operator=login('운영');clients.append(operator);clock=operator.call('GET',root+'/view')['clock'];command(operator,'/advance',dict(until=(date.fromisoformat(clock)+timedelta(days=1)).isoformat()))
  view=operator.call('GET',root+'/view')['data'];print('요청',q,'상태',next(r['status'] for r in view['requests'] if r['id']==q));print('감사 명령 수',len(operator.call('GET',root+'/audit')['data']['commands']))
 except PortalError as exc:print(exc.code,exc.message);return 1
 finally:
  for c in clients:
   try:c.call('POST','/auth/logout',{})
   except PortalError:pass
 return 0
if __name__=='__main__':sys.exit(main())
