"""Annual/Monte Carlo presentation. All calculations live in ExperimentStore."""
import json
import os
from datetime import date
from pathlib import Path
import pandas as pd
import altair as alt
import streamlit as st
from .experiment import ExperimentStore
from .annual_model import CASES
from .planner import fingerprint
from .run_service import csv_bytes

def render(root):
    store=ExperimentStore(os.environ.get('ABC_ANNUAL_DIR',str(root/'annual_runtime')))
    st.subheader('연간 자동 운영 · 몬테카를로')
    st.caption('학습용 가정 · 월별 체크포인트 · 성공 반복 조건부 통계 · 실패는 별도 집계 · 투자비 가정 없음')
    default=json.loads((root/'data/annual_config.json').read_text(encoding='utf-8'))
    with st.expander('수요·공급 변동 설정과 새 실험',expanded=not store.list()):
        with st.form('annual_create'):
            kind=st.selectbox('실행 종류',['단일 연간 실행','3개 사례 반복 비교'],key='annual_kind')
            seed=st.number_input('master_seed',value=default['master_seed'],step=1,key='annual_seed')
            reps=st.number_input('반복 횟수 (단일은 1회)',min_value=1,max_value=10000,value=10,key='annual_reps')
            start=st.date_input('운영 시작 (1월1일)',value=date.fromisoformat(default['start']),key='annual_start')
            end=st.date_input('운영 종료',value=date.fromisoformat(default['end']),key='annual_end')
            raw=st.text_area('분포·공급 확률·비교 조건 JSON',json.dumps(default,ensure_ascii=False,indent=2),height=250,key='annual_config')
            create=st.form_submit_button('연간 실험 생성',key='annual_create_submit')
        if create:
            try:
                c=json.loads(raw);c.update(master_seed=int(seed),replications=1 if kind=='단일 연간 실행' else int(reps),start=start.isoformat(),end=end.isoformat())
                cases=('baseline',) if kind=='단일 연간 실행' else CASES
                identity=store.create(c,cases,'ui:'+st.session_state['session_nonce']+':'+fingerprint([c,cases]))
                st.session_state['annual_selected']=identity;st.success('별도 DB·입력으로 저장했습니다.')
            except Exception as exc:st.error(str(exc))
    available=store.list()
    if not available:st.info('연간 실험을 먼저 생성하세요.');return
    byid={e['id']:e for e in available}
    if st.session_state.get('annual_selected') not in byid:st.session_state['annual_selected']=available[-1]['id']
    identity=st.selectbox('저장된 연간 실험',list(byid),key='annual_selected',format_func=lambda i:i[:8]+' · '+byid[i]['created'])
    experiment=store.get(identity);c=experiment['config']
    with st.expander('불변 입력 · 난수 시드 · 비교 조건'):st.json(experiment)
    runs=store.runs(identity)
    table=[dict(id=r['id'],rep=r['rep'],case=r['case_name'],status=r['status'],clock=r['clock'],elapsed=round(r['elapsed'],3),error=r['error']) for r in runs]
    st.dataframe(pd.DataFrame(table),hide_index=True,width='stretch')
    finished=sum(r['status']=='ok' for r in runs);st.progress(finished/len(runs),text=f'성공 완료 {finished}/{len(runs)} · 오류 반복은 아래 상태표에 보존')
    a,b,d=st.columns(3)
    target=a.date_input('진행 목표일',value=date.fromisoformat(c['end']),min_value=date.fromisoformat(c['start']),max_value=date.fromisoformat(c['end']),key='annual_target_'+identity)
    chunk=b.number_input('이번에 진행할 반복 수',min_value=1,max_value=len(runs),value=1,key='annual_chunk_'+identity)
    retry=d.checkbox('실패 반복 재시도',value=False,key='annual_retry_'+identity)
    if st.button('진행 / 재개',key='annual_progress'):
        try:
            with st.spinner('공통 서비스로 운영 중 · 완료 월/반복을 보존합니다…'):store.progress(identity,int(chunk),target.isoformat(),retry)
            st.session_state.pop('annual_bundle_'+identity,None);st.rerun()
        except Exception as exc:st.error(str(exc))
    report=store.report(identity)
    st.markdown('**성공·실패와 발생 비율**');st.dataframe(pd.DataFrame(report['frequencies']),hide_index=True,width='stretch')
    st.caption('현금 부족 비율: 종료 판정 반복 중 현금부족 중단 비율. 지연 발생 비율: 성공 반복 중 출하 지연 또는 기말 미출하 납기초과가 한 건 이상인 비율. pending/paused는 실패가 아닙니다.')
    metric=st.selectbox('분포 지표',['profit','cash','total_delay','overdue','unfinished','ontime_rate','wip','ar','ap'],key='annual_metric')
    statistics=[r for r in report['statistics'] if r['metric']==metric];diff=[r for r in report['differences'] if r['metric']==metric]
    st.dataframe(pd.DataFrame(statistics),hide_index=True,width='stretch');st.markdown('**대응 반복 차이: 개선 사례 − 기준 사례**');st.dataframe(pd.DataFrame(diff),hide_index=True,width='stretch')
    points=[r for r in report['observations'] if r['metric']==metric]
    if points:
        st.altair_chart(alt.Chart(pd.DataFrame(points)).mark_circle(size=65).encode(x=alt.X('case:N',title='사례'),y=alt.Y('value:Q',title=metric),tooltip=['case','rep','value']),width='stretch')
        paired=[r for r in report['paired_observations'] if r['metric']==metric]
        if paired:st.altair_chart(alt.Chart(pd.DataFrame(paired)).mark_bar().encode(x=alt.X('difference:Q',bin=True,title='개선 − 기준'),y='count()',color='case:N'),width='stretch')
    st.caption('금액 원, 지연 달력일, 수량 대, 부하 분. 납기율은 출하 주문 중 준수 주문 비율(%); 미출하 주문은 기말 미완료·납기초과로 별도 집계. 평균/중앙값은 소수일 수 있고 분위수는 최근접 순위. 10회는 탐색용 표본입니다.')
    eligible=[r for r in runs if r['summary']]
    if eligible:
        lookup={r['id']:r for r in eligible};rid=st.selectbox('상세 추적할 반복',list(lookup),format_func=lambda i:f"{lookup[i]['case_name']} / {lookup[i]['rep']} / {lookup[i]['clock']}",key='annual_detail_'+identity)
        summary=lookup[rid]['summary']
        st.json({k:v for k,v in summary.items() if k not in ('orders','monthly','capacity')},expanded=False)
        st.markdown('**월별 결산과 재무상태**');st.dataframe(pd.DataFrame(summary['monthly']),hide_index=True,width='stretch')
        st.markdown('**주문·납기·미완료**');st.dataframe(pd.DataFrame(summary['orders']),hide_index=True,width='stretch')
        st.markdown('**작업장 능력·부하**');st.dataframe(pd.DataFrame(summary['capacity']),hide_index=True,width='stretch')
        if summary['orders']:
            order=st.selectbox('원장 추적 주문',[o['order'] for o in summary['orders']],key='annual_order_'+rid)
            detail=store.trace(rid,order)
            for label,key in [('연결 문서','documents'),('원인 이벤트','events'),('제조원가','costs'),('분개','journal')]:
                with st.expander(label):st.dataframe(pd.DataFrame(detail[key]),hide_index=True,width='stretch')
        if st.button('선택 반복 상세 CSV 생성',key='annual_details'):
            with st.spinner('선택한 반복만 기존 엔진 보고서 생성…'):store.details(rid)
            st.success('반복 폴더의 reports에 저장했습니다.')
    st.download_button('설정·시드·결과 JSON',json.dumps(report,ensure_ascii=False,indent=2),file_name='annual_results.json',mime='application/json',key='annual_json')
    st.download_button('통계 CSV',csv_bytes(report['statistics']),file_name='annual_statistics.csv',mime='text/csv',key='annual_csv')
    if st.button('실험 DB·입력·결과 ZIP 준비',key='annual_bundle_prepare'):st.session_state['annual_bundle_'+identity]=store.bundle(identity)
    if 'annual_bundle_'+identity in st.session_state:st.download_button('실험 ZIP 다운로드',st.session_state['annual_bundle_'+identity],file_name='annual_experiment.zip',mime='application/zip',key='annual_zip')
