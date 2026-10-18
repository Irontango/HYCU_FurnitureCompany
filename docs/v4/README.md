# ABC 가구 v4 — 연간 자동 운영과 몬테카를로

책상 두 종류를 만드는 회사의 수주 → 계획/MRP → 구매·입고 → 생산 → 출하 → 수금·지급 → 결산을 자동 운영하는 로컬 학습 프로젝트입니다. 몬테카를로는 **서로 다른 외생 조건으로 같은 모형을 반복 실행**하는 실험입니다. 분포는 실제 업체 자료가 아닌 학습용 가정입니다.

## 설치·화면

Python 3.11 이상. 검증 환경 Python 3.12 / SQLite 3.53. 기존 CLI와 연간 서비스는 표준 라이브러리만 사용하며, 화면은 Streamlit·pandas·Altair를 사용합니다.

```bash
python -m venv .venv
# macOS/Linux
source .venv/bin/activate
# Windows cmd에서는 .venv\Scripts\activate
python -m pip install -r requirements.txt
python run_dashboard.py
```

http://127.0.0.1:8501 에 접속하세요. VS Code에서 압축 안의 `abc_furniture_v4` 폴더를 여세요. 기존 9개 화면·CLI·v1/v2 사례를 유지하고 **연간·반복 실험** 화면을 추가했습니다. 인증 없는 로컬 단일 사용자용이며 외부 서비스·API 키가 필요 없습니다.

## 포함된 실제 결과

`annual_runtime/demo_index.json`에 단일 연간 실행과 3개 사례×10회 비교 실험 ID가 있습니다. 화면의 ‘저장된 연간 실험’에서 선택하면 결과와 원장을 열 수 있습니다. 기존 대시보드 예제 5개는 `runtime`에 보존했습니다. 실제 시간·숫자는 VALIDATION_REPORT.md를 확인하세요.

## 연간 CLI

단일 실행을 만들고 출력되는 ID를 다음 명령의 `<실험ID>` 자리에 넣습니다.

```bash
python run_annual.py create --single
python run_annual.py progress --id <실험ID>
python run_annual.py report --id <실험ID>
```

3개 사례×10회 반복 실험:

```bash
python run_annual.py create --reps 10 --seed 20271018
python run_annual.py progress --id <실험ID> --max-runs 30
python run_annual.py report --id <실험ID>
```

100회는 `--reps 100`으로 만들고 `--max-runs 300`까지 진행할 수 있습니다. 이번 실제 성능 검증은 10회×3개 사례이며 100회 실측은 하지 않았습니다. 한 번에 일부 반복만 실행하거나 터미널 중단 후 같은 명령으로 재개할 수 있습니다. 완료 반복은 다시 실행·집계하지 않습니다. 실패 반복의 명시적 재시도는 `--retry-failed`입니다. 새 실험은 새 ID/폴더이며 기존 실험 초기화 명령은 제공하지 않습니다.

```bash
python run_annual.py progress --id <실험ID> --until 2027-06-30 --max-runs 1
python run_annual.py details --run <반복실행ID>
python run_annual.py carry --run <연말완료반복ID> --until 2028-01-31
```

`carry`는 연말 완료 DB를 **새 폴더로 복사**하고 기존 대기열·미결 거래만 계속 처리합니다. 새 수요를 만들지 않습니다. 같은 종료일 이월 폴더가 있으면 중복 실행을 거절합니다. 원본은 그대로 유지합니다. 1월1일처럼 무거래일로 이월하면 연말 자산·부채·자본이 그대로 다음해 기초 잔액입니다.

`--root`로 기본 `annual_runtime` 이외의 위치를 지정할 수 있습니다. 화면에서는 `ABC_ANNUAL_DIR`, 기존 화면은 `ABC_DATA_DIR` 환경변수를 사용합니다. 화면과 CLI는 동일한 ExperimentStore 서비스·업무 엔진을 호출합니다.

## 설정과 해석

`data/annual_config.json`을 복사해 수정하고 `create --config 경로`로 사용하세요. 시작일은 1월1일, 종료일은 사용자 지정이며 기본은 평년 2027년의 365일입니다. 확률은 bp(1/10,000), 생산능력은 분/근무일, 요청 납기는 근무일, 지연 통계는 달력일, 거래 금액은 정수 원입니다. 비율·통계 평균만 소수일 수 있습니다. 국경일 없이 월~금 근무입니다.

모형·분포·평균은 `docs/STOCHASTIC_MODEL.md`, 난수와 실패·통계 규칙은 `docs/EXPERIMENT_RULES.md`에 있습니다. 고객 요청 납기를 임의 변경하지 않으며 연말 미완료·미수·미지급은 정상 결과입니다. 출하 완료 주문의 납기율과 미출하 납기초과 건수를 구분합니다. 현금 부족이면 차입으로 보정하지 않고 해당 거래를 롤백한 뒤 반복을 중단합니다.

기준 사례 조립120분/일, 능력 증대240분/일, 공급 개선은 공급업체별 지연 확률 절반입니다. 추가 투자·고정 인건비가 없으므로 ROI나 투자회수기간을 계산하지 않습니다. 성공 반복만의 재무 통계와 실패 빈도를 함께 봐야 합니다.

## 데이터·보고서

- `annual_runtime/experiments.sqlite3`: 실험·반복 상태, 완료 시계, 현재 DB 경로
- `<실험ID>/config.json`, `exogenous-*.json`: 설정·공통 외생 조건 감사자료
- `<반복ID>/scenario.json`: 불변 입력, 예정 수요는 실행일에만 엔진에 공개
- `<반복ID>/checkpoint-*.sqlite3`: 현재 성공 체크포인트 원장
- `<반복ID>/summary.json`: 주문·능력·월별 재무·요약
- `<실험ID>/runs/statistics/differences/frequencies.csv`, `results.json`
- 선택 반복의 `reports`: 기존 재고·원가·분개·시산표·재무·계획 CSV와 연간 상세표

`simulation.sqlite3`는 최초 빈 DB이며 **현재 DB는 카탈로그 dbfile 또는 서비스 database()로 찾습니다**. 저장된 실패 진단 DB와 성공 체크포인트를 혼동하지 마세요. 실험 폴더를 공유할 때 카탈로그와 전체 폴더를 함께 보관하세요. CSV는 Excel용 UTF-8 BOM입니다. 화면 ZIP 내보내기는 현재 실험 폴더를 담습니다. 서비스가 기록하는 기본 요약 JSON에도 주문·월별 숫자가 있어 일괄 상세 CSV 생성 없이 분석할 수 있습니다.

## 검증

```bash
python -m unittest discover -s tests -v
python tests/http_smoke.py
python run_v2.py --reset
python -m abc_furniture run --reset
```

기존 64개 테스트를 유지합니다. v4 검증보고서 생성은 `python tests/validate_v4.py`이며 실제 연간 예제를 재사용합니다. `python prepare_annual.py`는 같은 데모 토큰의 완료 결과를 재사용합니다. 상세 생성은 필요할 때만 합니다. 과거 v3 설명과 검증은 `docs/v3`에 보존했습니다.

## 한계

유한 탐색의 결정론적 휴리스틱 계획이며 최적해를 보장하지 않습니다. 시작한 로트의 남은 계획은 고정합니다. 전량 입고·전량 출하·고정 가격/단가·변동 작업노무비 가정입니다. 고장·불량·반품·외화·세금·다사업장은 없습니다. 10회 결과는 탐색용이며 현실 기업의 확률 예측이 아닙니다. 화면은 동기 실행이고 한 요청 중 버튼 취소는 없지만 프로세스를 중단하면 마지막 확정 체크포인트부터 재개합니다. 브라우저 시각 검수 범위는 VALIDATION_REPORT.md에 명시합니다.
