# ABC 가구 v2 — 복수 주문·자동 생산계획·자재계획

Python 3.11 이상·SQLite·표준 라이브러리만 사용하는 제조기업 학습 프로젝트입니다. 외부 패키지, API 키, 서버가 필요 없습니다. ZIP을 풀고 **이 README가 있는 abc_furniture_v2 폴더**를 VS Code에서 여세요.

## 바로 실행

```bash
python run_v2.py --reset
python -m unittest discover -s tests -v
```

Mac에서 `python`이 없다면 `python3`, Windows에서는 설치 환경에 따라 `py -3.11`을 사용하세요. 실행은 프로젝트 폴더에서 합니다. VS Code Python 확장을 설치했다면 F5 실행 설정도 제공합니다.

기준 결과: 6주, 고객3곳·주문6건·책상24대, 계획5버전, 매출4,400,000원, 누적 순이익2,112,000원, 현금12,532,000원, 자산13,112,000원. 테스트는 기존26개+신규17개=43개입니다.

`--reset`은 지정 실행 DB를 삭제하고 초기화합니다. ZIP에는 검증된 예시 DB와 CSV가 포함되어 있습니다. 재실행·이어 실행은 `--resume`을 명시하세요. 옵션 없이 기존 DB에 실행하면 덮어쓰지 않고 오류로 종료합니다.

## 중단·재개·기존 사례

```bash
python run_v2.py --reset --until 2027-01-23
python run_v2.py --resume
python run_v2.py --resume
```

마지막 실행의 신규 이벤트는0건입니다. 날짜별 완료 체크포인트와 큐 실행상태를 사용합니다. 시나리오 변경 후에는 기존 DB를 재개할 수 없으므로 별도 DB를 사용하세요.

```bash
python run_v2.py --db output/experiment.sqlite3 --reports output/experiment_reports
```

기존 v1의 단일 주문·연간 결산도 그대로 실행할 수 있습니다.

```bash
python -m abc_furniture run --reset
```

v1 출력은 `output/simulation.sqlite3`, `output/reports/`이고 v2는 `output/multi.sqlite3`, `output/multi_reports/`입니다. 두 DB는 서로 분리합니다. 기존 v1 DB를 v2의 복수 주문 실행 DB로 변환하는 마이그레이션은 제공하지 않습니다.

편의 명령의 전체 형태는 다음과 같습니다.

```bash
python -m abc_furniture run --scenario data/multi_order.json --db output/multi.sqlite3 --reports output/multi_reports --reset
```

## 무엇이 자동인가

입력 파일에는 회사 기준정보, 고객의 주문일·제품·수량·약속 납기, 공급업체 지연 통지만 있습니다. 신규 시나리오에는 수작업으로 적은 조립·검사·포장 날짜가 없습니다. 프로그램이 능력과 자재를 함께 반영해 작업 날짜를 계산하고 발주·입고·생산·출하·결제 명령을 생성합니다.

- 납기순으로 기존 확정 예약을 존중하며 자재를 배정합니다.
- 납기에서 역산하고, 불가능하면 기존 우선순위 작업을 고정한 상태에서 가장 빠른 순방향 일정을 계산합니다.
- 작업은 일 단위·분 단위 부하로 여러 날에 나눌 수 있으며, 다음 공정은 전 공정이 끝난 다음 근무일부터 가능합니다.
- 재계획 시 이미 시작한 작업지시 전체의 남은 일정을 고정합니다. 미착수 작업만 재배치합니다.
- 이미 재고/확정발주에 연결된 예약은 유지하고, 미확정 구매제안은 재산출합니다. 예약을 다른 주문으로 자동 전용하지 않습니다.
- 고객 약속 납기는 변경하지 않습니다. 실행 가능한 계획이 늦으면 지연일수와 원인을 표시하고 계획대로 출하합니다. 실제 승인 UI는 없습니다.

## 코드와 문서

|경로|역할|
|---|---|
|abc_furniture/engine.py, accounting.py, db.py|기존 업무·재고·원가·회계 엔진과 SQLite 원장|
|abc_furniture/planner.py|읽기 전용 자동 계획 계산|
|abc_furniture/advanced.py|계획 확정·버전·예약·구매 전환·지연 명령|
|abc_furniture/advanced_db.py|계획·예약 이력·실행 큐 스키마|
|abc_furniture/live_simulation.py|당일까지의 정보만 주입하는 온라인 시계|
|abc_furniture/advanced_reports.py|v2 계획·자재·실행 보고서|
|data/scenario.json|보존된 v1 고정 일정|
|data/multi_order.json|신규 6주 복수 주문·지연 사례|
|tests/test_simulator.py|보존된 기존26개 테스트|
|tests/test_v2.py|신규17개 테스트|
|tests/generate_validation.py|전체 테스트·v1/v2 수치 비교·검증보고서 재생성|
|docs/v1/|기존 업무 문서6개와 안내 문서 원문 보존|
|docs/BUSINESS_RULES.md 등|v2 변경 사항을 덧붙인 업무 문서6개|
|docs/HAND_CALCULATIONS.md|구현과 독립적인 수작업 일정·자재·재무 검산|
|docs/PLANNING_ALGORITHM.md|휴리스틱·예약 수명주기·종료조건 상세|

읽는 순서는 `WALKTHROUGH.md → docs/HAND_CALCULATIONS.md → ARCHITECTURE.md → VALIDATION_REPORT.md`가 좋습니다.

## 보고서

모든 CSV는 Excel용 UTF-8 BOM, 금액은 정수 원, 작업은 분, 책상은 대, 자재는 개/세트입니다.

|보고서|읽을 내용|
|---|---|
|SUMMARY.md, order_fulfillment.csv|납기 준수·지연과 실적 요약|
|daily_plan.csv, plan_aggregates.csv|버전별 일·주·월 계획|
|capacity.csv, operations.csv|운영기간 내 작업장 능력·부하·실적|
|plan_vs_actual.csv|최종 계획의 월·주 실적 비교|
|version_plan_vs_actual.csv|당시 버전의 일별 계획과 현재까지 실적의 사후 비교|
|material_projection.csv|당시 알려진 공급·소요로 계산한 날짜별 예상재고|
|reservation_history.csv, reservations_current.csv|계획 당시 예약 스냅샷과 현재 소비 상태|
|plan_versions.csv, plan_changes.csv, allocation_changes.csv|버전·일정·할당 변경·원인|
|order_plan_history.csv, purchase_alerts.csv|납기별 자재/능력 원인·확정발주 변경 검토 제안|
|purchase_proposals.csv, delay_notices.csv|구매제안 전환·공급 지연 통지|
|execution_queue.csv|실행 완료·대기·교체된 명령|
|inventory_movements.csv, work_order_costs.csv|실물 이동·작업지시별 원가|
|journals.csv, monthly_trial_balance.csv, monthly_financials.csv|분개·월별 시산표·손익·재무상태|
|events.csv, document_links.csv, daily_balances.csv|거래 추적·일별 원장 잔액|

월·주·일과 계획버전은 별개의 집계 구분입니다. 모두 합산하면 중복됩니다. 최종 계획에는 이미 확정된 과거 실적이 고정되어 있으므로, 최초 계획의 납기 변화는 버전별 이력과 사후 비교에서 확인하세요. 예약 이력의 상태는 그 버전 기준일의 상태이며 최종 소비 여부는 reservations_current에 있습니다.

## 주요 한계

전역 최적해·최소 지연 보장은 없습니다. 높은 우선순위에 먼저 배치한 작업과 확정 예약을 존중하는 휴리스틱입니다. 자재비·재고 최소화나 신규 긴급 주문에 대한 예약 강제 전용은 하지 않습니다. 구매제안은 생성일에 즉시 발주하는 정책이며 JIT 발주일 최적화는 아닙니다. 탐색은 기본180달력일로 제한하고 불가능하면 거래 전체를 롤백합니다.

진행 중 작업의 예정된 남은 작업이 이미 과거인데 실적이 없으면 임의로 이동하지 않고 오류를 냅니다. 검사 hold의 재작업, 부분입출고·부분출하·반품, 운영 권한·승인, 웹/API, 확률변동, 세금은 이번 범위에서 제외했습니다. 시나리오 기간 끝에 미래 대기작업이 남는 경우 종료일 이후까지 자동 확장하지 않으므로 실행 큐와 미결항목을 확인하세요.

v1과 같은 원가·회계 학습 모형을 사용하며 실제 회계기준 전체나 동시사용 성능을 검증한 운영 ERP는 아닙니다.
