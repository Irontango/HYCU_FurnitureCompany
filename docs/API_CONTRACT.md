# v7 적용 범위

v7은 연간 작업 API를 추가했다. 아래는 v6 계약의 보존 설명이며, 연간 API 미구현이라는 당시 설명은 v7에서 대체된다. 신규 경로·키 범위·복구는 JOB_CONTROL.md와 openapi.json을 우선 참조한다.

# API 계약·멱등성·동시성

상세 스키마는 `openapi.json`과 실행 중 `/docs`. 모든 업무 경로는 Bearer 세션을 요구한다. JSON 입력은 extra=forbid이며 날짜·양의 정수 수량·참조·상태는 입력 모델과 기존 엔진이 검증한다. 조회 읽기 모델은 기존 ChangeStore.view 결과다. Envelope.data는 기존 읽기 모델을 그대로 담는 유연한 스키마(Any)이며 세부 표 필드는 `change_view.py`를 참조한다. 로그인/User/명령 입력/공통 오류/Envelope는 명시적 Pydantic 모델이다.

|메서드·경로|기능|
|---|---|
|POST /auth/login, /auth/logout|로그인·로그아웃|
|GET /auth/me|현재 사용자·역할|
|GET /runs, /runs/{rid}|실행 목록·상세|
|GET /runs/{rid}/view?asof=YYYY-MM-DD|주문·계획·예약·구매·원가·회계·실적|
|POST /runs/{rid}/requests|변경/취소 초안 생성|
|POST /runs/{rid}/requests/{cid}/{동작}|submit/withdraw/analyze/approve/reject|
|POST /runs/{rid}/advance|다음 달력 하루 진행|
|GET /runs/{rid}/audit?asof=...|업무·인증 명령·접근 이력|
|GET /runs/{rid}/export?format=zip 또는 orders_csv|기존 보고서·실행 DB 복사본 또는 주문 CSV|

업무 명령은 `Idempotency-Key` 헤더(1~128 printable ASCII, 공백 제외)와 body의 `expected_revision`이 필수다. 예: `{expected_revision:0,order:"R1",action:"change",patch:{quantities:{"R1/10":6}},reason:"추가 수량"}`. 실제 올바른 JSON 호출은 `examples/api_workflow.py` 참조. 역할 없는 사용자는 재시도도 거절한다.

## 영수증과 충돌

키 범위는 **인증 사용자 + 실행 ID + 동작(요청 ID 포함) + 키**다. 같은 키라도 다른 사용자/실행/동작은 독립이다. 입력 전체(expected_revision 포함)를 canonical JSON SHA-256으로 저장한다. 같은 범위 키+동일 입력은 원래 결과를 `replayed:true`로 반환하고 추가 리비전을 만들지 않는다. 다른 입력은 409 IDEMPOTENCY_CONFLICT다. 새 상태에서 새 명령을 보내려면 새 키를 사용한다. 성공한 영수증은 이 실행의 리비전과 함께 보존하며 자동 만료시키지 않는다. 실패한 업무는 성공 영수증이 없으므로 같은 키로 다시 시도할 수 있다.

응답 유실 후에는 **원래 body와 원래 키**를 재전송한다. 먼저 영수증을 찾고 그 다음 expected_revision을 검사하므로 이미 완료된 명령은 오래된 revision이어도 재현된다. 포털은 미확인 명령을 메모리에 보존하고 같은 사용자 재로그인 후 재시도를 제공한다. 브라우저 연결을 잃어 메모리가 사라지면 실행/감사를 조회하여 완료 여부를 확인해야 한다. 서버 영수증은 남지만 포털 pending 상태의 디스크 복구는 제공하지 않는다.

동시 쓰기는 catalog BEGIN IMMEDIATE로 직렬화한다. 두 클라이언트의 같은 승인·같은 키는 한 번 실행 후 replay, 다른 키·같은 revision은 한 번 성공 후 STATE_CONFLICT다. 하루 진행도 동일하다. 입력/승인/계획/큐/영수증은 하나의 새 리비전 발행으로 확정되고 실패 시 이전 포인터를 보존한다.

API expected_revision은 클라이언트가 본 **실행 전체** 상태의 낙관적 동시성 검사다. 기존 분석 상태 해시는 분석에 사용한 주문/공급/계획이 이후 달라졌는지, 기존 주문 버전은 해당 주문 변경 충돌을 검사한다. 이 세 검사는 서로 대체하지 않는다. 승인 때와 적용 직전에 기존 엔진이 자재 투입·미착수·상태 해시/주문 버전·마감 정책을 다시 검사한다.

## 응답·감사

정상 Envelope: data, revision, clock, request_id, replayed. 매 HTTP 요청에 새 X-Request-ID를 부여한다. replay body의 request_id는 원래 확정 명령의 ID이고, 응답 헤더와 접근 감사는 재시도 transport의 새 ID다. 영수증/명령 감사가 원래 명령을, 접근 감사가 각 재시도를 추적한다. 성공 명령 감사의 domain_audit_from/through를 기존 감사 seq와 연결하고 요청→계획 버전→적용 이벤트→문서→분개를 따라간다. API 요청 생성의 change_id는 결과에서 기록한다.

과거 조회는 기존 불변 일별 스냅샷을 읽는다. 그 날짜의 업무/명령 감사만 반환하고, wall-clock 접근 감사는 과거 asof에서 비워 미래 접근 이력을 섞지 않는다. 과거 조회 Envelope.revision은 동시성에 쓰는 **현재** 실행 리비전이며 과거 업무 시각과 구분한다. export는 현재 실행 결과만 지원한다.

오류: `{error:{code,message},request_id}`. 401 AUTH_REQUIRED/SESSION_INVALID/INVALID_CREDENTIALS, 403 FORBIDDEN/NOT_OWNER/SELF_APPROVAL, 404 NOT_FOUND, 409 STATE_CONFLICT/IDEMPOTENCY_CONFLICT/STALE_ANALYSIS/INVALID_TRANSITION/LEGACY_REQUEST_READONLY, 422 INVALID_INPUT/IDEMPOTENCY_KEY_REQUIRED/BUSINESS_BLOCKED, 429 LOGIN_RATE_LIMIT, 500 INTERNAL_ERROR. 모르는 경로/메서드는 HTTP_404/405. 내부 예외·검증 입력값을 그대로 돌려주지 않는다. 포털은 연결 실패(status 0), 세션, 권한, 충돌, 업무 차단을 코드와 문구로 구분한다.

연간/몬테카를로 작업 생성 API·실행 생성 API·사용자 관리 API는 없다. 각 운영 실행은 로컬 초기화/가져오기로 준비한다. 다중 프로세스·분산 잠금·외부 공개 API는 범위 밖이다.
