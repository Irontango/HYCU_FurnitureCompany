# 샘플 데이터

설치나 실행 없이 바로 열어 볼 수 있는 입력·출력·로그 샘플입니다. 모든 값은 가상의 가구 회사 ABC 가구의 **더미 데이터**이며, 실제 회사·고객 정보는 없습니다.

## 입력 샘플: `data/`

시뮬레이터가 읽는 입력은 저장소의 [`data/`](../data) 폴더에 있습니다. 모두 UTF-8 JSON입니다.

| 파일 | 내용 | 사용하는 명령 |
|---|---|---|
| `scenario.json` | 주문 1건(책상 2종)의 1년 운영 시나리오. 품목·BOM·공급업체·작업장·날짜별 이벤트 | `python -m abc_furniture run --reset` |
| `multi_order.json` | 주문 6건이 몰리는 복수 주문 시나리오(조립 능력 병목, 입고 지연 통지 포함) | `python run_v2.py --reset` |
| `capacity_increase.json` | 위 시나리오에서 조립 능력을 240분/일로 늘린 비교안 | 대시보드 시나리오 비교 |
| `supply_improvement.json` | 위 시나리오에서 공급 지연을 줄인 비교안 | 대시보드 시나리오 비교 |
| `change_scenario.json` | 주문 변경·취소 승인 실습용 시나리오 | `python run_changes.py create`, `python init_api.py demo` |
| `annual_config.json` | 1년 무작위 실험 설정(주간 주문 수·수량·납기·공급 지연 확률·시드) | `python run_annual.py create` |
| `annual_comparison_cases.json` | 기준·능력 증설·공급 개선 3사례 정의 | 연간 비교 실험 |
| `annual_deterministic.json` | 난수 없이 결과가 고정되는 연간 검증용 시나리오 | 테스트 |

입력을 바꿔 보고 싶다면 파일을 복사해 수정한 뒤 `--scenario` 또는 `--config`로 지정하세요. 원본 파일은 테스트 기준값과 연결되어 있으므로 직접 고치지 않는 것을 권장합니다.

## 출력 샘플

아래 결과는 이 저장소의 코드로 실제 실행해 만든 것입니다(Windows 11, Python 3.11).

| 폴더 | 만든 명령 | 핵심 결과 |
|---|---|---|
| [`v1_single_order/`](v1_single_order) | `python -m abc_furniture run --reset` | 이벤트 37건, 원장 대사 PASS. 연 매출 2,750,000원, 순이익 1,220,000원, 자산 = 부채·자본 = 12,220,000원 |
| [`v2_multi_order/`](v2_multi_order) | `python run_v2.py --reset` | 이벤트 90건, 원장 대사 PASS. 주문 6건 중 납기 준수 1건, 계획 버전 5개, 매출 4,400,000원 |
| [`annual_single/`](annual_single) | `python run_annual.py create --single` → `progress` → `report` | 1년(2027) 1회 실행, 약 3초. 매출 33,200,000원, 순이익 16,080,000원 |
| [`annual_comparison/`](annual_comparison) | `python run_annual.py create` → `progress --max-runs 30` → `report` | 3사례 × 10회 = 30회 모두 성공, 약 1분 51초. 사례별 평균 순이익: 기준 15,995,000원 · 능력 증설 16,086,600원 · 공급 개선 16,037,000원 |

각 `*_order/` 폴더의 `SUMMARY.md`가 요약이고, 나머지 CSV는 원장 그대로입니다. CSV는 Excel에서 바로 열리도록 UTF-8 BOM으로 저장됩니다.

- `journals.csv`: 복식부기 분개(차변·대변)
- `monthly_trial_balance.csv`, `monthly_financials.csv`: 월별 시산표·손익·재무상태
- `inventory_movements.csv`, `inventory_balances.csv`: 원자재·재공품·완제품 입출고와 잔액
- `events.csv`, `documents.csv`, `document_links.csv`: 날짜별 업무 이벤트와 주문·작업지시·발주 문서 추적
- `capacity.csv`, `plan_vs_actual.csv`: 작업장 능력·부하, 계획 대비 실적
- v2에만 있는 `plan_versions.csv`, `plan_changes.csv`, `reservation_history.csv` 등: 계획 재수립 이력

`annual_*/summary.json`의 `statistics`는 성공한 반복만으로 계산한 분포(평균·중앙값·p10·p90)이고, `differences`는 같은 난수 반복끼리 짝지어 비교한 사례 간 차이입니다. 10회 표본은 학습용이며 정밀 예측이 아닙니다.

## 로그 샘플: `logs/`

| 파일 | 내용 |
|---|---|
| `v1_single_order_run.log` | v1 CLI 콘솔 출력 |
| `v2_multi_order_run.log` | v2 CLI 콘솔 출력 |
| `unittest_windows_py311.log` | 전체 자동 테스트 실행 로그: `Ran 158 tests in 165.110s, OK`(한국어 Windows, Python 3.11) |

테스트 로그의 경고(`StarletteDeprecationWarning`, `ResourceWarning`)는 실패가 아닙니다. 로컬 경로는 `<venv>`, `<tmp>`, `<project>`로 가렸습니다.

## 다시 만들기

저장소 루트에서 실행합니다. `output/`, `annual_runtime/`은 Git에 포함되지 않는 작업 폴더입니다.

```bash
python -m abc_furniture run --reset                 # → output/reports/
python run_v2.py --reset                            # → output/multi_reports/
python run_annual.py create --single                # 실험 ID 출력
python run_annual.py progress --id <실험ID>
python run_annual.py report --id <실험ID>
```

앞의 두 명령은 표준 라이브러리만 사용하므로 `pip install` 없이도 실행됩니다. 무작위 실험은 `annual_config.json`의 `master_seed`가 같으면 같은 결과가 나옵니다. `id`와 `elapsed`(실행 시간)만 실행마다 달라집니다.
