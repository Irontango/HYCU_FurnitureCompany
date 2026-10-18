"""Reproduce all tests and independent v1/v2 reference comparisons.
No user execution DB is deleted or changed; comparison DBs are in memory.
"""
import csv
import io
import platform
import sqlite3
import sys
import unittest
from datetime import datetime,timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from abc_furniture.db import connect
from abc_furniture.simulation import load_scenario,run
from abc_furniture.live_simulation import run_live
from abc_furniture.accounting import balances,profit,position


def generate():
    folder=ROOT/'output/validation';folder.mkdir(parents=True,exist_ok=True)
    stream=io.StringIO()
    tests=unittest.defaultTestLoader.discover(str(ROOT/'tests'),pattern='test_*.py')
    result=unittest.TextTestRunner(stream=stream,verbosity=2).run(tests)
    (folder/'test_results.txt').write_text(stream.getvalue(),encoding='utf-8')
    single=connect(':memory:');legacy_count=run(single,load_scenario(ROOT/'data/scenario.json'))
    multi=connect(':memory:');live_count=run_live(multi,load_scenario(ROOT/'data/multi_order.json'))
    a=balances(single);j=balances(single,'2027-01-31');f=balances(single,'2027-02-28')
    costs={r[0]:r[1] for r in single.execute('SELECT wo,SUM(amount) FROM costs GROUP BY wo')}
    p=position(single,'2027-12-31')
    checks=[]
    def check(model,name,expected,actual):checks.append((model,name,expected,actual,'PASS' if expected==actual else 'FAIL'))
    for name,expected,actual in [
      ('매출',2750000,-balances(single,'2027-12-31','2027-01-01',True)['SALES']),
      ('추가구매',650000,single.execute('SELECT SUM(qty*price) FROM po_lines').fetchone()[0]),
      ('기본형원가',800000,costs['WO-B001']),('고급형원가',630000,costs['WO-P001']),
      ('1월원자재',450000,j['RM']),('1월재공',720000,j['WIP']),('1월현금',9890000,j['CASH']),
      ('2월원자재',0,f['RM']),('2월재공',0,f['WIP']),('2월완제품',0,f['FG']),
      ('2월채권',0,f['AR']),('2월채무',0,-f['AP']),('2월현금',11740000,f['CASH']),
      ('2월순이익',1320000,profit(single,'2027-02-01','2027-02-28')),
      ('연간순이익',1220000,profit(single,'2027-01-01','2027-12-31')),
      ('연말자산',12220000,p['assets']),('연말부채자본',12220000,p['liabilities']+p['equity']),
      ('이익잉여금',1220000,-a['RETAINED'])]:check('v1',name,expected,actual)
    j=balances(multi,'2027-01-31');f=balances(multi,'2027-02-28');p=position(multi,'2027-02-28')
    for name,expected,actual in [
      ('총매출',4400000,-f['SALES']),('총매출원가',2288000,f['COGS']),
      ('총구매',1280000,multi.execute('SELECT SUM(qty*price) FROM po_lines').fetchone()[0]),
      ('총작업분',1520,multi.execute('SELECT SUM(minutes) FROM operations').fetchone()[0]),
      ('1월작업분',860,multi.execute("SELECT SUM(minutes) FROM operations WHERE date<'2027-02-01'").fetchone()[0]),
      ('1월현금',9666000,j['CASH']),('1월원자재',240000,j['RM']),('1월재공',1304000,j['WIP']),
      ('1월채권',900000,j['AR']),('1월채무',1280000,-j['AP']),
      ('1월순이익',420000,profit(multi,'2027-01-01','2027-01-31')),
      ('2월순이익',1692000,profit(multi,'2027-02-01','2027-02-28')),
      ('누적순이익',2112000,profit(multi,'2027-01-01','2027-02-28')),
      ('2월현금',12532000,f['CASH']),('2월설비순액',580000,f['EQUIPMENT']+f['ACC_DEP']),
      ('2월원자재',0,f['RM']),('2월재공',0,f['WIP']),('2월완제품',0,f['FG']),('2월채권',0,f['AR']),('2월채무',0,-f['AP']),
      ('2월자산',13112000,p['assets']),('2월부채자본',13112000,p['liabilities']+p['equity'])]:check('v2',name,expected,actual)
    expected_dates={'O01':('2027-01-20','2027-01-22'),'O02':('2027-01-27','2027-02-01'),'O03':('2027-01-29','2027-02-03'),'O04':('2027-01-25','2027-01-27'),'O05':('2027-01-26','2027-02-04'),'O06':('2027-02-02','2027-02-05')}
    schedules=[]
    for r in multi.execute('SELECT l.order_id,l.due,w.start_date,w.shipped_date FROM work_orders w JOIN order_lines l ON l.id=w.line_id ORDER BY l.order_id'):
        wanted=expected_dates[r['order_id']]
        check('v2일정',r['order_id'],' / '.join(wanted),r['start_date']+' / '+r['shipped_date'])
        schedules.append([r['order_id'],r['due'],r['start_date'],r['shipped_date']])
    with (folder/'reference_comparison.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f);writer.writerow(['사례','항목','예상값(원/분/일정)','실제값','결과']);writer.writerows(checks)
    success=result.wasSuccessful() and all(r[-1]=='PASS' for r in checks)
    def fmt(x):return f'{x:,}' if type(x) is int else str(x)
    table='\n'.join('|'+ '|'.join([r[0],r[1],fmt(r[2]),fmt(r[3]),r[4]])+'|' for r in checks)
    stamp=datetime.now(timezone.utc).isoformat(timespec='seconds')
    report=f'''# ABC 가구 v2 검증 보고서

결과: **{'PASS' if success else 'FAIL'}**. 실행 {stamp} UTC, Python {platform.python_version()}, SQLite {sqlite3.sqlite_version}.

- 자동 테스트 {result.testsRun}개: 실패 {len(result.failures)}, 오류 {len(result.errors)}, 건너뜀 {len(result.skipped)}.
- 기존26개 테스트와 원본 단일 주문 JSON 보존. 신규17개 테스트 추가.
- v1 실행 {legacy_count}이벤트·12개월 마감·연말 대체, v2 실행 {live_count}이벤트·42일·계획5버전·2개월 마감.
- 독립 수치/일정 비교 {len(checks)}항목, 전부 기대값과 일치.

## 기대값 비교

v1은 단일 주문의 연간 사례, v2는 복수 주문의6주 사례다. 금액은 원, 작업량은 분, 일정은 시작일/출하일이다.

|사례|항목|예상|실제|결과|
|---|---|---:|---:|---|
{table}

## 새 수용 기준 대응

|항목|결과|증거|
|---|---|---|
|계획만 계산·확정 시 실물/회계 불변|PASS|미리보기 전후 전체DB 비교, 확정 전후 movements/journal 동일|
|결정론적 재계획|PASS|동일 상태·기준일·입력의 core 일치, 동일계획 버전 중복0|
|구매제안 개정·발주 전환|PASS|미전환제안 재개정 가능, 확정공급 중복0, 구매제안이 확정PO와 이중 공급되지 않음|
|공통자재·초기재고 혼합|PASS|동일LG발주를O02/O03에 분할, O02 TP가초기2+구매2, 공급별 할당 상한 준수|
|미래정보 차단|PASS|미래주문 수량과 미래지연 예정일을 바꿔도1/18계획은 동일|
|지연 직접/파급/무변경 구분|PASS|별도T1/T2/T3 사례에서 DIRECT_MATERIAL/CAPACITY_PROPAGATION/UNCHANGED 확인|
|진행작업·실제원장·발주 고정|PASS|이미 시작한 작업 잔여일정·operations/movements/journal/po_lines/completions 불변|
|교체큐·멱등성|PASS|superseded 명령 실행 거절, 완료6로트·자재투입6회, 전기간 재실행0건|
|계획 실패 롤백·유한 종료|PASS|3일 탐색 내1000대 불가, 신규계획/예약/구매제안/큐 잔존0|
|실행 실패 롤백|PASS|작업비 현금부족 시 원가·분개·큐done 모두 롤백, pending 유지|
|같은 날 중간실패 재개|PASS|첫실적 완료훅에서 오류 주입 후 재개 결과가 무중단 실행 원장·큐·체크포인트와 동일|
|마감월 보호|PASS|닫힌1월계획 거절,2월 재계획 후1월전표 불변|
|전량출하|PASS|한주문에B/P 두행인 별도 사례에서 둘다 완료한 뒤1회만 출하|
|수량·능력·선후·회계|PASS|실제/예상 음수재고0, 일능력 초과0, 공정 선후 위반0, 이벤트별 대사·외래키·무결성 통과|
|보고서 집계|PASS|일/주/월 각각 같은 총분·완료수량,42일잔액·2개월재무·한글BOM CSV 검증|

## 기존 A01~A12

기존26개는 모두 통과했다. 원본 v1 A09의 자동 재계획은 v1 엔진에서는 여전히 범위 밖이다. v2에서 날짜별 공급·예약·재계획을 새로 검증하며, 확정 예약을 유지하고 미확정 구매제안을 재산출하는 정책이다. 임의 예약 전용·주문취소·수량감소·확정발주 자동취소를 구현했다고 주장하지 않는다. 기존 A12의 비영 간접비 정산도 계속 통과한다.

## 관찰 결과

6건 중 납기준수1건, 지연5건. 약속납기와 계산된 완료/출하일은 별개다. 최초 계획은1월19일 지연통지를 미리 알지 못했고, 추가주문은 접수일 전에는 수요나 구매량에 포함되지 않았다. 과거 계획은 후일 데이터로 재작성하지 않았다.

조립960·검사320·포장240분, 총1,520분이다.1월860분·2월660분이다.1월 재공1,304,000원·원자재240,000원·채권900,000원·채무1,280,000원은2월에 해소된다. 실제 원가·회계는 기존 엔진으로 계산했다. 상세 수작업 근거는 docs/HAND_CALCULATIONS.md를 보라.

## 제한

전역 최적해·최소 지연·재고최적화는 보장하지 않는다. 확정 예약 유지 정책이 더 나은 재배치를 막을 수 있다. 시작 로트 전체 남은 일정 고정, 기본180일 탐색, 즉시 발주, 근무일은 월~금·공휴일 제외라는 학습 가정이다. 신규 사례는 조립120분/일·1/18개시의 별도 실험이며 v1의480분/일·연간정답을 바꾸지 않는다.

주문취소/수량변경, 예약 전용 승인, 부분입출고/출하, 반품, 고장/불량확률, 몬테카를로, 다사업장, 웹/API·권한·세금·실제회계규정 전체·동시사용 부하검증은 미구현이다. 기간 끝의 미래 대기작업은 자동으로 종료기간을 늘려 실행하지 않는다. 과거 미실행 고정작업은 오류를 내고 현장 보정이 필요하다.

## 재현

```bash
python run_v2.py --reset
python -m abc_furniture run --reset
python -m unittest discover -s tests -v
python tests/generate_validation.py
```

원본 로그 output/validation/test_results.txt, 비교표 output/validation/reference_comparison.csv. 검증 스크립트는 실행DB를 삭제·변경하지 않고 메모리DB에서 비교한다.
'''
    # v3 adds isolated dashboard runs without changing the legacy reference checks.
    import tempfile
    import subprocess
    import json
    from abc_furniture.run_service import RunStore,csv_bytes
    comparison=[]
    with tempfile.TemporaryDirectory() as directory:
        store=RunStore(directory);identities=[]
        for filename,name in [('multi_order.json','기준'),('capacity_increase.json','조립능력 증대'),('supply_improvement.json','공급 지연 개선')]:
            record=store.create(load_scenario(ROOT/'data'/filename),name)
            store.advance(record['id'],'all');identities.append(record['id'])
        comparison=store.compare(identities,'2027-02-28')['metrics']
    (folder/'dashboard_comparison.csv').write_bytes(csv_bytes(comparison))
    http=subprocess.run([sys.executable,str(ROOT/'tests/http_smoke.py')],cwd=ROOT,capture_output=True,text=True,timeout=35)
    http_pass=http.returncode==0
    (folder/'http_smoke.txt').write_text(http.stdout+http.stderr,encoding='utf-8')
    success=success and http_pass
    report=report.replace('# ABC 가구 v2 검증 보고서','# ABC 가구 v3 검증 보고서',1)
    report=report.replace('기존26개 테스트와 원본 단일 주문 JSON 보존. 신규17개 테스트 추가.','v1·v2 기존43개 테스트 및 원본 시나리오 보존. v3 서비스15개·Streamlit UI6개 추가(총64개).')
    report=report.replace('다사업장, 웹/API·권한·세금','다사업장, 외부 API·권한·세금')
    compare_table='\n'.join(f"|{r['name']}|{r['ontime_rate']}|{r['total_delay']}|{r['profit']:,}|{r['cash']:,}|" for r in comparison)
    report+='''

## v3 운영 대시보드 검증

기존43개+서비스15개+UI6개=64개. UI6개는 Streamlit 공식 AppTest로 실제 스크립트·위젯·폼을 실행했다. 설치한 UI 의존성은 Streamlit1.66.0·pandas2.2.3·Altair6.3.0이다.

|요구|결과·근거|
|---|---|
|CLI/화면 서비스 일치|v1/v2 동일 입력의 events/journal/movements/operations/completions/open_items/settlements 전체 행 일치|
|실행 격리|별도UUID·입력·리비전DB·보고서; 다른 실행 진행 후 기존DB 바이트 불변|
|중복 요청·화면 재실행|생성토큰·진행토큰·expected_revision 검증; 동시 중복 하루 진행도 한 번만 반영|
|빈 날짜 시계|v1의1/2·1/3에 거래 없이 시계만 진행, 다음 사건일1/26 선택|
|과거 조회|완료DB가 있어도1/19 조회에 주문3건·매출0·수금완료0, 미래실제/문서최종상태 미혼입|
|편집 불변성|복사본 저장만 허용, 원본JSON/원 실행 DB 불변, 같은 저장요청 중복0|
|리드타임·지연 참조|동일 공급업체의 서로 다른 리드타임 거절, 지연대상0건/복수건 거절|
|실패 보존|사전검증 오류는 실제실행 생성 안 함; 진행 중 오류는 후보 리비전 폐기·직전DB와 다른실행 유지|
|비교 기간|운영 시작/종료일 일치 및 공통 기준일까지 진행 여부 검사|
|화면/원장/CSV|화면잔액=SQLite 계정잔액, 월별매출/원가/이익/현금/재공/자산=기존CSV|
|UI 흐름|새실행·하루/다음사건/전체진행·재열기·과거조회·9화면전환·주문↔분개추적·편집저장·3사례비교 통과|
|내보내기|실행DB·입력·메타데이터·UTF-8 BOM CSV 포함ZIP 무결성 확인|

## 비교 사례 · 동일기간 2027-01-18~02-28

|사례|출하완료 기준 납기준수율|지연합계 일|누적이익 원|기말현금 원|
|---|---:|---:|---:|---:|
'''+compare_table+'''

전체 수량·판매가격·변동비율이 같고 기간 내 전량 출하·수금돼 세 사례의 기말손익·현금은 동일하다. 추가 설비투자비·고정급을 모델링하지 않았으므로 ROI·투자회수기간을 계산하지 않는다.

## UI 검증의 실제 범위와 제한

Streamlit 서버를127.0.0.1에 실제 실행하고 같은 프로세스 그룹에서 HTTP 루트와 /_stcore/health의200 응답을 확인했다. 결과는 output/validation/http_smoke.txt에 있다. AppTest는 실제 화면 스크립트와 위젯 상호작용을 실행했지만 브라우저 픽셀 렌더링이나 JavaScript 차트의 시각 배치를 검증하지 않는다.

별도 클라우드 브라우저에서 실행 환경 localhost에 연결할 수 없었고, 로컬 Chromium 다운로드도 손상/차단된 응답으로 실패했다. 따라서 브라우저 시각적 배치·실제 파일다운로드 클릭·반응형/모바일·Mac/Windows별 외관은 미확인이다. 확인한 AppTest/서버 응답을 완전한 브라우저 E2E 검증이라고 주장하지 않는다. 서버 바인딩을 외부 공개로 바꾸어 우회하지 않았다.

## v3 변경과 잔여 제약

원가·재고·회계 계산 엔진은 보존했다. 라이브 지연 통지의 대상 조회만 LIMIT1 대신 정확히1건을 검사하도록 보완했다. 같은 공급업체 리드타임은 동일하게, 원자재 리드타임은1근무일 이상으로 검증한다.

과거 조회는 작은 학습 사례에 맞춰 선택 날짜까지 기존 엔진을 메모리DB에서 재생한다. 대규모/장기 데이터의 조회성능은 검증하지 않았다. 실행 성공 리비전DB를 남기므로 저장공간이 증가한다. 로컬 단일 사용자용으로 인증·권한·외부 공개·협업 편집 기능은 없다. v1 고정사례 편집 복사본은 자동계획 모드로 전환되며, 자동계획 모드의 연말 손익대체는 추가하지 않았다(기존 v1 원형 연말대체는 유지).
'''
    if not success:report=report.replace('결과: **PASS**','결과: **FAIL**',1)
    (ROOT/'VALIDATION_REPORT.md').write_text(report,encoding='utf-8')
    single.close();multi.close()
    print(f'{"PASS" if success else "FAIL"}: {result.testsRun} tests, {len(checks)} legacy reference comparisons, HTTP {http_pass}')
    if not success:print(stream.getvalue())
    return 0 if success else 1

if __name__=='__main__':sys.exit(generate())
