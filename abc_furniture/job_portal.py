"""HTTP-only annual jobs UI; business/statistics stay on the server."""
import json
import pandas as pd
import streamlit as st
from .portal_client import PortalError

def render_jobs(client,user,send,error):
 st.subheader('연간 운영 · 몬테카를로 작업')
 st.caption('2초 polling · 성공 반복/전체 반복과 확정 일수/전체 일수를 구분합니다. 잠정 통계는 예측 확정값이 아닙니다.')
 operator='operator' in user['roles'];blocked=bool(st.session_state.get('api_pending'))
 try:
  if operator:
   kind=st.selectbox('실험 종류',['single','comparison'],key='job_kind');template=client.call('GET','/job-template')['data'];template['replications']=1 if kind=='single' else 10
   with st.form('job_create_form'):
    raw=st.text_area('연간 입력 JSON',json.dumps(template,ensure_ascii=False,indent=2),height=250,key='job_config_'+kind);create=st.form_submit_button('작업 등록',key='job_create',disabled=blocked)
   if create:
    try:send(client,'/jobs',dict(kind=kind,config=json.loads(raw)));st.rerun()
    except ValueError:st.error('JSON 형식을 확인하세요')
  rows=client.call('GET','/jobs')['data']
  if not rows:st.info('등록된 작업이 없습니다. 운영 담당자가 생성한 뒤 별도 worker를 실행하세요.');return
  st.dataframe(pd.DataFrame([{k:r[k] for k in ('id','kind','status','attempt','heartbeat','error')} for r in rows]),hide_index=True)
  jid=st.selectbox('작업', [r['id'] for r in rows],key='job_selected');j=client.call('GET','/jobs/'+jid)['data'];st.json({k:j[k] for k in ('status','revision','owner','heartbeat','attempt','input_hash')})
  if j.get('progress'):st.json(j['progress'])
  if operator:
   allowed={'pause':j['status'] in ('queued','running'),'resume':j['status']=='paused','cancel':j['status'] in ('queued','running','paused','pause_requested')}
   for op,label in [('pause','일시정지'),('resume','재개'),('cancel','작업 취소')]:
    if allowed[op] and st.button(label,key='job_'+op,disabled=blocked):send(client,'/jobs/'+jid+'/'+op,dict(expected_revision=j['revision']));st.rerun()
  if st.button('지금 새로 조회',key='job_refresh'):st.rerun()
  st.caption('작업 취소는 주문 취소가 아닙니다. 확정 원장과 완료 반복은 남습니다.')
  if j['kind']!='report':
   result=client.call('GET','/jobs/'+jid+'/results')['data'];st.write('잠정 결과' if result['provisional'] else '완료 결과');st.json(result['counts']);st.dataframe(pd.DataFrame(result['frequencies']),hide_index=True)
   for key,label in [('statistics','사례별 통계'),('differences','대응 반복 차이')]:
    with st.expander(label):st.dataframe(pd.DataFrame(result[key]),hide_index=True)
   observations=result['observations']
   if observations:
    metric=st.selectbox('분포 지표',sorted(set(r['metric'] for r in observations)),key='job_metric');frame=pd.DataFrame([r for r in observations if r['metric']==metric]);st.scatter_chart(frame,x='rep',y='value',color='case')
   paired=result['paired_observations']
   if paired:
    metric2=st.selectbox('차이 지표',sorted(set(r['metric'] for r in paired)),key='job_pair_metric');st.scatter_chart(pd.DataFrame([r for r in paired if r['metric']==metric2]),x='rep',y='difference',color='case')
   runs=j['runs'];st.dataframe(pd.DataFrame([{k:r[k] for k in ('id','rep','case_name','status','clock','error')} for r in runs]),hide_index=True)
   if runs:
    rid=st.selectbox('상세 반복',[r['id'] for r in runs],key='job_run');r=next(x for x in runs if x['id']==rid)
    if r['summary']:st.json(r['summary'],expanded=False)
    if r['clock'] and st.button('선택 반복 현재 상태 조회',key='job_snapshot'):
     st.session_state['job_snapshot_data']=(rid,client.call('GET','/jobs/'+jid+'/runs/'+rid)['data'])
    snapshot=st.session_state.get('job_snapshot_data')
    if snapshot and snapshot[0]==rid:
     st.caption('조회 체크포인트 '+snapshot[1]['through'])
     for key in ('orders','monthly','capacity'):st.dataframe(pd.DataFrame(snapshot[1][key]),hide_index=True)
    if r['clock']:
     if operator and st.button('상세 보고서 작업 등록',key='job_report',disabled=blocked):send(client,'/jobs/'+jid+'/reports',dict(run_id=rid));st.rerun()
     order=st.text_input('추적 주문 ID',key='job_trace_order')
     if order and st.button('주문·자재·원가·분개 조회',key='job_trace'):
      from urllib.parse import urlencode
      st.json(client.call('GET','/jobs/'+jid+'/runs/'+rid+'/trace?'+urlencode({'order':order}))['data'])
  tag=(jid,j['status'],j.get('progress',{}).get('committed_days'),j.get('artifact'))
  if j['kind']!='report' or j['artifact']:
   if st.button('선택 작업 결과 다운로드 준비',key='job_export'):
    st.session_state['job_download']=(tag,client.call('GET','/jobs/'+jid+'/download',binary=True))
   cached=st.session_state.get('job_download')
   if cached and cached[0]==tag:st.download_button('작업 결과 ZIP',cached[1],file_name='annual-job.zip',key='job_download_button')
  with st.expander('작업 감사'):st.dataframe(pd.DataFrame(client.call('GET','/jobs/'+jid+'/audit')['data']),hide_index=True)
 except PortalError as exc:error(exc)
