"""Authenticated operations UI. Business access is HTTP-only."""
import json,os,uuid
from datetime import date,timedelta
from urllib.parse import urlencode
import pandas as pd
import streamlit as st
from abc_furniture.portal_client import PortalClient,PortalError

URL=os.environ.get('ABC_API_URL','http://127.0.0.1:8000')
def table(records):
 if records:st.dataframe(pd.DataFrame(records),hide_index=True,width='stretch')
 else:st.caption('자료 없음')
def error(exc):
 st.error(f'{exc.code}: {exc.message}')
 if exc.status==401:
  st.session_state.pop('api_token',None);st.session_state.pop('api_user',None)
  st.warning('세션이 만료됐습니다. 다시 로그인하세요. 미확인 요청은 같은 사용자로 재로그인 후 재시도할 수 있습니다.')
  if st.button('로그인 화면으로',key='api_relogin'):st.rerun()
def send(client,path,body):
 pending=dict(owner=st.session_state['api_user']['username'],path=path,body=body,key=uuid.uuid4().hex)
 st.session_state['api_pending']=pending
 return retry(client)
def retry(client):
 p=st.session_state['api_pending']
 try:result=client.call('POST',p['path'],p['body'],p['key'])
 except PortalError as exc:
  if exc.status not in (0,401,500):st.session_state.pop('api_pending',None)
  raise
 st.session_state.pop('api_pending',None);st.session_state.pop('api_export',None);st.session_state['api_notice']='처리 완료 · 리비전 '+str(result['revision']);return result

def main():
 st.set_page_config(page_title='ABC 가구 · 인증 업무 포털',layout='wide');st.title('ABC 가구 · 인증 업무 포털')
 st.caption('localhost · 단일 회사 학습용 인증 · 기존 학습 대시보드와 데이터 영역이 분리됩니다.')
 if not st.session_state.get('api_token'):
  with st.form('login',clear_on_submit=True):
   username=st.text_input('사용자명',key='login_username');password=st.text_input('비밀번호',type='password',key='login_password');submit=st.form_submit_button('로그인',key='login_submit')
  if submit:
   try:
    result=PortalClient(URL).call('POST','/auth/login',dict(username=username,password=password));st.session_state['api_token']=result['access_token'];st.session_state['api_user']=result['user']
    if st.session_state.get('api_pending',{}).get('owner',username)!=username:st.session_state.pop('api_pending',None)
    st.rerun()
   except PortalError as exc:error(exc)
  return
 client=PortalClient(URL,st.session_state['api_token'])
 try:user=client.call('GET','/auth/me');st.session_state['api_user']=user
 except PortalError as exc:error(exc);return
 roles=set(user['roles']);st.sidebar.write('사용자: '+user['username']);st.sidebar.write('역할: '+', '.join(sorted(roles)))
 if st.sidebar.button('로그아웃',key='api_logout'):
  try:client.call('POST','/auth/logout',{})
  except PortalError:pass
  for key in ('api_token','api_user','api_pending','api_export','api_notice','job_download','job_snapshot_data'):st.session_state.pop(key,None)
  st.rerun()
 if 'api_pending' in st.session_state:
  st.warning('응답을 확인하지 못한 업무 요청이 있습니다. 같은 키·입력으로 재시도하거나 조회 후 폐기하세요.')
  if st.button('같은 요청 재시도',key='api_retry'):
   try:retry(client);st.rerun()
   except PortalError as exc:error(exc)
  if st.button('미확인 요청 폐기 (업무 취소 아님)',key='api_discard'):st.session_state.pop('api_pending',None);st.rerun()
 if st.session_state.get('api_notice'):st.success(st.session_state['api_notice'])
 mode=st.sidebar.radio('업무 영역',['변경 운영','연간 작업'],key='api_mode')
 if mode=='연간 작업':
  from abc_furniture.job_portal import render_jobs
  @st.fragment(run_every=2)
  def job_panel():render_jobs(client,user,send,error)
  job_panel();return
 try:available=client.call('GET','/runs')['data']
 except PortalError as exc:error(exc);return
 if not available:st.info('관리 터미널에서 init_api.py demo 또는 import로 운영 복사본을 준비하세요.');return
 byid={r['id']:r for r in available};rid=st.selectbox('운영 실행',list(byid),format_func=lambda i:byid[i]['name']+' · '+i[:6],key='api_run')
 try:response=client.call('GET','/runs/'+rid+'/view')
 except PortalError as exc:error(exc);return
 revision=response['revision'];clock=response['clock'];v=response['data']
 if st.session_state.get('export_run')!=rid:st.session_state.pop('api_export',None)
 st.session_state['export_run']=rid
 st.caption(f'완료 시계 {clock} · 현재 상태 리비전 {revision}')
 past=st.text_input('과거 조회일 (YYYY-MM-DD, 빈칸은 현재)',value='',key='api_asof')
 if past:
  try:v=client.call('GET','/runs/'+rid+'/view?'+urlencode({'asof':past}))['data']
  except PortalError as exc:error(exc);return
 table([{k:x for k,x in o.items() if k not in ('lines','work_orders')} for o in v['orders']]);st.caption('estimated_sales는 예상 주문금액입니다. 실제 매출은 finance 원장에 표시합니다.');st.json(v['finance'],expanded=False)
 blocked=bool(st.session_state.get('api_pending'))
 if 'operator' in roles and not past:
  if st.button('하루 진행',key='api_advance',disabled=blocked):
   try:send(client,'/runs/'+rid+'/advance',dict(expected_revision=revision,until=(date.fromisoformat(clock)+timedelta(days=1)).isoformat()));st.rerun()
   except PortalError as exc:error(exc)
 if 'sales' in roles and not past:
  with st.form('api_request_form'):
   order=st.selectbox('요청 대상 주문',[o['order'] for o in v['orders']],key='api_order');action=st.selectbox('변경 종류',['change','cancel'],key='api_action');raw=st.text_area('수량/납기 JSON',value='{}',key='api_patch');reason=st.text_input('요청 사유',key='api_reason');submit=st.form_submit_button('변경 요청 생성',key='api_create',disabled=blocked)
  if submit:
   try:send(client,'/runs/'+rid+'/requests',dict(order=order,action=action,patch=json.loads(raw),reason=reason,expected_revision=revision));st.rerun()
   except ValueError:st.error('JSON 형식을 확인하세요')
   except PortalError as exc:error(exc)
 table([{k:x for k,x in r.items() if k!='analysis'} for r in v['requests']])
 if v['requests']:
  cid=st.selectbox('변경 요청',[r['id'] for r in v['requests']],key='api_request');r=next(x for x in v['requests'] if x['id']==cid)
  if r['analysis']:
   a=json.loads(r['analysis']);st.caption('분석 기준 '+a['known_through']+' · 적용 예정 '+a['effective']);table(a['order_changes'])
   with st.expander('영향 분석 전체'):st.json(a)
  if not past:
   reason=st.text_input('처리 사유',key='api_transition_reason')
   for cmd,label,role in [('submit','제출','sales'),('withdraw','철회','sales'),('analyze','영향 분석','planner'),('approve','승인','approver'),('reject','반려','approver')]:
    owner=r['requester']==user['actor'];allowed=role in roles and (cmd not in ('submit','withdraw') or owner) and (cmd!='approve' or not owner)
    if allowed and st.button(label,key='api_'+cmd,disabled=blocked):
     try:send(client,'/runs/'+rid+'/requests/'+cid+'/'+cmd,dict(expected_revision=revision,reason=reason));st.rerun()
     except PortalError as exc:error(exc)
 try:
  a=client.call('GET','/runs/'+rid+'/audit'+('?' +urlencode({'asof':past}) if past else ''))['data']
  for key,label in [('domain','업무 감사'),('commands','인증 사용자·API 명령 연결'),('access','HTTP 접근·차단 이력')]:
   with st.expander(label):table(a[key])
 except PortalError as exc:error(exc)
 for key in ('reservations','confirmed','versions','queue','events','movements','costs','journal'):
  with st.expander(key):table(v[key])
 if not past and st.button('실행 결과 내보내기 준비',key='api_export_prepare'):
  try:st.session_state['api_export']=client.call('GET','/runs/'+rid+'/export',binary=True)
  except PortalError as exc:error(exc)
 if 'api_export' in st.session_state:st.download_button('실행 결과 ZIP',st.session_state['api_export'],file_name='api_run.zip',key='api_download')
if __name__=='__main__':main()
