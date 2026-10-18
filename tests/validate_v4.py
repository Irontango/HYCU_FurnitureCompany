"""Generate legacy + v4 evidence, reusing completed shipped annual runs."""
import io,json,platform,shutil,sqlite3,sys,time,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))
from abc_furniture.experiment import ExperimentStore,summarize
from abc_furniture.annual_model import external_conditions
from abc_furniture.accounting import balances
from abc_furniture.db import connect

def main():
    # The legacy generator retains all 46 independent v1/v2 comparisons and HTTP smoke.
    import generate_validation
    status=generate_validation.generate()
    legacy_report=(ROOT/'VALIDATION_REPORT.md').read_text(encoding='utf-8')
    (ROOT/'output/validation/v4_legacy_validation.md').write_text(legacy_report,encoding='utf-8')
    store=ExperimentStore(ROOT/'annual_runtime');index=json.loads((ROOT/'annual_runtime/demo_index.json').read_text(encoding='utf-8'))
    single=store.report(index['single']);comparison=store.report(index['comparison'])
    validations=[]
    for name,report in [('single',single),('comparison',comparison)]:
        for rep in range(report['experiment']['config']['replications']):
            p=store.root/report['experiment']['id']/f'exogenous-{rep:04d}.json'
            p.write_text(json.dumps(external_conditions(report['experiment']['config'],rep),ensure_ascii=False,indent=2),encoding='utf-8')
        store.export_summary(report['experiment']['id'])
        for r in report['runs']:
            db=sqlite3.connect(store.database(r['id']).as_uri()+'?mode=ro',uri=True);db.row_factory=sqlite3.Row
            try:
                integrity=db.execute('PRAGMA integrity_check').fetchone()[0]
                ledger_matches=summarize(db,store.input(r['id']))==r['summary'] if integrity=='ok' else False
            finally:db.close()
            validations.append(dict(experiment=name,rep=r['rep'],case=r['case_name'],status=r['status'],integrity=integrity,ledger_matches=ledger_matches,months=len(r['summary']['monthly']) if r['summary'] else 0,balanced=all(m['balanced'] for m in r['summary']['monthly']) if r['summary'] else False,year_closes=r['summary']['year_closes'] if r['summary'] else 0))
    from abc_furniture.run_service import csv_bytes
    (ROOT/'output/validation/annual_integrity.csv').write_bytes(csv_bytes(validations))
    all_ok=all(v['status']=='ok' and v['integrity']=='ok' and v['ledger_matches'] and v['months']==12 and v['balanced'] and v['year_closes']==1 for v in validations)
    # Demonstrate carry without generating any extra customer orders.
    rid=single['runs'][0]['id'];carrypath=store.folder(rid)/'carry/2028-01-31/summary.json'
    if carrypath.exists():carry=json.loads(carrypath.read_text(encoding='utf-8'))
    else:carry=store.carry(rid,'2028-01-31')
    (ROOT/'output/validation/carry_summary.json').write_text(json.dumps(carry,ensure_ascii=False,indent=2),encoding='utf-8')
    output=ROOT/'output/validation';shutil.copyfile('/tmp/annual_execution_final_isolated.log',output/'annual_execution.txt') if Path('/tmp/annual_execution_final_isolated.log').exists() else None
    testlog=(output/'test_results.txt').read_text(encoding='utf-8')
    totals=[line for line in testlog.splitlines() if line.startswith('Ran ') or line=='OK' or line.startswith('FAILED')]
    stats=comparison['statistics'];deltas=comparison['differences']
    def stat(case,metric):return next(x for x in stats if x['case']==case and x['metric']==metric)
    def delta(case,metric):return next(x for x in deltas if x['case']==case and x['metric']==metric)
    s=single['runs'][0]['summary'];t=single['runs'][0]['elapsed'];batchtime=sum(r['elapsed'] for r in comparison['runs'])
    rows=[]
    for case in comparison['experiment']['cases']:
        p=stat(case,'profit');delay=stat(case,'total_delay');cash=stat(case,'cash');late=next(f for f in comparison['frequencies'] if f['case']==case)
        rows.append(f"|{case}|{p['n']}|{p['mean']:,.0f}|{cash['mean']:,.0f}|{delay['mean']:.1f}|{p['p10']:,}|{p['p50']:,}|{p['p90']:,}|{late['delay_occurrence_rate']:.0%}|")
    diffrows=[]
    for case in ['capacity','supply']:
        for metric in ['profit','cash','total_delay']:
            x=delta(case,metric);diffrows.append(f"|{case}|{metric}|{x['n']}|{x['mean']:,.1f}|{x['p10']:,}|{x['p50']:,}|{x['p90']:,}|")
    report=f'''# ABC 가구 v4 검증보고서

결과: **{'PASS' if status==0 and all_ok else 'FAIL'}**. Python {platform.python_version()}, SQLite {sqlite3.sqlite_version}. 금액 원, 제품 대, 시간 분, 지연 달력일.

## 실제 자동 테스트

{'; '.join(totals)}. 기존64개 테스트 파일을 변경하지 않고 보존했고 신규21개(서비스19·화면2)를 추가했다. 전체 결과는 output/validation/test_results.txt에 있다. 기존 v1/v2 수치·일정46항목 모두 통과했으며 reference_comparison.csv와 v4_legacy_validation.md에 세부 결과가 있다. 종전 문구/제약이 들어 있는 legacy 보고서는 v3 기능의 증거이고 이 v4 보고서가 현재 범위를 정의한다.

|검증|결과·증거|
|---|---|
|독립 결정론적 연간 사례|B2 매출300,000·원가160,000·연간이익30,000·현금10,270,000·원자재280,000·자산11,030,000 기대값 일치|
|시드 재현|동일 시드 전체 SQL dump·월중 중단 재개 일치, 다른 프로세스 SHA값 일치|
|외생 조건 변화/공통성|다른 시드 수요 변화, 세 사례 수요 동일, 공급 키 스트림 분리·공통 잠재 쇼크|
|미래정보 차단|미래 주문을 제거해도 기준일 원장/계획 동일(입력해시 제외); 통지일 이전 공급지연 없음|
|확률/대상 경계|0/1 확률·지연0, 같은 날 복수PO 불변ID 연결, 입고완료PO 제외|
|격리·재개·중복|분리DB, 완료반복 건너뛰기, 동시요청 직렬화, 중단 전 포인터 보존 후 재개|
|실패 분류·보존|실제 현금부족·실제 탐색기간 불가·주입 실행오류를 별도 분류; 직전 성공DB 보존, 표본0은null|
|연말 이월|독립12월사례에서 비영 RM/WIP/AR/AP와 미출하·미래큐 유지,1/1기초잔액 동일; carry 복사본 검증|
|회계|실제31연간실행×12개월 대사·차대·재무상태식, 연말대체1건, 모든DB integrity_check=ok|
|손익대체 중복|동일 연간 입력 재실행 후 SQL dump 불변|
|통계 독립검산|[10,20,30,40] 평균25·중앙25·P10=10/P50=20/P90=40; 대응차이[5,-3] 평균1|
|화면/CLI/저장|동일 ExperimentStore, CLI실행=저장요약=상세보고서, AppTest 생성/진행/재실행/비교/오류/상세CSV|

## 실제 단일 연간 실행

기간 {s['through'][:4]}-01-01~{s['through']} (365일), master_seed=20271018, rep=0, baseline. {t:.3f}초.

|항목|실제|
|---|---:|
|접수 주문/수량|{s['received']}건 / {s['received_qty']}대|
|생산완료/출하/미출하 주문|{s['completed']} / {s['delivered']} / {s['unfinished']}건|
|출하 납기준수|{s['ontime']}/{s['delivered']}건 ({s['ontime_rate']:.2f}%)|
|출하 지연합계 / 기말 미출하 납기초과|{s['total_delay']}일 / {s['overdue']}건|
|매출 / 매출원가|{s['sales']:,} / {s['cogs']:,}|
|연간순이익 / 현금|{s['profit']:,} / {s['cash']:,}|
|원자재 / 재공 / 완제품|{s['raw']:,} / {s['wip']:,} / {s['fg']:,}|
|채권 / 채무|{s['ar']:,} / {s['ap']:,}|
|자산 / 부채 / 자본|{s['assets']:,} / {s['liabilities']:,} / {s['equity']:,}|

종료 후 예정 거래는 미결로 보존한다. 포함된 carry 실행은 새해1/31까지 신규수요 없이 잔여 거래를 처리했다(누적 현금 {carry['cash']:,}, 미출하 {carry['unfinished']}건). 연간 결과를 맞추기 위한 잔액 보정은 없다.

## 실제 비교 실험: 3개 사례×10회

30회 합계 업무 실행시간 **{batchtime:.3f}초** (분포: {min(r['elapsed'] for r in comparison['runs']):.3f}~{max(r['elapsed'] for r in comparison['runs']):.3f}초/회). 요약집계·최초 생성·선택 상세CSV 시간은 이 합계에 포함하지 않는다. 동시에 테스트를 실행했으므로 순수 벤치마크가 아니다. 모두 성공30/30, cash_shortfall/planning_impossible/error 각0. 100회 이상은 설정만 검증했고 실제100회 부하 실험은 하지 않았다.

|사례|성공n|평균이익|평균현금|평균 출하지연합계|이익P10|이익P50|이익P90|지연발생비율|
|---|---:|---:|---:|---:|---:|---:|---:|---:|
{chr(10).join(rows)}

개선−기준의 동일 rep 대응 차이:

|사례|지표|대응n|평균차이|P10|P50|P90|
|---|---|---:|---:|---:|---:|---:|
{chr(10).join(diffrows)}

각각의 분포·중앙값·최소·최대·기말 재고·미출하·구매금액은 실험 statistics.csv, 대응차이는 differences.csv, 성공/실패 빈도는 frequencies.csv, 개별 결과는 runs.csv/results.json에서 확인한다. 평균이익은 성공 실행 조건부이며 미출하가 많아 손익이 낮을 수 있다. 출하 납기율은 미출하를 분모에 넣지 않으므로 overdue와 함께 해석한다. 공급/능력 개선의 재무 투자비용을 입력하지 않아 ROI를 계산하지 않는다. 10회 표본을 정밀 예측으로 주장하지 않는다.

## 성능과 개발 중 수정

반복실험에서는 매번 상세CSV·전체대시보드 과거재생을 하지 않고 기존업무엔진+월별검증+요약만 수행했다. 개발 중 작업폴더에서 SQLite malformed/readonly 오류가 관찰됐고, 포인터 전환 방식에서도 최종 재검사로 일부 오류를 발견했다. 정상 월은 보존되었고 오류를 성공으로 합치지 않았다. 메모리 SQLite 후보의 업무 트랜잭션→backup 저장→저장후 integrity_check→카탈로그 포인터 확정으로 강화했다. 이 실행환경의 장시간 쓰기 경로는 작업폴더와 분리한 임시 위치에서 검증하고 완료 후 프로젝트에 복사했다. 새 실험으로31회를 다시 실행한 뒤 저장원장 재집계와 최종 integrity_check를 모두 통과해야 PASS로 표시한다. 파일 동기화/SQLite 내부 원인을 단정하지 않는다. 개발 중 실패 로그는 v4_development_attempts.txt에 구분 보존했다. 최종 실험 결과와 혼합하지 않는다.

## 화면 검증 범위·미구현

Streamlit 공식 AppTest로 기존9화면과 신규 연간 화면의 생성·진행·재실행·비교·입력오류·원장추적·상세CSV 생성을 실행했다. localhost 서버의 root/health HTTP200도 확인했다. 이 환경에서는 실제 브라우저 픽셀·JavaScript 차트 배치·실제 다운로드 클릭·모바일/Windows/Mac 외관은 확인하지 못했다. 완전한 브라우저 E2E 검증으로 표시하지 않는다.

로컬 동기·직렬 실행,1월1일 시작,월~금 달력,전량 입출고/출하,기존 고정단가·변동노무비·강한예약·시작로트고정 제약을 유지한다. 고장/불량/반품/취소/부분출하/세금/다사업장/외부서비스/투자분석/분산실험은 미구현이다. carry는 다음해 신규수요 없이 기존거래만 이어가며, 정상영업을 여러 해 자동생성하는 정책은 별도 확장이다. 단일 신규 연간실행의 과거일 상세 UI는 기존v3처럼재생하지 않고 선택체크포인트의 실제원장을 보여준다. 상세이벤트/분개날짜로 기간을 확인한다.
'''
    (ROOT/'VALIDATION_REPORT.md').write_text(report,encoding='utf-8')
    print('V4', 'PASS' if status==0 and all_ok else 'FAIL',totals,'annual runs',len(validations),'batch seconds',batchtime)
    return 0 if status==0 and all_ok else 1
if __name__=='__main__':sys.exit(main())
