"""Interactive HTTP job example. Start the separate worker first."""
import getpass,json,sys,time,uuid
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from abc_furniture.portal_client import PortalClient,PortalError

def main():
 base='http://127.0.0.1:8000';username=input('운영 사용자명: ');password=getpass.getpass('비밀번호: ');client=PortalClient(base);session=client.call('POST','/auth/login',dict(username=username,password=password));client=PortalClient(base,session['access_token'])
 try:
  config=client.call('GET','/job-template')['data'];config.update(replications=1,end='2027-02-05');jid=client.call('POST','/jobs',dict(kind='single',config=config),uuid.uuid4().hex)['job_id'];print('작업',jid)
  def info():return client.call('GET','/jobs/'+jid)['data']
  def control(cmd):return client.call('POST','/jobs/'+jid+'/'+cmd,dict(expected_revision=info()['revision']),uuid.uuid4().hex)
  choice=input('대기 상태에서 일시정지·재개를 실습할까요? [y/N]: ')
  if choice.lower()=='y':
   j=info()
   if j['status'] in ('queued','running'):
    control('pause')
    while info()['status']=='pause_requested':time.sleep(.2)
    print('상태',info()['status']);input('Enter로 재개: ')
    if info()['status']=='paused':control('resume')
  while True:
   j=info();print(j['status'],j['progress'])
   if j['status'] in ('completed','failed','cancelled'):break
   time.sleep(2)
  output=Path('job-result.zip');output.write_bytes(client.call('GET','/jobs/'+jid+'/download',binary=True));print('결과',output.resolve())
 except PortalError as exc:print(exc.code,exc.message);return 1
 finally:
  try:client.call('POST','/auth/logout',{})
  except PortalError:pass
 return 0
if __name__=='__main__':sys.exit(main())
