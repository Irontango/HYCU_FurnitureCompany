"""Approval workflow presentation; all business computations live in services."""
import json,os
from datetime import date
import pandas as pd
import streamlit as st
from .change_service import ChangeStore
from .planner import fingerprint

def table(records):
 if records:st.dataframe(pd.DataFrame(records),hide_index=True,width='stretch')
 else:st.caption('해당 자료 없음')

def render(root):
 store=ChangeStore(os.environ.get('ABC_CHANGE_DIR',str(root/'change_runtime')))
 st.subheader('주문 변경·취소 · 승인 · 감사 추적')
 st.caption('로컬 실습용 사용자 표시이며 보안 인증 기능이 아닙니다. 실제 적용은 다음 근무일의 업무 이벤트입니다.')
 with st.expander('새 변경 운영 실습',expanded=not store.list()):
  if st.button('독립 검증 사례 생성',key='change_demo_create'):
   rid=store.create(json.loads((root/'data/change_scenario.json').read_text(encoding='utf-8')),'2027-01-18');st.session_state['control_id']=rid
 available=store.list()
 if not available:st.info('사례를 생성하거나 기존 수주 화면에서 운영 복사본을 만드세요.');return
 byid={r['id']:r for r in available}
 if st.session_state.get('control_id') not in byid:st.session_state['control_id']=available[-1]['id']
 rid=st.selectbox('변경 운영 실행',list(byid),format_func=lambda i:byid[i]['name']+' · '+i[:6],key='control_id')
 info=store.info(rid);scenario=store.scenario(rid)
 st.write('시뮬레이션 시계: '+info['clock'])
 target=st.date_input('운영 진행 목표일',value=date.fromisoformat(info['clock']),min_value=date.fromisoformat(info['clock']),max_value=date.fromisoformat(scenario['end']),key='change_target_'+rid)
 if st.button('변경 운영 진행',key='change_advance'):
  try:store.advance(rid,target.isoformat());st.rerun()
  except Exception as exc:st.error(str(exc))
 # Past read selects a whole immutable revision, never a final-state date filter.
 with store.catalog() as db:first=db.execute('SELECT MIN(clock) FROM controlled_revisions WHERE run_id=?',(rid,)).fetchone()[0]
 asof=st.date_input('변경 운영 조회일',value=date.fromisoformat(info['clock']),min_value=date.fromisoformat(first),max_value=date.fromisoformat(info['clock']),key='change_asof_'+rid+'_'+str(info['revision']))
 v=store.view(rid,asof.isoformat());past=asof.isoformat()!=info['clock']
 table([{k:x for k,x in o.items() if k not in ('lines','work_orders')} for o in v['orders']])
 st.caption('estimated_sales는 변경 후 예상 주문금액이며 인식 매출이 아닙니다. 취소 주문은 납기율 대상에서 제외합니다.')
 st.json(v['finance'],expanded=False)
 orderids=[o['order'] for o in v['orders']]
 order=st.selectbox('변경 요청 대상 주문',orderids,key='change_order_'+rid)
 current=next(o for o in v['orders'] if o['order']==order);table(current['lines']);table(current['work_orders'])
 if not past:
  with st.form('change_request_form'):
   actor=st.text_input('요청자',value='sales',key='change_actor')
   action=st.selectbox('요청 종류',['change','cancel'],key='change_action')
   patch=st.text_area('변경 JSON (행별 수량/납기, 취소는 {})',value=json.dumps({'quantities':{l['id']:l['qty'] for l in current['lines']}},ensure_ascii=False),key='change_patch_'+rid+'_'+order)
   reason=st.text_input('요청 사유',value='',key='change_reason')
   create=st.form_submit_button('변경 요청 생성',key='change_request_submit')
  if create:
   try:
    payload=json.loads(patch);token='ui-request:'+st.session_state['session_nonce']+':'+fingerprint([rid,order,action,payload,actor,reason])
    identity=store.request(rid,order,action,payload,reason,actor,token);st.success('요청 저장: '+identity);st.rerun()
   except Exception as exc:st.error(str(exc))
 st.markdown('**요청 목록 · 제출/승인 전 실제 변경 없음**')
 table([{k:x for k,x in r.items() if k!='analysis'} for r in v['requests']])
 if v['requests']:
  req=st.selectbox('처리할 변경 요청',[r['id'] for r in v['requests']],key='change_request_picker_'+rid);r=next(r for r in v['requests'] if r['id']==req)
  if r['analysis']:
   a=json.loads(r['analysis']);st.caption('분석 기준일 '+a['known_through']+' · 적용 예정일 '+a['effective']+' · 현재까지 알려진 정보로 계산');st.markdown('**영향 분석: 현재 알려진 정보로 계산한 예상**');table(a['order_changes'])
   for key,label in [('capacity','작업장 부하'),('materials','자재 소요/부족'),('reservations','예약 연결'),('purchases','미확정 구매제안'),('confirmed','확정 공급과 잉여')]:
    with st.expander(label+' 전후'):
     st.write('변경 전');table(a['before'][key]);st.write('변경 후 예상');table(a['after'][key])
  if not past:
   user=st.text_input('처리자 / 승인자',value='manager',key='change_reviewer');reason=st.text_input('처리 사유',value='',key='change_review_reason')
   for cmd,label in [('submit','제출'),('analyze','영향 분석'),('approve','승인'),('reject','반려'),('withdraw','철회')]:
    if st.button(label,key='change_'+cmd):
     try:
      token='ui-op:'+st.session_state['session_nonce']+':'+fingerprint([rid,req,cmd,user,reason,r['status'],r['analysis_hash']])
      if cmd=='analyze':store.analyze(rid,req,user,token)
      else:store.transition(rid,req,cmd,user,reason,token)
      st.rerun()
     except Exception as exc:st.error(str(exc))
  st.markdown('**요청 → 승인 → 적용 → 계획 버전 추적**');table([x for x in v['audit'] if x['request_id']==req])
  if r['applied_event']:
   table([x for x in v['versions'] if x['id']==r['plan_version']]);table([x for x in v['events'] if x['id']==r['applied_event']]);table([x for x in v['documents'] if x['id'] in (req,r['order_id'])])
 st.markdown('**현재 실제 문서·예약·구매·분개**')
 for key in ('reservations','confirmed','versions','queue','events','movements','costs','journal'):
  with st.expander(key):table(v[key])
 if not past:
  if st.button('변경 보고서 CSV 생성',key='change_export'):
   store.export(rid);st.success('실행 reports 폴더에 저장했습니다.')
  if st.button('변경 실행 ZIP 준비',key='change_bundle'):
   st.session_state['change_zip']=store.bundle(rid)
  if 'change_zip' in st.session_state:st.download_button('변경 실행 ZIP 다운로드',st.session_state['change_zip'],file_name='controlled_run.zip',key='change_download')
