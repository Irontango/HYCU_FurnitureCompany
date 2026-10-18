"""Local Streamlit presentation only. All state and calculations live in services."""
import json
import os
import uuid
from pathlib import Path
from datetime import date,timedelta
import pandas as pd
import altair as alt
import streamlit as st
from abc_furniture.run_service import RunStore,csv_bytes
from abc_furniture.scenario_editor import tables,from_tables
from abc_furniture.simulation import load_scenario
from abc_furniture.planner import fingerprint

ROOT=Path(__file__).resolve().parent
TEMPLATES={'복수 주문 · 기준':'multi_order.json','조립능력 120→240분':'capacity_increase.json','공급 지연 1/27→1/21':'supply_improvement.json','단일 주문 · v1 원형':'scenario.json'}
PAGES=['운영 요약','수주·납기','생산계획·실적','자재·구매','생산·출하 이력','원가·회계','시나리오 편집','시나리오 비교','내보내기','연간·반복 실험','주문 변경·승인']


def jump(page,order=None,event=None):
    st.session_state['nav']=page
    for key in ['history_order','history_event','journal_event','finance_order_filter']:
        st.session_state.pop(key,None)
    if order:st.session_state['focus_order']=order
    if event:st.session_state['focus_event']=event


def table(records,key=None):
    if not records:st.caption('현재 기준일에 해당하는 데이터가 없습니다.');return
    st.dataframe(pd.DataFrame(records),width='stretch',hide_index=True,key=key)


def report(view,name):table(view['tables'].get(name,[]))


def money(value):return f'{value:,}원'


def overview(view):
    s=view['summary'];counts=s['counts']
    st.subheader('경영·운영 요약')
    st.caption(f"집계: {s['start']} ~ {s['asof']} · 금액 원 · 출하 완료 주문 기준 납기율")
    cols=st.columns(4)
    for col,(label,key) in zip(cols,[('매출','sales'),('매출원가','cogs'),('누적 손익','profit'),('현금','cash')]):col.metric(label,money(s[key]))
    cols=st.columns(4)
    for col,(label,value) in zip(cols,[('접수 누계',counts['received']),('생산 중',counts['in_production']),('출하·미수금',counts['shipped']),('수금 완료',counts['paid'])]):col.metric(label,f'{value}건')
    st.caption(f"대기 {counts['waiting']}건 · 완제품 출하대기 {counts['ready']}건 · 주문 상태는 중복 집계하지 않습니다(접수 누계 제외).")
    a,b,c,d=st.columns(4)
    a.metric('납기 준수율',s['ontime_rate'],delta=f"{s['ontime']}/{s['delivered']}건",delta_color='off')
    b.metric('지연 합계',f"{s['total_delay']}일")
    c.metric('재공품',money(s['wip']))
    d.metric('입고 대기 품목',f"{s['material_risk_items']}종")
    st.caption('입고 대기 품목은 미착수 작업에 예약됐지만 아직 도착하지 않은 품목입니다. 현재고 음수나 계획상 부족량을 뜻하지 않습니다.')
    st.markdown('**작업장 부하 · 운영 시작일부터 조회일까지**');table(view['centers'])
    trend=view['tables'].get('daily_balances.csv',[])
    if trend:
        df=pd.DataFrame(trend)
        for column in ['현금','재공품','완제품']:df[column]=pd.to_numeric(df[column])
        st.line_chart(df.set_index('날짜')[['현금','재공품','완제품']],height=230)
    st.info('매출·원가·회계는 기존 엔진 원장에서 조회합니다. 월중 숫자는 잠정이며 월말 간접비 정산 후 달라질 수 있습니다.')


def orders_page(view):
    st.subheader('수주·납기')
    records=[{k:v for k,v in o.items() if k!='lines'} for o in view['orders']]
    table(records)
    if not records:return
    ids=[o['order'] for o in view['orders']];focus=st.session_state.get('focus_order')
    selected=st.selectbox('추적할 주문',ids,index=ids.index(focus) if focus in ids else 0,key='order_picker')
    current=next(o for o in view['orders'] if o['order']==selected)
    st.markdown('**주문행·작업지시**');table(current['lines'])
    trace=view['traces'][selected]
    st.markdown('**관련 문서**');table([d for d in view['documents'] if d['id'] in trace['documents']])
    st.caption('공통 구매발주는 여러 주문에 공유될 수 있으며 해당 발주의 분개는 전체 금액으로 표시됩니다.')
    a,b=st.columns(2)
    a.button('관련 생산·출하 이력',on_click=jump,args=('생산·출하 이력',selected),key='to_history')
    b.button('관련 원가·분개',on_click=jump,args=('원가·회계',selected),key='to_finance')


def planning_page(view):
    st.subheader('생산계획·실적')
    versions=view['versions']
    if not versions:st.info('아직 생성된 계획이 없습니다.');return
    ids=[v['id'] for v in versions]
    version=st.selectbox('계획 버전',ids,index=len(ids)-1,key='plan_version')
    st.caption('계획의 미래 날짜는 당시 예상입니다. 실제 실적은 조회 기준일까지 발생한 거래만 표시합니다.')
    slots=[r for r in view['slots'] if r['version']==version]
    if slots:
        df=pd.DataFrame(slots);df['start']=pd.to_datetime(df['date']);df['end']=df['start']+pd.Timedelta(days=1)
        df['작업']=df['wo']+' · '+df['center']
        chart=alt.Chart(df).mark_bar(cornerRadius=2).encode(x=alt.X('start:T',title='작업일'),x2='end:T',y=alt.Y('작업:N',sort=None,title=None),color=alt.Color('center:N',title='작업장'),tooltip=['wo','center','date','minutes','frozen']).properties(height=max(220,min(750,len(df['작업'].unique())*27)))
        st.altair_chart(chart,width='stretch')
    granularity=st.radio('집계 단위',['일','주','월'],horizontal=True,key='plan_grain')
    aggregates=view['tables'].get('plan_aggregates.csv',[])
    if aggregates:table([r for r in aggregates if r['버전']==str(version) and r['구분']==granularity])
    else:table(slots)
    st.markdown('**계획 변경 · 직접 자재 영향 / 능력 파급 / 무변경**')
    table([r for r in view['tables'].get('plan_changes.csv',[]) if r['버전']==str(version)])
    if any(i<version for i in ids):
        before=st.selectbox('비교할 이전 버전',[i for i in ids if i<version],key='plan_before')
        a,b=st.columns(2)
        with a:st.caption(f'버전 {before}');table([r for r in view['slots'] if r['version']==before])
        with b:st.caption(f'버전 {version}');table(slots)
    with st.expander('실적과 일별 계획 차이'):
        actual=view['tables'].get('version_plan_vs_actual.csv',[])
        table([r for r in actual if r['계획버전']==str(version)])
        if not actual:table(view['operations'])


def material_page(view):
    st.subheader('자재·구매')
    st.markdown('**실제 재고 · 조회 기준일**');report(view,'inventory_balances.csv')
    st.markdown('**예상 재고 · 선택한 계획 시점의 정보**')
    forecast=view['tables'].get('material_projection.csv',[])
    if forecast:
        ids=sorted({int(r['버전']) for r in forecast})
        version=st.selectbox('자재 계획 버전',ids,index=len(ids)-1,key='material_version')
        filtered=[r for r in forecast if int(r['버전'])==version]
        table(filtered)
        df=pd.DataFrame(filtered);df['기말예상수량']=pd.to_numeric(df['기말예상수량'])
        chart=alt.Chart(df).mark_line(point=True).encode(x='날짜:T',y=alt.Y('기말예상수량:Q',title='예상재고 개'),color='자재:N',tooltip=['날짜','자재','기말예상수량']).properties(height=240)
        st.altair_chart(chart,width='stretch')
    else:st.caption('v1 고정 일정 사례에는 버전별 예상재고를 생성하지 않습니다. 실제 재고와 자재소요를 조회하세요.')
    for label,name in [('예약·공급 연결','reservations_current.csv'),('자재소요','mrp.csv'),('구매제안·전환 상태','purchase_proposals.csv'),('발주·입고 문서','documents.csv'),('만기·지급·수금','open_items.csv'),('입고 지연 통지','delay_notices.csv'),('확정발주 변경 검토','purchase_alerts.csv')]:
        with st.expander(label):report(view,name)


def history_page(view):
    st.subheader('생산·출하 이력')
    focus=st.session_state.get('focus_order');order_ids=[o['order'] for o in view['orders']]
    selected=st.selectbox('이력 주문',['전체']+order_ids,index=order_ids.index(focus)+1 if focus in order_ids else 0,key='history_order')
    event_ids=set(view['traces'][selected]['events']) if selected!='전체' else None
    actual=[e for e in view['events'] if event_ids is None or e['id'] in event_ids]
    st.markdown('**발생한 실제 업무 이벤트**');table([{k:v for k,v in e.items() if k!='payload'} for e in actual])
    if actual:
        ids=[e['id'] for e in actual];focus_event=st.session_state.get('focus_event')
        choice=st.selectbox('원인 이벤트',ids,index=ids.index(focus_event) if focus_event in ids else 0,key='history_event')
        row=next(e for e in actual if e['id']==choice)
        st.json(json.loads(row['payload']))
        st.button('이 이벤트의 분개 보기',on_click=jump,args=('원가·회계',None,choice),key='event_to_journal')
    with st.expander('실제 재고 이동·공정 실적'):
        report(view,'inventory_movements.csv');table(view['operations'])
    st.markdown('**실행 큐 · 예상/대기와 이미 교체된 명령**')
    st.caption('pending은 미래 실행계획, superseded는 실행 전에 교체된 계획입니다. 실제 거래로 합산하지 않습니다.')
    report(view,'execution_queue.csv')


def finance_page(view):
    st.subheader('원가·회계')
    st.markdown('**작업지시별 발생 제조원가**');report(view,'work_order_costs.csv')
    st.markdown('**월별 손익·재무상태**');table(view['financials'])
    st.caption('잠정: 조회일까지의 월중 원장. 결산: 월마감 완료. 손익은 연말 대체분개를 제외하고 계산하며 잔액은 대체 후를 반영합니다.')
    months=[r['month'] for r in view['financials']]
    if months:
        month=st.selectbox('시산표 월',months,index=len(months)-1,key='finance_month')
        table([r for r in view['trial'] if r['month']==month])
    focus=st.session_state.get('focus_order')
    only=st.checkbox('선택 주문 관련 분개만',value=focus in view['traces'],key='finance_order_filter')
    journal=view['journal']
    if only and focus in view['traces']:
        allowed=set(view['traces'][focus]['events']);journal=[j for j in journal if j['event_id'] in allowed]
        st.caption('선택 주문: '+focus+' · 공유 발주 분개는 주문별 배부액이 아닌 전체 금액입니다.')
    event_focus=st.session_state.get('focus_event')
    events=['전체']+list(dict.fromkeys(j['event_id'] for j in journal))
    choice=st.selectbox('분개 원인 이벤트',events,index=events.index(event_focus) if event_focus in events else 0,key='journal_event')
    table(journal if choice=='전체' else [j for j in journal if j['event_id']==choice])
    if choice!='전체':
        st.button('원인 문서·이벤트로 이동',on_click=jump,args=('생산·출하 이력',None,choice),key='journal_to_event')


def editor_page(store,available):
    st.subheader('시나리오 복사·편집')
    st.info('기존 실행 DB는 수정하지 않습니다. 편집본은 자동 계획 모드의 새 시나리오·새 실행으로 저장됩니다. v1 고정 일정도 원형을 유지하고 편집 복사본만 자동 계획으로 전환합니다.')
    sources={label:load_scenario(ROOT/'data'/file) for label,file in TEMPLATES.items()}
    sources.update({r['name']+' · '+r['id'][:6]:store.scenario(r['id']) for r in available})
    source_label=st.selectbox('복사할 입력',list(sources),key='editor_source')
    source=sources[source_label]
    upload=st.file_uploader('JSON 입력을 복사해 편집 (선택)',type=['json'],key='editor_upload')
    if upload:
        try:source=json.loads(upload.getvalue().decode('utf-8'))
        except Exception as exc:st.error('JSON 읽기 오류: '+str(exc));return
    try:values=tables(source)
    except Exception as exc:st.error('입력 구조 오류: '+str(exc));return
    key=fingerprint(source)[:12]
    with st.form('editor_form_'+key):
        name=st.text_input('새 시나리오·실행 이름',value='편집 실습',key='edit_name_'+key)
        st.markdown('**주문 · 같은 주문의 주문일/고객/납기는 동일하게 입력하세요**')
        order_df=st.data_editor(pd.DataFrame(values['orders']),num_rows='dynamic',width='stretch',hide_index=True,key='edit_orders_'+key)
        st.markdown('**작업장 능력 · 분/근무일**')
        capacity_df=st.data_editor(pd.DataFrame(values['capacities']),hide_index=True,width='stretch',disabled=['center'],key='edit_capacity_'+key)
        st.markdown('**초기재고·구매단가·리드타임**')
        st.caption('같은 공급업체의 자재 리드타임은 모두 같아야 합니다. 1근무일 이상입니다.')
        material_df=st.data_editor(pd.DataFrame(values['materials']),hide_index=True,width='stretch',disabled=['item','name'],key='edit_materials_'+key)
        price_df=st.data_editor(pd.DataFrame(values['prices']),hide_index=True,width='stretch',disabled=['product'],key='edit_prices_'+key)
        st.markdown('**지연 통지 · 공급업체와 발주일로 대상 1건을 식별합니다**')
        delay_df=st.data_editor(pd.DataFrame(values['delays'],columns=['id','notice_date','supplier','purchase_date','expected','reason']),num_rows='dynamic',hide_index=True,width='stretch',key='edit_delays_'+key)
        submitted=st.form_submit_button('검증 후 새 실행으로 저장',key='save_edited')
    if submitted:
        try:
            records=dict(orders=order_df.to_dict('records'),capacities=capacity_df.to_dict('records'),materials=material_df.to_dict('records'),prices=price_df.to_dict('records'),delays=delay_df.to_dict('records'))
            draft=from_tables(source,records,name)
            token='edit:'+st.session_state['session_nonce']+':'+fingerprint(draft)
            with st.spinner('격리된 임시 DB에서 입력·발주 대상·계획 가능성을 검증합니다…'):
                run=store.create(draft,name,token)
            st.session_state['_next_run']=run['id'];st.session_state['last_notice']='새 실행 저장 완료 · 기존 입력과 실행은 보존됐습니다.'
            st.rerun()
        except Exception as exc:st.error(str(exc))


def compare_page(store,available):
    st.subheader('시나리오 비교')
    st.caption('시작일·종료일이 같은 실행을 같은 조회일까지 비교합니다. 입력 차이를 함께 확인하세요. 추가 투자·인건비를 입력하지 않았으므로 ROI를 계산하지 않습니다.')
    eligible=[r for r in available if r['clock']]
    if len(eligible)<2:st.info('실행 두 개 이상을 먼저 진행하세요.');return
    by_id={r['id']:r for r in eligible}
    ids=st.multiselect('비교 실행',list(by_id),default=list(by_id)[:3],format_func=lambda i:by_id[i]['name'],key='compare_ids')
    if len(ids)<2:return
    max_day=min(by_id[i]['clock'] for i in ids);min_day=max(by_id[i]['start'] for i in ids)
    if min_day>max_day:st.error('공통 조회 기간이 없습니다.');return
    asof=st.date_input('공통 비교 기준일',value=date.fromisoformat(max_day),min_value=date.fromisoformat(min_day),max_value=date.fromisoformat(max_day),key='compare_date')
    try:
        result=store.compare(ids,asof.isoformat())
        table(result['metrics']);st.markdown('**주문별 일정**');table(result['orders']);st.markdown('**능력·부하**');table(result['capacity'])
        st.download_button('비교 지표 CSV',csv_bytes(result['metrics']),file_name='scenario_comparison.csv',mime='text/csv',key='compare_csv')
        with st.expander('비교 입력 조건 전체 확인'):
            for condition in result['conditions']:st.json(condition)
    except Exception as exc:st.error(str(exc))


def main():
    st.set_page_config(page_title='ABC 가구 · Enterprise IS Lab',page_icon='🪑',layout='wide')
    st.markdown('<style>.block-container{padding-top:1.4rem} [data-testid="stMetricValue"]{font-size:1.65rem}</style>',unsafe_allow_html=True)
    store=RunStore(os.environ.get('ABC_DATA_DIR',str(ROOT/'runtime')))
    st.session_state.setdefault('session_nonce',uuid.uuid4().hex)
    if '_next_run' in st.session_state:st.session_state['selected_run']=st.session_state.pop('_next_run')
    available=store.list_runs()
    st.sidebar.title('ABC 가구')
    st.sidebar.caption('Enterprise IS Lab · v5')
    with st.sidebar.expander('새 실행 만들기',expanded=not available):
        with st.form('create_run'):
            template=st.selectbox('기준 사례',list(TEMPLATES),key='new_template')
            name=st.text_input('실행 이름',value='새 실습',key='new_run_name')
            create=st.form_submit_button('새 실행 생성',key='create_run_submit')
        if create:
            try:
                token='create:'+st.session_state['session_nonce']+':'+fingerprint([template,name])
                run=store.create(load_scenario(ROOT/'data'/TEMPLATES[template]),name,token)
                st.session_state['selected_run']=run['id'];st.session_state['last_notice']='새 실행을 만들었습니다. 하루 진행부터 시작하세요.';st.rerun()
            except Exception as exc:st.error(str(exc))
    available=store.list_runs();info=None
    if available:
        by_id={r['id']:r for r in available}
        if st.session_state.get('selected_run') not in by_id:st.session_state['selected_run']=available[0]['id']
        identity=st.sidebar.selectbox('저장된 실행',list(by_id),format_func=lambda i:by_id[i]['name']+' · '+i[:6],key='selected_run')
        info=store.info(identity)
        st.sidebar.caption(f"상태: {info['status']} · 리비전 {info['revision']}")
        st.sidebar.write('시계: '+(info['clock'] or '미시작'))
        target=st.sidebar.date_input('진행 목표일',value=date.fromisoformat(info['clock'] or info['start']),min_value=date.fromisoformat(info['clock'] or info['start']),max_value=date.fromisoformat(info['end']),key='target_'+identity+'_'+str(info['revision']))
        for label,mode in [('하루 진행','day'),('다음 업무 사건일','next'),('목표일까지 진행','until'),('끝까지 진행','all')]:
            if st.sidebar.button(label,key='advance_'+mode,disabled=info['clock']==info['end']):
                try:
                    token=f"advance:{identity}:{info['revision']}:{mode}:{target.isoformat()}"
                    with st.spinner('기존 엔진으로 진행 중…'):
                        result=store.advance(identity,mode,target.isoformat() if mode=='until' else None,info['revision'],token)
                    st.session_state['last_notice']=f"{result['clock']}까지 진행 · 신규 이벤트 {result['events']}건";st.rerun()
                except Exception as exc:st.error(str(exc))
        if info['error']:st.sidebar.error(info['error'])
    if '_next_page' in st.session_state:st.session_state['nav']=st.session_state.pop('_next_page')
    page=st.sidebar.radio('업무 화면',PAGES,key='nav')
    st.title('ABC 가구 · '+page)
    if st.session_state.get('last_notice'):st.caption(st.session_state['last_notice'])
    if page=='주문 변경·승인':
        from abc_furniture.change_ui import render
        render(ROOT);return
    if page=='연간·반복 실험':
        from abc_furniture.annual_ui import render
        render(ROOT);return
    if page=='시나리오 편집':editor_page(store,available);return
    if page=='시나리오 비교':compare_page(store,available);return
    if not info:st.info('왼쪽에서 새 실행을 생성하세요.');return
    if page=='수주·납기' and info['clock'] and store.scenario(info['id']).get('mode')=='live':
        if st.button('변경·취소 운영 복사본 만들기',key='fork_control'):
            from abc_furniture.change_service import ChangeStore
            cs=ChangeStore(os.environ.get('ABC_CHANGE_DIR',str(ROOT/'change_runtime')))
            cid=cs.fork(store.scenario(info['id']),store.database(info['id']),origin=info['id'])
            st.session_state['control_id']=cid;st.session_state['_next_page']='주문 변경·승인';st.rerun()
    if page=='내보내기':
        st.subheader('실행 입력·DB·CSV 내보내기')
        st.download_button('시나리오 JSON',json.dumps(store.scenario(info['id']),ensure_ascii=False,indent=2),file_name='scenario.json',mime='application/json',key='export_scenario')
        st.download_button('실행 결과 ZIP',store.bundle(info['id']),file_name='abc_run_'+info['id'][:8]+'.zip',mime='application/zip',key='export_bundle')
        st.caption('현재 실행의 DB·입력·메타데이터·엔진 CSV·화면 집계 CSV를 포함합니다.');return
    if info['clock'] is None:st.info('왼쪽에서 하루 이상 진행하면 업무 데이터가 표시됩니다.');return
    asof=st.date_input('조회 기준일 (과거 조회는 실행을 변경하지 않음)',value=date.fromisoformat(info['clock']),min_value=date.fromisoformat(info['start']),max_value=date.fromisoformat(info['clock']),key='asof_'+info['id']+'_'+str(info['revision']))
    with st.spinner('조회 기준일까지의 원장·계획을 읽는 중…'):view=store.view(info['id'],asof.isoformat())
    st.caption(f"실행 시계 {info['clock']} · 조회 기준일 {asof.isoformat()} · 조회 내 최종 거래일 {view['last_transaction']}")
    {'운영 요약':overview,'수주·납기':orders_page,'생산계획·실적':planning_page,'자재·구매':material_page,'생산·출하 이력':history_page,'원가·회계':finance_page}[page](view)

if __name__=='__main__':main()
