# ABC 가구 — 1단계 ERP·MES 시뮬레이터

책상 2종을 만드는 가상기업의 주문 한 건을 자재계획·구매·생산·출하·회계까지 연결하는 학습 프로젝트입니다. Python 3.11 이상과 표준 라이브러리만 사용합니다. 외부 패키지·서버·API 키는 필요 없습니다.

## 가장 빠른 실행
ZIP을 풀고 **이 README가 있는 abc_furniture_sim 폴더**를 VS Code의 Open Folder로 여세요. 터미널 작업 경로도 이 폴더여야 합니다.

```bash
python -m abc_furniture run --reset
python -m unittest discover -s tests -v
```

Mac에서 `python` 명령이 없다면 `python3`로 바꾸세요. Windows에서는 설치 환경에 따라 `py -3.11`을 사용할 수 있습니다. 외부 의존성이 없으므로 `pip install` 단계는 없습니다. 가상환경은 선택사항입니다.

기준 실행: 새 이벤트 37건, 매출 2,750,000원, 연간 순이익 1,220,000원, 현금 11,740,000원, 자산 12,220,000원. 자동 테스트 26개.

`--reset`은 **--db로 지정한 파일**(기본값 output/simulation.sqlite3)을 삭제하고 새로 만듭니다. 기본 output에는 검증된 예시 DB와 보고서가 이미 포함되어 있습니다. 기존 데이터를 유지하려면 `--resume`을 사용하세요. 해당 옵션 없이 기존 DB에 실행하면 오류로 종료합니다.

## 중간에 멈추고 이어 실행

```bash
python -m abc_furniture run --reset --until 2027-01-31
python -m abc_furniture run --resume
python -m abc_furniture run --resume
```

마지막 명령은 신규 이벤트 0건입니다. 동일 ID의 같은 이벤트는 건너뛰고, 같은 ID에 다른 내용이 들어오면 거절합니다. 실행 중 오류가 나면 그 이벤트만 전체 롤백되고 이전에 확정된 이벤트는 남습니다. 수정한 코드로 `--resume`하면 미처리 이벤트부터 이어갑니다. 단, 같은 DB에 연결된 시나리오 내용을 바꾸는 것은 해시로 차단합니다.

원본을 보존하며 다른 데이터로 실험하려면 파일을 복사하고 새 DB 경로를 지정하세요.

```bash
python -m abc_furniture run --scenario data/scenario.json --db output/experiment.sqlite3 --reports output/experiment_reports
```

`--until`은 시나리오 시작일 이후 종료일입니다. 이미 실행한 날짜보다 이전으로 되돌리는 기능은 아닙니다. 과거 상태는 보고서 또는 새 DB에서 해당 날짜까지 실행해 조회하세요.

## 폴더 구성

|경로|내용|
|---|---|
|abc_furniture/engine.py|수주·계획·발주·입고·투입·실적·완료·출하·결제·결산 명령|
|abc_furniture/accounting.py|복식부기, 시산표 잔액, 손익, 재무상태, 정수 배부|
|abc_furniture/db.py|SQLite 스키마와 연결|
|abc_furniture/calendar.py|근무일·만기·월말 계산|
|abc_furniture/simulation.py|날짜 시계, JSON 이벤트 실행, 재개 보호|
|abc_furniture/reports.py|원장에서 CSV·요약 보고서 생성|
|data/scenario.json|기준정보, 고정 계획, 날짜별 업무 명령|
|tests/test_simulator.py|독립 기준값과 오류 처리 테스트|
|tests/generate_validation.py|테스트 재실행·기준값 비교·검증보고서 재생성|
|docs/|기존 문서 6개 원문 보존|
|output/|검증된 실행 DB와 재생성 가능한 보고서|

## 보고서 읽는 순서

1. `output/reports/SUMMARY.md`: 실행 요약
2. `order_fulfillment.csv`, `mrp.csv`, `demand_supply.csv`: 수주·BOM·구매 및 할당
3. `events.csv`, `document_links.csv`, `documents.csv`: 이벤트·원인문서·상위문서
4. `inventory_movements.csv`, `inventory_balances.csv`: 수량·금액 원장
5. `work_order_costs.csv`, `cost_entries.csv`: 제품별 제조원가
6. `journals.csv`, `monthly_trial_balance.csv`: 분개·기초/당월/기말 시산표
7. `monthly_financials.csv`: 12개월 손익·재무상태
8. `event_balances.csv`, `daily_balances.csv`: 사건별 및 365일 잔액
9. `plan_vs_actual.csv`, `capacity.csv`, `operations.csv`: 월·주 계획/실적·능력
10. `open_items.csv`: 매출채권·매입채무의 만기와 결제

CSV는 Excel용 UTF-8 BOM입니다. 통화는 원, 작업시간은 분, 책상은 대, 부품·세트는 개입니다. CSV의 기술 ID는 원인 문서를 추적하기 위한 값입니다. 월·주 수량은 같은 일별 계획의 서로 다른 집계이므로 두 구분을 합산하면 안 됩니다. 월중에는 예정간접비가 먼저 배부되어 미정산계정이 남으며, `daily_balances.csv`는 그 계정을 포함한 원장식 대사입니다. 월말 공식 학습 재무제표에서는 미정산이 해소됩니다.

## 업무 모델과 제한

- 2027년 월~금 근무, 한국 공휴일 제외. 부품 키트는 포장재까지 조립 시작 때 일괄 투입합니다.
- 주문별 고정 공정계획을 입력하고 능력을 검사합니다. 자동 역산·최적화·다중 주문 재계획은 구현하지 않았습니다.
- 실적은 하나의 공정을 여러 날 나눠 기록할 수 있습니다. 다음 공정은 전 공정 완료 다음 근무일부터 가능합니다. 계획 입력은 공정당 1개 날짜입니다.
- 주문 전량 생산·출하, 발주 전량 입고, 미결금액 전액 결제만 지원합니다.
- 변동 유급 노무비와 간접비를 사용합니다. 고정급·세금·판매관리비는 제외합니다.
- 월말 간접비 실제액과 예정액의 차이는 재공·완제품·매출원가로 정산합니다. 별도 실험에만 `close` 데이터의 `extra_cash_overhead`를 사용합니다.
- 검사 불합격은 hold로 차단합니다. 재작업·폐기 처리는 후속입니다.
- 비용·결제의 역분개와 원전표 추적을 구현했습니다. 재고 관련 취소·반품은 임의 분개로 원장을 깨뜨리지 않도록 현재 거절하며, 보상 업무 설계는 ARCHITECTURE.md에 정리했습니다.
- 생산 실적 부족 등 거절된 명령은 원자적으로 롤백하며 영구 blocked 상태나 실패 감사로그를 남기지 않습니다.
- 단일 회사·공장용 학습 프로그램이며 운영용 ERP의 권한·동시사용·회계기준 전체를 구현한 제품이 아닙니다.

후속 개발 기준과 테스트별 범위는 VALIDATION_REPORT.md를 확인하세요.
