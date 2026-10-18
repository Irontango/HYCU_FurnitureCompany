# ABC 가구 v7 — 연간 운영·몬테카를로 비동기 작업

Python 3.11 이상. v1~v6 업무 엔진·CLI·학습 화면을 유지하고, 인증 포털/API에서 연간 작업을 등록한다. 별도 worker가 실행하며 SQLite 영속 대기열·하루 체크포인트로 중단/복구한다. 금액은 정수 원이다.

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
