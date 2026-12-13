# ABC 가구 — 제조 ERP/MES 학습 시뮬레이터 (v7)

가상의 가구 회사가 **주문 → 생산계획 → 자재 구매 → 생산 → 출하 → 수금·지급 → 월 마감**까지 하루 단위로 돌아가는 모습을 컴퓨터로 재현하는 학습용 프로그램입니다. 모든 거래는 SQLite에 정수 원 단위 복식부기로 기록되고, 1년 자동 운영과 몬테카를로("만약에") 실험, 주문 변경 승인, 로그인·권한이 있는 API와 별도 worker까지 단계적으로 확장했습니다.

- 언어·도구: Python 3.11+, SQLite, FastAPI(API), Streamlit(화면)
- 발표 자료: [`docs/presentation/ABC_Furniture_v7_presentation_v1.pptx`](docs/presentation/ABC_Furniture_v7_presentation_v1.pptx)
- 샘플 입력·출력·로그: [`samples/`](samples) (설명은 [`samples/README.md`](samples/README.md))

## 목차

1. [주요 기능](#주요-기능)
2. [빠른 시작 (설치 없이 1분)](#빠른-시작-설치-없이-1분)
3. [실행 환경 설정](#실행-환경-설정)
4. [구동 명령어](#구동-명령어)
5. [샘플 데이터](#샘플-데이터)
6. [테스트와 검증](#테스트와-검증)
7. [개발 과정: 핵심 프롬프트](#개발-과정-핵심-프롬프트)
8. [개발 과정: 문제 해결](#개발-과정-문제-해결)
9. [쉽게 이해하는 프로젝트 구조](#쉽게-이해하는-프로젝트-구조)
10. [폴더 구조](#폴더-구조)
11. [범위와 한계](#범위와-한계)

## 주요 기능

| 기능 | 설명 | 도입 버전 |
|---|---|---|
| 하루 단위 업무 시뮬레이션 | 평일 달력에 따라 주문·발주·입고·생산·출하·수금 이벤트를 날짜순으로 실행 | v1 |
| 정수 원 복식부기 원장 | 모든 거래를 차변·대변으로 기록하고, 맞지 않으면 거래 전체를 되돌림. 같은 이벤트의 중복 기록 방지 | v1 |
| 재고·원가 추적 | 원자재·재공품·완제품 원장, 작업지시별 제조원가, 월말 간접비 정산·연말 이익 대체 | v1 |
| 자동 생산계획·MRP | 여러 주문의 납기에서 거꾸로 일정을 세우고 자재 소요량·구매 제안을 계산. 입고 지연 시 계획 재수립 | v2 |
| 학습 대시보드 | 하루씩 진행·과거 조회·간트 차트·시나리오 비교·CSV 내보내기 | v3 |
| 1년 자동 운영·몬테카를로 | 수요·공급 지연을 시드 기반 난수로 바꿔 1년을 여러 번 실행하고 사례별 통계·대응 차이 계산 | v4 |
| 주문 변경 승인 | 변경 요청 → 복사본에서 영향 분석 → 승인 → 다음 근무일 반영. 자기 요청의 자기 승인 금지 | v5 |
| 인증 API·포털 | 로컬 로그인(PBKDF2), 역할(viewer·sales·planner·approver·operator), 감사 기록, OpenAPI 문서 | v6 |
| 비동기 작업·중단 복구 | API는 작업만 접수하고 별도 worker가 하루씩 처리. 하루마다 체크포인트를 확정해, 꺼져도 마지막 확정일부터 재개 | v7 |

## 빠른 시작 (설치 없이 1분)

업무 엔진과 CLI는 **표준 라이브러리만** 사용하므로 Python 3.11 이상만 있으면 바로 실행됩니다.

```bash
git clone https://github.com/Irontango/HYCU_FurnitureCompany.git
cd HYCU_FurnitureCompany
python -m abc_furniture run --reset
```

실행하면 다음과 같이 출력되고 `output/reports/`에 CSV 보고서가 생깁니다(같은 결과가 [`samples/v1_single_order/`](samples/v1_single_order)에 있습니다).

```text
신규 처리 이벤트: 37건 / 원장 대사: PASS
- 연도 누적 매출: 2,750,000원
- 연도 누적 순이익: 1,220,000원
- 자산: 12,220,000원
- 부채·자본: 12,220,000원
```

복수 주문 시나리오는 `python run_v2.py --reset`입니다(결과는 [`samples/v2_multi_order/`](samples/v2_multi_order)).

## 실행 환경 설정

화면(Streamlit)·API(FastAPI)까지 쓰려면 의존성을 설치합니다. 의존성 목록은 [`requirements.txt`](requirements.txt)에 버전을 고정해 두었습니다.

| 패키지 | 버전 | 용도 |
|---|---|---|
| streamlit | 1.66.0 | 학습 대시보드·업무 포털 |
| pandas | 2.2.3 | 화면의 표·차트 |
| altair | 6.3.0 | 차트 |
| fastapi | 0.143.3 | 인증 API 서버 |
| uvicorn | 0.54.0 | API 서버 실행 |
| httpx | 0.28.1 | API 테스트 클라이언트 |

### Windows (PowerShell)

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

### macOS / Linux

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

VS Code에서는 이 폴더를 연 뒤 `Python: Select Interpreter`로 `.venv`를 고르면 됩니다. [`.vscode/launch.json`](.vscode/launch.json)에 API·worker·포털·대시보드 실행 구성이 들어 있어 실행 및 디버그 패널에서 바로 띄울 수 있습니다.

검증한 환경은 Windows 11(한국어)·Python 3.11과 Linux·Python 3.12/3.13입니다.

## 구동 명령어

### 1) 학습 대시보드 (로그인 없음)

```bash
python prepare_demo.py           # 실습용 실행 5개 준비(처음 한 번, 이미 있으면 건너뜀)
python run_dashboard.py          # http://127.0.0.1:8501
```

`prepare_demo.py`는 비교 기준(복수 주문)·조립능력 240분·공급 지연 개선·v1 단일 주문·1월 19일에서 멈춘 실습용 실행을 만듭니다. 대시보드의 "새 실행 만들기"로 직접 만들 수도 있습니다. 사이드바에서 하루 진행, 운영 요약, 생산계획(간트 차트), 원가·회계, 시나리오 비교, 연간·반복 실험, 주문 변경·승인 화면을 볼 수 있습니다. 데이터는 `runtime/`에 저장되며 `ABC_DATA_DIR`로 위치를 바꿀 수 있습니다.

### 2) 인증 API + worker + 업무 포털

먼저 사용자와 실습용 운영 사례를 만듭니다.

```bash
python init_api.py users --generate   # viewer·sales·planner·approver·operator 생성, 비밀번호는 한 번만 표시
python init_api.py demo               # 주문 변경 실습용 운영 사례 생성
```

그다음 **터미널 3개**에서 각각 실행합니다.

```bash
python run_api.py      # API      http://127.0.0.1:8000  (OpenAPI 문서: /docs)
python run_worker.py   # 연간 작업을 하루씩 처리하는 worker
python run_portal.py   # 포털     http://127.0.0.1:8502
```

포털에 operator로 로그인 → 사이드바 **연간 작업** → `single`(1회) 또는 `comparison`(3사례×10회) 선택 → **작업 등록**. worker가 꺼져 있으면 작업은 대기 상태로 남고, worker를 켜면 이어서 처리됩니다. 역할별 실습 순서는 [WALKTHROUGH.md](WALKTHROUGH.md)에 있습니다.

| 옵션 | 설명 |
|---|---|
| `python run_worker.py --once` | 안전한 한 단계(하루 또는 보고서 1건)만 처리하고 종료 |
| `python run_worker.py --drain --tick-seconds 0` | 실행 가능한 작업이 없을 때까지 처리하고 종료(일시정지 작업은 자동 재개하지 않음) |
| `ABC_API_DIR` 환경변수 | API·worker 데이터 위치(기본 `api_runtime/`). `init_api.py`에는 같은 경로를 `--root`로 지정 |

worker를 Ctrl+C로 끄거나 강제 종료해도 다시 `python run_worker.py`를 실행하면 마지막으로 확정된 날부터 이어서 실행합니다. 완료된 반복은 다시 실행하지 않습니다.

### 3) CLI

| 명령 | 내용 |
|---|---|
| `python -m abc_furniture run --reset` | 단일 주문 1년 시나리오 실행, `output/reports/`에 CSV 보고서 |
| `python run_v2.py --reset` | 복수 주문 시나리오 실행, `output/multi_reports/` |
| `python run_annual.py create --single` | 1년 무작위 실험 생성(1회). `--single`을 빼면 3사례×10회 |
| `python run_annual.py progress --id <ID> --max-runs 30` | 실험 실행 |
| `python run_annual.py report --id <ID>` | 사례별 통계·대응 차이 JSON 출력 |
| `python run_changes.py create` | 주문 변경 실습 사례 생성(`request`·`analyze`·`approve`·`advance` 등 하위 명령) |
| `python examples/jobs_workflow.py` | HTTP API로 작업 등록·조회·일시정지·재개·다운로드 예제(API·worker 실행 필요) |

## 샘플 데이터

| 위치 | 종류 | 내용 |
|---|---|---|
| [`data/*.json`](data) | 입력 | 품목·BOM·공급업체·작업장·주문 이벤트가 담긴 시나리오, 연간 실험 설정(모두 더미 데이터) |
| [`samples/v1_single_order/`](samples/v1_single_order) | 출력 | 단일 주문 1년 실행 결과: 분개·시산표·재고·문서 추적 CSV 20종 |
| [`samples/v2_multi_order/`](samples/v2_multi_order) | 출력 | 복수 주문 실행 결과: 계획 버전·예약·구매 제안 이력 포함 CSV 33종 |
| [`samples/annual_single/`](samples/annual_single), [`samples/annual_comparison/`](samples/annual_comparison) | 출력 | 1년 1회 실행과 3사례×10회 비교 실험의 통계 요약 JSON |
| [`samples/logs/`](samples/logs) | 로그 | CLI 콘솔 출력, 전체 테스트 실행 로그(158개 통과) |
| [`docs/presentation/screenshots/`](docs/presentation/screenshots) | 화면 | 대시보드·API 문서·포털 작업 진행/완료 화면 캡처 |

각 파일의 의미와 다시 만드는 방법은 [`samples/README.md`](samples/README.md)에 있습니다.

## 테스트와 검증

```bash
python -m unittest discover -s tests -v     # 자동 테스트 158개 (약 3~5분)
python tests/http_api_smoke.py              # 실제 HTTP로 로그인→변경 승인 흐름 확인
python tests/http_jobs_smoke.py             # 실제 API+worker로 중단·재개와 연간 31개 결과 비교(수 분)
```

- 한국어 Windows 11·Python 3.11에서 `Ran 158 tests in 165.110s, OK`([로그](samples/logs/unittest_windows_py311.log))
- 손으로 미리 계산한 기준값 46개가 모두 일치하고, worker로 다시 실행한 연간 결과 31개의 요약이 기존 저장 결과와 모두 같았습니다. 자세한 근거는 [VALIDATION_REPORT.md](VALIDATION_REPORT.md)에 있습니다.
- 테스트는 임시 인증정보를 만들고 지우므로 기존 사용자 데이터를 건드리지 않습니다.

## 개발 과정: 핵심 프롬프트

LLM에게 한 번에 전체를 만들게 하지 않았습니다. 사람이 먼저 설계 문서(업무 규칙·프로세스 맵·데이터 모델·손계산 정답·인수 테스트·결정 기록)를 쓰고, 단계마다 **범위·지켜야 할 규칙·검증 방법**을 정한 프롬프트로 구현을 맡겼습니다. 각 단계의 결과와 남은 한계는 [`docs/NEXT_STEPS.md`](docs/NEXT_STEPS.md)와 [`docs/DECISIONS.md`](docs/DECISIONS.md)에 기록해 다음 프롬프트의 맥락으로 썼습니다.

### v1 프롬프트 원문

[`docs/NEXT_STEPS.md`](docs/NEXT_STEPS.md)에 보존된 원문입니다.

> 첨부 문서 6개의 ABC 가구 v1.0을 기준으로 1단계 Python 프로젝트를 구현해주세요. 원 단위 정수와 SQLite를 사용하고, 수작업 예상값을 변경하지 마세요. 날짜순 명령 실행, 문서추적, 원자재/재공/완제품 원장, 복식부기, 월결산, 멱등성, 원자적 트랜잭션을 포함해주세요. 명령 한 번으로 시나리오 실행과 검증 결과를 출력하고 README와 테스트를 제공해주세요. 코드 작성 후 실제 실행 결과를 보고해주세요.

### v2~v7 단계별 지시 요지

원문이 아니라 각 버전 문서에 남은 요구사항을 요약한 것입니다.

| 단계 | 지시의 핵심 |
|---|---|
| v2 | 복수 주문·일/주/월 계획·MRP 재계획을 추가하되, 기존 원장은 재사용하고 v1 정답과 회귀 테스트는 그대로 통과할 것 |
| v3 | 화면은 금액을 다시 계산하지 말고 기존 엔진·원장을 조회만 할 것. 편집은 복사본에서만 하고 localhost에만 열 것 |
| v4 | 시드 기반 난수로 1년을 반복 실행하고, 실패한 실행은 성공 통계에 섞지 말고 따로 집계할 것. 투자비 없이 ROI를 말하지 말 것 |
| v5 | 주문 원문은 바꾸지 말고 변경은 요청→분석→승인→다음 근무일 반영으로 처리할 것. 모든 단계를 감사 기록에 남길 것 |
| v6 | 표준 비밀번호 해시와 역할 검사를 서버에서 할 것. 비밀번호·토큰을 파일·로그·내보내기에 남기지 말 것 |
| v7 | API는 작업 접수만 하고 별도 worker가 하루 단위 체크포인트로 처리할 것. 강제 종료 후에도 같은 날을 두 번 기록하지 말 것 |

### 효과가 있었던 규칙

- **"수작업 예상값을 변경하지 마세요"**: LLM이 자기 코드에 맞춰 정답을 바꾸는 것을 막아, 결과를 숫자로 검증할 수 있었습니다.
- **"실제 실행 결과를 보고해주세요"**: "완료했습니다" 대신 테스트 개수·실행 시간·확인하지 못한 범위를 보고하게 했습니다([VALIDATION_REPORT.md](VALIDATION_REPORT.md)).
- **이전 단계 회귀 테스트 유지**: 테스트가 26 → 43 → 64 → 85 → 112 → 136 → 158개로 늘어나는 동안 기존 테스트는 한 번도 버리지 않았습니다.

## 개발 과정: 문제 해결

### 1. 한국어 Windows에서만 테스트 17개 실패 (cp949 인코딩)

- **증상**: LLM이 개발·검증한 Linux에서는 전부 통과했지만, 한국어 Windows에서는 핵심 테스트 62개 중 17개가 `UnicodeDecodeError`로 실패했습니다. `PYTHONUTF8=1`을 켜면 통과했습니다.
- **원인**: 한국어 Windows의 기본 인코딩은 cp949입니다. 인코딩을 지정하지 않은 `read_text()`·`open()`이 UTF-8 JSON·MD 파일을 cp949로 읽었습니다.
- **해결**: 29개 파일, 72곳에 `encoding='utf-8'`만 추가했습니다(다른 로직은 그대로). Excel용 CSV는 기존대로 `utf-8-sig`를 유지했습니다.
- **결과**: 158개 모두 통과. Python의 `EncodingWarning`은 1,158건에서 7건으로 줄었습니다(남은 7건은 의도적으로 둔 `subprocess text=True`). 재발을 막기 위해 규칙과 점검 명령을 [CLAUDE.md](CLAUDE.md)에 기록했습니다.
- **교훈**: LLM의 "테스트 통과" 보고는 LLM이 실행한 환경에서만 유효합니다. 실제 사용할 환경에서 다시 돌려야 합니다.

### 2. 반복 실험 중 SQLite 파일 손상 (v4)

- **증상**: 1년을 여러 번 반복하는 실험 중 작업 폴더에서 SQLite `malformed`·`readonly` 오류가 관찰됐습니다.
- **판단**: 오류가 난 실행을 성공 결과에 섞지 않고, 정상 월은 보존한 채 실패로 분리했습니다.
- **해결**: 저장 방식을 "메모리에서 하루 계산 → 백업 파일로 저장 → `integrity_check` 통과 → 카탈로그 포인터 확정" 순서로 바꿨습니다. 검사를 통과하기 전에는 그날을 완료로 인정하지 않습니다.
- **결과**: 새로 31회를 다시 실행해 저장 원장 재집계와 최종 무결성 검사를 모두 통과한 뒤에만 PASS로 기록했습니다.

### 3. 오래 걸리는 1년 계산과 중단 복구 (v7)

- **문제**: 1년 × 30회 계산은 수 분이 걸려 API가 기다리면 다른 요청을 받을 수 없습니다. 도중에 프로세스가 죽으면 같은 날을 두 번 기록할 위험도 있습니다.
- **해결**: API는 작업만 등록하고 바로 응답합니다(측정 0.01초). 별도 worker가 SQLite 잠금으로 하나만 실행되며, 하루마다 체크포인트를 확정합니다.
- **검증**: 실제 worker 프로세스를 강제 종료한 뒤 새 worker로 복구했고, 체크포인트 확정 직전·직후에 장애를 주입해도 중복 기록이 없음을 테스트로 확인했습니다.

## 쉽게 이해하는 프로젝트 구조

> 처음 보는 사람도 이해할 수 있도록 쉬운 말로 설명한 부분입니다. 정확한 기술 설명은 [ARCHITECTURE.md](ARCHITECTURE.md)를 보세요.

### 이 프로그램은 무엇인가요?

**컴퓨터 안에 만든 가상의 가구 공장**입니다. 진짜 공장은 없지만, 공장이 하루하루 돌아가는 모습을 컴퓨터가 흉내 냅니다(이것을 "시뮬레이션"이라고 합니다). 회사 운영을 배우는 학습용 프로그램이라, 게임처럼 날짜를 넘기며 "주문이 들어오면 회사 안에서 무슨 일이 벌어질까?"를 직접 볼 수 있습니다.

### 가상 공장의 하루

손님이 가구를 주문하면 공장에서는 다음 순서로 일이 진행됩니다.

```text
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

```text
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

## 폴더 구조

```text
├─ abc_furniture/          업무 엔진·서비스·API·UI 패키지(30개 모듈, 아래 표)
├─ data/                   샘플 입력: 시나리오·설정 JSON, 이전 버전 테스트 원본 zip
├─ samples/                샘플 출력·로그(실제 실행 결과, samples/README.md 참고)
├─ docs/                   업무 규칙·데이터 모델·API·작업 제어 문서, openapi.json
│  ├─ presentation/        발표 자료(PPTX)와 실행 화면 캡처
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

### Git에 포함되지 않는 폴더(실행 중 생성)

|폴더|만드는 곳|
|---|---|
|runtime/|app.py·prepare_demo.py의 학습 대시보드 실행(`ABC_DATA_DIR`로 변경 가능)|
|annual_runtime/|prepare_annual.py·run_annual.py(연간 실습 결과)|
|change_runtime/|prepare_changes.py(변경 운영 A~G 사례)|
|api_runtime/|run_api.py·run_worker.py·init_api.py(인증 DB·작업 대기열, `ABC_API_DIR`로 변경 가능)|
|output/|`python -m abc_furniture`·run_v2.py 보고서, output/validation 검증 결과|
|job_examples/|배포 ZIP에만 포함된 완료 작업 예시(import_job_examples.py가 읽음)|

## 범위와 한계

- 로컬 단일 회사·단일 머신 전용입니다. API는 127.0.0.1에만 열리며 외부 공개·SSO·HTTPS·분산 worker는 범위 밖입니다.
- 생산 착수 후 변경·부분출하·반품·환불·설비 고장·불량은 구현하지 않았습니다.
- 10회 반복 결과는 학습용이며 정밀 예측이나 ROI가 아닙니다(투자비를 입력하지 않음).
- 무인증 학습 대시보드(`run_dashboard.py`)는 실습 도구이며 인증 운영 포털이 아닙니다. 이전 버전 안내는 [docs/v6/README.md](docs/v6/README.md)에 보존했습니다.
- 대용량 조회 페이지네이션, 실제 브라우저 자동 시각 검증은 다음 단계 과제입니다([docs/NEXT_STEPS.md](docs/NEXT_STEPS.md)).
