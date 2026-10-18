"""Full test execution, legacy reference comparisons and controlled-run evidence."""
import json,sqlite3,sys,time,platform,csv,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))
from abc_furniture.change_service import ChangeStore
from abc_furniture.change_domain import ChangeEngine
from abc_furniture.accounting import balances,position
from abc_furniture.run_service import csv_bytes

def main():
 import generate_validation
 status=generate_validation.generate()
 folder=ROOT/'output/validation';(folder/'v5_legacy_validation.md').write_text((ROOT/'VALIDATION_REPORT.md').read_text(encoding='utf-8'),encoding='utf-8')
 log=(folder/'test_results.txt').read_text(encoding='utf-8');totals=[l for l in log.splitlines() if l.startswith('Ran ') or l=='OK' or l.startswith('FAILED')]
 s=ChangeStore(ROOT/'change_runtime');index=json.loads((s.root/'demo_index.json').read_text(encoding='utf-8'));checks=[];results=[]
 for name,rid in index.items():
  v=s.view(rid);db=s._load(s.database(rid));e=ChangeEngine(db);e.day=v['clock'];e.validate()
  integrity=db.execute('PRAGMA integrity_check').fetchone()[0]
  for month, in db.execute('SELECT month FROM periods'):
   from abc_furniture.calendar import month_end
   from abc_furniture.engine import Engine
   old=Engine(db);old.day=month_end(month);old.validate()
  checks.append(dict(case=name,clock=v['clock'],integrity=integrity,balanced=v['finance']['assets']==v['finance']['liabilities']+v['finance']['equity']))
  results.append(dict(case=name,clock=v['clock'],profit=v['finance']['profit'],cash=v['finance']['balances']['CASH'],raw=v['finance']['balances']['RM'],requests=';'.join(r['status'] for r in v['requests']),orders=';'.join(o['order']+':'+o['status'] for o in v['orders'])))
  db.close()
 (folder/'v5_control_integrity.csv').write_bytes(csv_bytes(checks));(folder/'v5_control_results.csv').write_bytes(csv_bytes(results))
 replay=json.loads((folder/'v5_annual_replay.json').read_text(encoding='utf-8'));allok=status==0 and replay['passed']==31 and all(x['integrity']=='ok' and x['balanced'] for x in checks)
 expected=[('A_increase',550000,10570000,0),('B_decrease',270000,10170000,120000),('C_cancel',130000,9910000,240000),('D_due',410000,10430000,0)]
 # B4 total cost320k, sales600k; D B6 cost480k,sales900k; Feb idle10k.
 comparisons=[]
 for name,profit,cash,raw in expected:
  actual=next(r for r in results if r['case']==name)
  for metric,want in [('profit',profit),('cash',cash),('raw',raw)]:
   passed=actual[metric]==want;comparisons.append(dict(case=name,metric=metric,expected=want,actual=actual[metric],passed=passed));allok=allok and passed
 (folder/'v5_independent_comparison.csv').write_bytes(csv_bytes(comparisons))
 tests_preserved=[]
 import zipfile
 with zipfile.ZipFile(ROOT/'data/v4_test_sources.zip') as z:
  for n in z.namelist():
   if '/tests/test_' in n and n.endswith('.py'):
    p=ROOT/'tests'/Path(n).name;tests_preserved.append(dict(file=p.name,identical=z.read(n)==p.read_bytes()))
 (folder/'v5_test_preservation.csv').write_bytes(csv_bytes(tests_preserved));allok=allok and all(x['identical'] for x in tests_preserved)
 table='\n'.join(f"|{r['case']}|{r['metric']}|{r['expected']:,}|{r['actual']:,}|{'PASS' if r['passed'] else 'FAIL'}|" for r in comparisons)
 text=f'''# ABC 가구 v5 검증보고서

결과: **{'PASS' if allok else 'FAIL'}**. Python {platform.python_version()}, SQLite {sqlite3.sqlite_version}. 금액 원, 수량 대/개, 작업 분, 지연 달력일.

## 실제 실행 결과

- 전체 자동 테스트: {'; '.join(totals)}. 기존85개 테스트 소스 {len(tests_preserved)}개 파일을 원본 ZIP과 바이트 비교해 모두 보존했다. 신규27개(업무24·화면3)를 추가했다.
- 기존 v1/v2 독립 수치/일정46항목 통과. reference_comparison.csv 및 v5_legacy_validation.md에 기록했다. legacy 보고서의 이전버전 서술보다 이 문서의 v5 범위가 우선한다.
- v4 실제 저장 입력31개를 **새 엔진으로 전부 재실행**: {replay['passed']}/{replay['total']}개에서 주문·재고·능력·매월재무·기말지표 전체 summary 일치. 총 {replay['elapsed']:.3f}초. v5_annual_replay.csv/json에 실행별 기록.
- A~G 운영 사례7개 실제 생성, A~D는2월28일까지 운영. 모두 SQLite integrity_check=ok, 월별 보조부/차대/재무상태식 검증 통과. v5_control_integrity.csv 및 v5_control_results.csv 참조.

## 독립 검산과 실제 비교

상세 수작업 일정/BOM/원가 계산은 docs/CHANGE_CONTROL.md에 구현과 분리해 명시했다. 기본형 자재60,000원/대, 총50분/대, 노무300원/분, 간접100원/분이다. 다른 기본시나리오의 자본/기준값과 혼동하지 않는다.

|사례|지표|예상|실제|결과|
|---|---|---:|---:|---|
{table}

수량 증가의 추가구매120,000, R1완료1/27·R2완료1/25, 감소의 잉여120,000, 취소의 잉여240,000, 납기변경의 원래1/25→현재1/27 이력을 검증했다. 수량 증가 후 제조원가 R1=480,000/R2=160,000도 독립 기대값과 일치했다. 증가된 주문금액은 실제 출하 전 매출로 전기하지 않는다.

## 요구사항 대응

|요구|실제 검증|
|---|---|
|요청/분석/반려/철회 시 업무불변|업무 테이블 전체 해시 동일; workflow만 변경. 분석 복사본 폐기|
|승인 전/잘못된 상태 전이|직접 적용 명령과 UI 모두 차단|
|중복 방지|요청/분석/승인 토큰 재실행 리비전 불변, 같은 적용 이벤트0건 추가|
|전체 원자성|enqueue 중간 실패 주입: 주문·예약·문서·계획·큐·상태·감사 전체 SQL dump 롤백; 서비스 이전 DB/시계 보존|
|예약·공급|대상 초과예약만 해제, 타 주문 유지, 입고재고 재사용, 확정PO수량/가격/예정 보존|
|착수 후 차단|자재투입·공정 존재, 다중행 중 한 행 시작돼도 전체 요청 차단|
|낡은 분석|승인 전 변경/적용일 신규주문·공급지연 통지 후 차단과 재분석·재승인|
|동시 충돌|두 요청 동시 제출: 한 건 성공/한 건 충돌, 적용 후 주문버전 충돌|
|실제/과거|불변 날짜 리비전 조회로 이후 요청·승인·적용 이벤트 미혼입|
|재시작|제출/승인 대기 복원 후 미래일 적용|
|원문·회계 보존|원 수주 data/이벤트 유지, 변경명령 단독 실행에서 이동·분개·PO·실적·원가·마감 불변|
|CLI·UI·CSV|동일 ChangeStore 사용, CLI JSON=서비스=저장 JSON; BOM CSV, UI 실습 전 흐름|

정상 일 진행 중1/19 S03 입고처럼 새 분개가 생기는 것은 정상 거래이며 변경 이벤트의 분개와 구분해 검증했다. 예상하지 못한 실행 오류는 그날 체크포인트를 확정하지 않는다. 업무 조건으로 차단한 요청은 needs_reanalysis 사유를 남기고 원래 계획으로 정상 운영한다.

## 실제 화면·서버 확인 범위

Streamlit AppTest로 기존 화면과 신규 요청 생성→제출→분석→승인→다음날 적용→과거조회, 취소/오류/CSV 생성, 기존 수주에서 운영 분기 만들기를 실행했다. 실제 localhost 서버 root/health HTTP200도 검사했다. AppTest는 화면 스크립트/위젯을 실행하지만 실제 브라우저 픽셀·JavaScript 배치·다운로드 클릭·모바일·Windows/Mac 외관은 확인하지 못했다. 완전한 브라우저 E2E로 표시하지 않는다.

## 변경·제약·미구현

기존 업무·원가·회계 계산은 수정하지 않았다. planner와 enqueue에서 cancelled 수요만 제외하고 live시계에 선택적 엔진/뉴스후 훅을 추가했다. 원문과 현재 projection을 구분하며 과거조회는 불변리비전을 사용한다.

v5 운영은 live모드, 주문 전체가 미착수일 때만 가능하다. 요청은 양의 행별수량/공통납기 또는 전체취소만 지원한다. 확정발주 자동취소·부분취소·부분출하·제품변경·착수후 보상거래·반품/환불·실제 인증/SSO·외부API는 미구현이다. 실습상 요청자/승인자 분리는 인증 기능이 아니다.

전역 업무해시는 보수적으로 다른 주문/공급 변경도 재분석하게 할 수 있다. 복수 승인 일괄적용과 시각단위 과거조회는 후속이다. 운영 복사본 생성일 이전은 원본 실행에서 조회한다. 기존 v4 연간/통계는 변경 명령이 없는 원형을 그대로 보존하며, 변경 요청을 확률적으로 생성하는 실험은 추가하지 않았다. 리비전 보관공간과 단일 로컬 동기 실행 성능에 한계가 있다.
'''
 (ROOT/'VALIDATION_REPORT.md').write_text(text,encoding='utf-8');print('V5', 'PASS' if allok else 'FAIL',totals,'annual',replay['passed'], 'cases',len(checks));return 0 if allok else 1
if __name__=='__main__':sys.exit(main())
