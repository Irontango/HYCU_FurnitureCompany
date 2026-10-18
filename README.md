# ABC 가구 v7 — 연간 운영·몬테카를로 비동기 작업

Python 3.11 이상. v1~v6 업무 엔진·CLI·학습 화면을 유지하고, 인증 포털/API에서 연간 작업을 등록한다. 별도 worker가 실행하며 SQLite 영속 대기열·하루 체크포인트로 중단/복구한다. 금액은 정수 원이다.

## 쉽게 이해하는 프로젝트 구조

> 처음 보는 사람도 이해할 수 있도록 쉬운 말로 설명한 부분입니다. 정확한 기술 설명은 아래 "설치·실행"부터와 ARCHITECTURE.md를 보세요.

### 이 프로그램은 무엇인가요?

**컴퓨터 안에 만든 가상의 가구 공장**입니다. 진짜 공장은 없지만, 공장이 하루하루 돌아가는 모습을 컴퓨터가 흉내 냅니다(이것을 "시뮬레이션"이라고 합니다). 회사 운영을 배우는 학습용 프로그램이라, 게임처럼 날짜를 넘기며 "주문이 들어오면 회사 안에서 무슨 일이 벌어질까?"를 직접 볼 수 있습니다.

### 가상 공장의 하루

손님이 가구를 주문하면 공장에서는 다음 순서로 일이 진행됩니다.

```
① 주문 받기 → ② 생산 계획 세우기 → ③ 재료 주문하기 → ④ 재료 도착
   → ⑤ 재료 꺼내기 → ⑥ 가구 만들기 → ⑦ 완성 → ⑧ 손님에게 배송
   → ⑨ 돈 받기 / 재료값 내기 → ⑩ 한 달 마감 정산
```

프로그램은 이 과정을 **하루 단위로** 진행합니다. 매일 아침 새 소식(새 주문, "재료가 늦게 온대요" 같은 연락)을 먼저 확인하고, 그날 할 일을 처리한 뒤, 그날 장부를 확정하고 다음 날로 넘어갑니다. 1년(365일)을 자동으로 돌릴 수도 있습니다.

### 모든 것을 기록하는 장부

진짜 회사처럼 모든 일을 **장부**에 적습니다. 이 프로그램에서 가장 중요한 부분입니다.

| 장부 | 적는 내용 | 예시 |
|---|---|---|
| 창고 장부 | 물건이 들어오고 나간 기록 | 나무판 10장 입고, 의자 5개 출고 |
| 돈 장부(회계) | 돈이 어디서 와서 어디로 갔는지 | 재료값 30만 원 지출, 판매 대금 100만 원 |
| 외상 장부 | 아직 받을 돈, 아직 낼 돈 | 손님에게 받을 돈 100만 원(30일 뒤) |

돈 장부는 **복식부기**라는 방법을 씁니다. 모든 기록을 "왼쪽"과 "오른쪽" 두 칸에 같은 금액으로 적는 방법이라, 양쪽 합계가 다르면 어딘가 틀렸다는 것을 바로 알 수 있습니다. 프로그램은 기록할 때마다 이것을 검사해서, 틀린 기록은 아예 저장하지 않고 되돌립니다. 또 같은 일을 실수로 두 번 기록하지 않도록 막아 줍니다.

### 프로그램을 이루는 부분들

식당에 비유하면 이해하기 쉽습니다.

```
 손님이 보는 화면          주문 창구            주방               장부
┌──────────────┐      ┌───────────┐      ┌──────────┐      ┌───────────┐
│ 학습 대시보드  │─────────────────────────▶│          │      │           │
│ (로그인 없음)  │                          │ 업무 엔진 │─────▶│ SQLite    │
├──────────────┤      ┌───────────┐       │ (공장의   │      │ 데이터베이스│
│ 업무 포털     │─────▶│  API 서버  │──────▶│  규칙)    │      │ (기록 파일) │
│ (로그인 필요)  │      └─────┬─────┘       │          │      │           │
└──────────────┘            │ 작업 등록    └────▲─────┘      └───────────┘
                     ┌──────▼──────┐            │
                     │ Worker      │────────────┘
                     │ (주방 보조:  │  하루씩 대신 실행
                     │  오래 걸리는 │
                     │  일 담당)    │
                     └─────────────┘
```

| 부분 | 비유 | 하는 일 | 관련 파일 |
|---|---|---|---|
| 학습 대시보드 | 연습용 화면 | 로그인 없이 공장을 하루씩 돌려 보는 화면 | `app.py` |
| 업무 포털 | 손님 화면 | 로그인한 사람이 작업을 맡기고 결과를 보는 화면 | `portal_app.py` |
| API 서버 | 주문 창구 | 로그인과 권한을 확인하고, 요청을 받아 전달 | `abc_furniture/api_app.py`, `job_api.py` |
| Worker | 주방 보조 | 1년치 계산처럼 오래 걸리는 일을 뒤에서 하루씩 처리 | `run_worker.py`, `abc_furniture/jobs.py` |
| 업무 엔진 | 주방(요리 규칙) | 주문·생산·재고·회계 규칙에 따라 실제 계산 | `abc_furniture/engine.py`, `planner.py`, `accounting.py` |
| 데이터베이스 | 장부 | 모든 기록을 파일로 저장 | `*.sqlite3` 파일들 |

Worker가 따로 있는 이유는 1년치 계산이 몇 분씩 걸리기 때문입니다. 창구 직원(API)이 요리가 끝날 때까지 기다리면 다른 손님을 받을 수 없으니, 주문서만 받아 두고 "접수됐습니다"라고 바로 답합니다. 실제 요리는 주방 보조(Worker)가 합니다. Worker는 하루가 끝날 때마다 장부를 저장하므로, 중간에 컴퓨터가 꺼져도 **마지막으로 저장한 날부터 다시 이어서** 할 수 있습니다.

### 이 프로그램으로 해 볼 수 있는 실험

- **"만약에" 실험(몬테카를로):** 주문 수나 재료 배송 지연을 주사위를 굴리듯 무작위로 바꿔 가며 1년을 여러 번 돌려 봅니다. "재료 공급이 좋아지면 결과가 얼마나 달라질까?"처럼 조건을 비교할 수 있습니다.
- **주문 변경 승인:** 손님이 주문을 바꾸고 싶어 하면, 먼저 복사본에서 영향을 미리 계산해 보고 담당자가 승인한 뒤에만 실제로 반영합니다. 자기가 낸 요청을 자기가 승인할 수는 없습니다.

### 폴더 안내

| 폴더·파일 | 들어 있는 것 |
|---|---|
| `abc_furniture/` | 프로그램의 핵심 코드(공장 규칙, 장부, 화면, API) |
| `data/` | 실험에 쓰는 기본 설정과 시나리오(어떤 주문이 언제 들어오는지 등) |
| `docs/` | 설계 문서(업무 규칙, 계산 방법, 버전별 설명) |
| `tests/` | 프로그램이 올바르게 계산하는지 확인하는 검사 코드(158개) |
| `examples/` | API 사용 예제 |
| `run_*.py` | 각 프로그램을 실행하는 시작 파일 |
| `CLAUDE.md` | 개발 작업 안내 메모 |

### 이 프로젝트가 자란 과정

| 버전 | 추가된 것 |
|---|---|
| v1 | 주문 1건을 처음부터 끝까지 처리 |
| v2 | 여러 주문, 자동 생산 계획, 재료 계산 |
| v3 | 눈으로 보는 화면, 시나리오 비교 |
| v4 | 1년 자동 운영, 무작위 실험 |
| v5 | 주문 변경 요청과 승인 |
| v6 | 로그인, 권한, API 서버 |
| v7 | 오래 걸리는 작업을 Worker에 맡기고, 끊겨도 이어서 실행 |

## 설치·실행

VS Code에서 이 폴더를 연 뒤 가상환경을 활성화하고:

```bash
python -m pip install -r requirements.txt
python init_api.py users --generate
python init_api.py demo
```

생성 비밀번호는 터미널에 한 번만 표시한다. ZIP에 인증 DB·유효 비밀번호·토큰은 없다. --generate 없이 getpass로 입력할 수도 있다. 같은 사용자명 재초기화는 덮어쓰지 않는다.

아래 명령을 **각각 다른 터미널**에서 실행한다.

```bash
python run_api.py
python run_worker.py
python run_portal.py
```

API http://127.0.0.1:8000 · OpenAPI http://127.0.0.1:8000/docs · 포털 http://127.0.0.1:8502. 포털 사이드바에서 ‘변경 운영’ 또는 ‘연간 작업’을 선택한다. API는 한 프로세스, worker도 한 프로세스다. API 운영 영역 api_runtime/은 기존 runtime/change_runtime/annual_runtime과 분리된다. ABC_API_DIR 환경변수로 API·worker 루트를 함께 바꿀 수 있다. init_api의 사용자/운영 사례 초기화는 같은 경로를 --root로 지정한다.

worker가 없으면 작업은 대기한다. 브라우저·세션·API가 종료되어도 등록 작업과 worker는 독립적으로 남는다. API 재시작 후에는 재로그인한다. worker 재시작은 `python run_worker.py`이며 원래 폴더를 유지하면 자동 복구한다. 완료 반복은 다시 실행하지 않는다. 일시정지 작업은 포털에서 재개한다. Ctrl+C 종료 후 재시작해도 마지막 확정 일부터 재개한다.

```bash
python run_worker.py --once
python run_worker.py --drain --tick-seconds 0
```

--once는 안전한 한 단계(하루 또는 보고서)를 처리하고 종료한다. --drain은 실행 가능한 작업이 없어지면 종료하며, 일시정지 작업을 자동 재개하지 않는다. 이후 재개 요청에는 worker를 다시 실행해야 한다. 정상 실행은 기본 상시 worker를 사용한다.

## 제공된 실행 결과 열기

job_examples/에는 실제 HTTP 작업 경로로 완료한 소규모 실습·단일 연간·3사례×10회·상세 보고서가 있다. 원본은 그대로 두고 **API 최초 실행 전**, 새 운영 영역에 복사한다:

```bash
python import_job_examples.py
```

기존 api_runtime/jobs가 있으면 덮어쓰지 않고 차단한다. 다른 새 --root를 쓰거나 별도 프로젝트 복사본에서 실습한다. 사용자 초기화는 별도다. job_examples에는 인증정보가 없으며 과거 사용자명·worker ID·request_id는 감사 식별자다.

## 검증

```bash
python -m unittest discover -s tests -v
python tests/http_api_smoke.py
python tests/http_jobs_smoke.py
```

http_jobs_smoke는 실제 API+별도 worker로 중단/재개와 연간31개를 실행하여 원본 전체 summary와 비교한다. 수 분 걸릴 수 있다. 테스트는 임시 인증정보를 생성·삭제하며 기존 사용자 실행을 초기화하지 않는다. 결과/시간/제약은 VALIDATION_REPORT.md 및 output/validation에 있다. CSV는 UTF-8 BOM이다.

기존 무인증 학습 화면 `python run_dashboard.py`(8501), 기존 run_annual.py/run_changes.py/run_v2.py와 `python -m abc_furniture`를 유지한다. 이 학습 도구는 인증 운영 포털이 아니다. 기존 안내는 docs/v6/README.md에 보존했다.

로컬 단일 회사·단일 머신 전용이다. 외부 공개/SSO/분산 worker/생산 착수 후 변경/부분출하/반품은 범위 밖이다. 실제 브라우저 시각 배치는 미확인이다.

선택 반복의 현재 상태 조회는 확정 체크포인트의 주문·월별 손익/재무상태·능력을 표시한다. 조회한 through를 표시하며 다음 조회까지 같은 스냅샷을 보여준다. 상세 CSV 생성은 별도 보고서 작업이다.

## 폴더 구조

```text
h03_simul_furniture7_GPT/
├─ abc_furniture/          업무 엔진·서비스·API·UI 패키지(30개 모듈, 아래 표)
├─ data/                   시나리오·설정 JSON, 이전 버전 테스트 원본 zip
├─ docs/                   업무 규칙·데이터 모델·API·작업 제어 문서, openapi.json
│  └─ v1/ … v6/            이전 버전 README·ARCHITECTURE·VALIDATION_REPORT 등 보존본
├─ tests/                  unittest(test_*.py)와 직접 실행하는 검증 스크립트
├─ examples/               HTTP API·작업 예제(api_workflow.py, jobs_workflow.py)
├─ .streamlit/config.toml  Streamlit 설정
├─ .vscode/launch.json     VS Code 실행 구성
├─ app.py                  무인증 학습 대시보드(Streamlit, run_dashboard.py로 실행)
├─ portal_app.py           인증 운영 포털(Streamlit, run_portal.py로 실행, HTTP만 사용)
├─ run_api.py              FastAPI 서버(127.0.0.1:8000)
├─ run_worker.py           연간 작업을 처리하는 별도 worker 프로세스
├─ run_portal.py / run_dashboard.py   포털(8502)·학습 대시보드(8501) 실행
├─ run_annual.py / run_changes.py / run_v2.py   연간·변경 운영·v2 CLI
├─ init_api.py             API 사용자 생성·운영 사례 초기화
├─ import_job_examples.py  job_examples/를 api_runtime/으로 복사
├─ prepare_annual.py / prepare_changes.py / prepare_demo.py   실습용 런타임 데이터 생성
├─ README.md · ARCHITECTURE.md · WALKTHROUGH.md · VALIDATION_REPORT.md · CLAUDE.md
├─ SHA256SUMS.txt          배포 파일 해시 목록
└─ pyproject.toml · requirements.txt
```

### abc_furniture/ 모듈

|구분|모듈|역할|
|---|---|---|
|업무 엔진|engine.py|도메인 명령(재고·생산·출하 등). 시나리오별 수량·날짜를 하드코딩하지 않는다|
||db.py · accounting.py|SQLite 저장, 정수 원 복식부기 원장|
||calendar.py · simulation.py|평일 달력, 날짜 진행에 따라 데이터 기반 명령 실행|
||planner.py · live_simulation.py|읽기 전용 후방/전방 계획기, 미래 입력을 넘기지 않는 일별 온라인 시뮬레이션|
||reports.py|원장 기반 UTF-8 BOM CSV 보고서|
|v2 계획|advanced.py · advanced_db.py · advanced_reports.py|다중 주문 계획 이력·능력/자재 예측 보고서|
||scenario_editor.py|복사본 기반 시나리오 편집·검증|
|실행·대시보드|run_service.py · dashboard_view.py|격리 실행·copy-on-write 진행, 대시보드 조회 모델|
|변경 통제|change_domain.py · change_service.py · change_view.py · change_ui.py|주문 변경 명령, 불변 리비전 운영, 조회, 승인 화면|
|연간·몬테카를로|annual_model.py · experiment.py · annual_ui.py|키 기반 외생 난수, 연간 실행·배치 통계, 화면|
|API·인증|api_app.py · api_service.py · api_security.py|인증 FastAPI 앱, 감사 포함 서비스 경계, 로컬 인증|
|작업 대기열|jobs.py · job_api.py · job_portal.py · portal_client.py|영속 작업 저장소·worker, 작업 API, 포털 화면, HTTP 클라이언트|
|진입점|\_\_main\_\_.py|`python -m abc_furniture` v1 CLI|

### tests/

- `test_*.py` 12개: `python -m unittest discover -s tests -v`로 실행한다(158개). `api_harness.py`는 테스트용 API 서버 도우미다.
- 검증 스크립트(직접 실행): `validate_v4~v7.py`, `http_smoke.py`, `http_api_smoke.py`, `http_jobs_smoke.py`, `replay_v4_matrix.py`, `generate_validation.py`. 일부는 아래 런타임 폴더가 있어야 한다.

### data/

- 시나리오·설정: `scenario.json`, `multi_order.json`, `change_scenario.json`, `annual_config.json`, `annual_deterministic.json`, `annual_comparison_cases.json`, `capacity_increase.json`, `supply_improvement.json`
- 보존 근거: `v4/v5/v6_test_sources.zip`(이전 버전 테스트 원본), `v6_engine_hashes.json`

### Git에 포함되지 않는 폴더(실행 중 생성)

|폴더|만드는 곳|
|---|---|
|runtime/|app.py·prepare_demo.py의 학습 대시보드 실행(`ABC_DATA_DIR`로 변경 가능)|
|annual_runtime/|prepare_annual.py(연간 실습 결과)|
|change_runtime/|prepare_changes.py(변경 운영 A~G 사례)|
|api_runtime/|run_api.py·run_worker.py·init_api.py(인증 DB·작업 대기열, `ABC_API_DIR`로 변경 가능)|
|output/|`python -m abc_furniture`·run_v2.py 보고서, output/validation 검증 결과|
|job_examples/|배포 ZIP에만 포함된 완료 작업 예시(import_job_examples.py가 읽음)|
