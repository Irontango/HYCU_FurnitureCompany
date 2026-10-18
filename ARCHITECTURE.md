# v7 작업 아키텍처

인증 포털 → HTTP FastAPI → JobStore(등록·제어·읽기) → 영속 SQLite 대기열 → 별도 Worker → 기존 ExperimentStore/annual_model/run_live → 기존 제조·회계 엔진이다. 변경 운영 ChangeStore는 별도 경계로 보존한다.

|모듈|역할|
|---|---|
|jobs.py JobStore|불변 입력·키 영수증·제어 CAS·작업 감사·기존 통계 적응|
|jobs.py Worker|OS 잠금·claim/recovery·하루 후보/포인터 확정·상세 보고서|
|job_api.py|v6 인증/역할 재사용·202 등록·조회·제어·다운로드|
|job_portal.py|HTTP-only polling·입력·작업 제어·분포/대응 차트·상세 추적|
|run_worker.py|독립 프로세스·2초 heartbeat·상시/once/drain|
|import_job_examples.py|배포된 결과의 원본 보존 복사|

새 외부 의존성을 추가하지 않았다. 기존 업무/계획/재고/회계/확률·통계 수식은 그대로다. API auth middleware에 job ID 접근 추적을 추가하고, 인증 포털에 업무 영역 선택을 추가했다. API 응답에 연간 계산을 복제하지 않았다.

api_runtime/jobs/jobs.sqlite3는 jobs/receipts/audit를, jobs/annual/experiments.sqlite3는 기존 experiments/runs를 저장한다. jobs는 kind/input/hash/status/revision/owner/heartbeat/attempt/experiment/error/artifact를 가진다. 일별 실행 DB는 기존 스키마 그대로이며 catalog의 dbfile이 최종 확정 파일을 가리킨다. 상세 보고서는 jobs/reports/하위에 별도로 저장한다. jobs DB와 연간 catalog의 복구 순서는 docs/JOB_CONTROL.md에 명시했다.

v6 구조·권한·세션·ChangeStore 원자성은 docs/v6/ARCHITECTURE.md를 참조한다. 도메인 모듈을 작업 관리용으로 재작성하지 않았다. FastAPI 문서는 /docs와 docs/openapi.json에 제공한다.
