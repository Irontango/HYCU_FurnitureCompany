# 작업 상태·권한·복구 계약

## 권한

|작업|조회자·영업·계획·승인|운영|
|---|---|---|
|작업/결과/감사/추적/다운로드|허용|허용|
|연간·비교 작업 생성|금지|허용|
|일시정지·재개·취소|금지|허용|
|상세 보고서 작업 생성|금지|허용|

인증은 기존 opaque 세션과 서버 역할 검사다. 단일 회사의 운영 역할은 **다른 운영 사용자가 만든 작업도 제어**할 수 있다. 행위자는 인증 사용자가 결정하며 body actor는422다. 주문 변경 승인 정책은 v6 그대로이며 실험 시작 승인은 추가하지 않는다. 세션 만료·로그아웃은 이미 등록된 작업을 멈추지 않는다.

## 상태 전이

queued→running→completed/failed. queued→paused/cancelled. running→pause_requested/cancel_requested→paused/cancelled. paused→queued(재개) 또는 cancelled. 완료/실패/취소는 terminal이며 재개 금지; 입력을 복사해 새 작업을 만든다.

running 중 제어는 안전한 하루 경계에서 반영한다. 마지막 날과 일시정지 요청이 겹쳐 모든 실행이 끝났으면 completed가 우선한다. 취소 요청은 finish 시 cancelled를 우선한다. 보고서 생성은 분할하지 않는 하나의 안전 단위여서 생성 완료 후 요청을 반영할 수 있다. 작업 취소는 주문 취소·역분개·예약 해제가 아니다. 이미 확정된 원장과 완료 반복을 유지한다.

completed는 모든 반복의 처리 시도가 끝났다는 뜻이다. cash_shortfall/planning_impossible이 포함될 수 있으며 성공률100%라는 뜻이 아니다. 기술 오류 run.error가 있으면 job.failed다. 입력 오류는 등록422 및 접근/명령 차단 감사로 남고 실행 작업을 생성하지 않는다. 사용자 일시정지/취소와 worker 장애 복구는 서로 다른 감사 동작이다.

## 잠금과 heartbeat

worker는 jobs/worker_exclusive.sqlite3에 BEGIN IMMEDIATE 잠금을 프로세스 수명 동안 보유한다. OS가 프로세스 종료 시 잠금을 해제한다. 두 번째 worker는 즉시 실패한다. heartbeat(기본2초)는 상태 표시이며 만료를 근거로 실행권을 빼앗지 않는다. 살아 있지만 멈춘 worker는 운영자가 종료해야 한다. 잠금을 획득한 새 worker만 기존 running→queued, pause_requested→paused, cancel_requested→cancelled로 복구한다. claim마다 attempt가 증가한다.

이 방식은 로컬 SQLite 파일시스템에서의 단일 worker 보장이다. 네트워크 파일시스템·분산 exactly-once·다중 머신을 보장하지 않는다. SQLite 파일 잠금이 정상 동작하는 로컬 디스크를 사용한다.

## 두 저장소의 확정 순서

1. 작업 DB가 요청·불변 입력·입력 해시·키 영수증·사용자 감사를 함께 확정한다. API는202를 반환하며 시나리오 생성과 운영은 하지 않는다.
2. worker가 기존 ExperimentStore.create를 호출한다. job ID를 token으로 사용하므로 실험 생성 후 연결 전에 종료돼도 같은 실험을 찾아 연결한다. 전체 입력/외생 조건 생성은 worker에서 한다.
3. 연간 catalog가 가리키는 마지막 확정 실행 DB를 메모리에 복사한다. 기존 run_live를 다음 하루까지 실행하고 검증한다. 기존 엔진은 현재까지 알려진 뉴스만 계획에 전달한다.
4. 새 고유 SQLite 파일로 backup을 완료한 뒤, 연간 catalog의 dbfile·clock·run status·최종 summary를 한 트랜잭션으로 확정한다. **이 catalog 포인터가 업무 체크포인트의 기준**이다. 그 뒤 이전 체크포인트를 정리한다. 첫 빈 DB는 보존한다.
5. 작업 DB heartbeat/완료 상태를 갱신한다. 두 DB는 하나의 트랜잭션이 아니다. 4 이후 5 전에 종료돼도 새 worker는 연간 catalog의 clock을 읽어 다음 날을 처리한다. 4 이전 종료는 후보 파일이 미확정이므로 이전 포인터부터 재개한다. 고아 후보 파일은 계산에 사용하지 않으며 자동 정리 정책은 후속이다.

하루 도중 엔진 오류는 메모리 후보를 버리고 마지막 확정 일을 보존한다. 완료 반복은 선택 쿼리에서 제외한다. 월마감·연말대체의 이벤트 멱등성도 기존 엔진을 사용한다. 진행률은 catalog의 clock에서 계산하며 메모리의 진행 추정치를 앞서 표시하지 않는다. JSON/CSV는 파생 결과다.

## 입력·API 멱등성

불변 입력: schema_version1, engine_version7.0.0, kind, 정규화 config, cases. 입력 SHA256을 저장하고 worker가 해시/버전을 확인한다. 다른 버전으로 자동 이어 실행하지 않는다. 기본/능력/공급 사례의 변경은 기존 capacity_multiplier와 supply_probability_divisor다. 다른 확률·BOM 수식을 만들지 않는다.

POST /jobs는 kind(single/comparison), config를 받는다. single은 baseline·replications1, comparison은 기존3사례다. /job-template는 인증된 사용자에게 기본 입력을 준다. /jobs/{id}는 진행·반복, /results는 기존 통계, /audit는 작업 감사, /download는 요약ZIP이다. /pause·/resume·/cancel은 expected_revision과 Idempotency-Key가 필수다. /reports는 run_id로 별도 보고서 작업을 등록한다. /runs/{rid}는 확정 체크포인트를 메모리로 복사해 기존 summarize로 현재 주문/월별/능력을 조회하고, /runs/{rid}/trace?order=...는 기존 추적 서비스를 사용한다. 상세는 openapi.json.

키 범위는 인증 사용자+작업(생성은 전체 생성 경로)+동작+키다. 같은 입력은 원래 영수증을 replay하며 다른 입력은409다. 키와 payload의 해시만 저장한다. worker는 키와 무관하게 마지막 업무 포인터로 복구한다. revision은 제어/claim/상태 전이 시 증가하며 매일·heartbeat에는 증가하지 않는다. 오래된 제어는 JOB_CONFLICT409, 잘못된 전이는 JOB_TRANSITION409다. 일별 진행 변경은 제어 revision과 다른 개념이다.

접근 감사의 run_id 필드는 v7 job 경로에서 job ID를 담는다. 작업 감사는 인증 사용자/역할/request_id/키 지문/attempt를, 자동 실행은 worker:ID를 기록한다. 정상 업무 문서·원장은 기존 추적 구조를 유지한다. 비밀번호·토큰·원시 키를 결과에 넣지 않는다.

## 결과와 통계

반복 집계는 success/failed/cancelled/unexecuted/in_progress가 전체를 분할한다. cancelled는 시작했으나 미완료인 취소 반복이고, 시작 전 반복은 unexecuted다. 전체 작업이 취소됐다는 상태와 개별 반복의 미실행을 구분한다. committed_days/total_days는 모든 예정 반복의 달력 일수, success/total_runs는 성공 반복이다. 오류·취소를 성공으로 세지 않는다.

기존 statistics_report의 성공 조건부 평균·중앙값·범위·nearest-rank 분위수·대응 차이를 재사용한다. 취소/미실행을0으로 넣지 않는다. cash_shortfall_rate 분모는 관측된 업무 결과(ok/cash_shortfall/planning_impossible)이며 기술 오류/취소/미실행은 제외하고 outcome_sample을 표시한다. 납기 지연 발생 비율은 성공 반복을 분모로 한다. 실제 납기율 분모는 출하 완료 주문이며 기말 미완료/납기초과는 별도로 남긴다.

paired 차이는 같은 rep의 양쪽 성공·비결측 표본만 포함하며 n을 표시한다. completed가 아닌 통계는 잠정/부분 결과다. 반복10회는 학습용이며 정밀 예측을 뜻하지 않는다. 설비투자비·고정급을 추가하지 않아 ROI는 계산하지 않는다.

## 보고서·제약

보고서 작업은 동일 worker가 우선 처리한다. 등록 순간이 아니라 **worker가 보고서 생성을 시작할 때의 확정 체크포인트**를 읽고 through를 기록한다. 원본을 메모리로 복사해 기존 export_live·summarize를 호출하며 run_live는 호출하지 않는다. CSV·원장 DB 복사본·입력·요약을 ZIP으로 확정한 뒤 artifact 포인터를 공개한다. API는 파일을 내려받을 뿐 상세 생성을 기다리지 않는다. 요약ZIP 생성/큰 조회는 동기이며 대규모 페이지네이션·용량 최적화는 후속이다.

보고서 대기열은 연간 작업보다 우선한다. 연간 작업은 FIFO로 하루씩 처리하며 공정한 다중 작업 시분할은 보장하지 않는다. 초기화·보고서는 한 안전 단위라 하루 처리보다 오래 걸릴 수 있다. 이전 API/포털 pending 복구·로컬 인증 제약은 v6 문서를 따른다.
