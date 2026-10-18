# v6 구조와 데이터 흐름

신규 인증 포털 → HTTP → FastAPI → ApiChangeStore → 기존 ChangeStore/ChangeEngine → 기존 계획·업무·회계 엔진 → SQLite 불변 리비전이다. 화면·API에 BOM·원가·회계 계산을 복제하지 않았다.

|모듈|역할|
|---|---|
|api_security.py|사용자 해시, opaque 세션, 로그인 제한, 접근 감사/기술 로그|
|api_app.py|엄격한 입력 모델, 인증·역할·소유권, 오류 계약, 조회/명령 경계|
|api_service.py|기존 Store 확장, 상태 CAS, 멱등성 영수증, 인증 명령 감사, 하루 진행|
|portal_client.py|표준 라이브러리 HTTP 클라이언트, loopback 제한, 오류 분류|
|portal_app.py|권한별 조작과 기존 읽기 모델 표시; DB 직접 접근 없음|
|init_api.py|신뢰된 로컬 계정 생성·새 실행·원본 보존 가져오기|
|change_service.py 이하|v5 변경·분석·적용 및 기존 생산/회계 계산|

## 저장 경계

`api_runtime/auth.sqlite3`는 사용자·세션 해시·로그인 제한·HTTP 접근 감사·최소 기술 로그를 저장한다. 업무 데이터는 `api_runtime/business/`의 기존 catalog와 불변 실행 리비전에 저장한다. API 성공 명령의 `api_receipts`와 `api_command_audit`는 업무와 같은 리비전 안에 들어간다. 인증 DB와 업무 DB의 서로 다른 트랜잭션을 하나의 금융 트랜잭션이라고 주장하지 않는다. 차단/조회 기록은 인증 DB에 남고, 업무 롤백 시에도 차단 이력은 보존된다.

업무 변경 시 catalog `BEGIN IMMEDIATE`로 직렬화하고 현재 DB를 메모리에 복사한다. 영수증 조회 → expected_revision 검사 → 기존 업무 서비스 → 영수증·명령 감사 삽입 → 새 DB 발행 → catalog 포인터 확정 순서다. 실패하면 이전 확정 포인터와 원장은 그대로다. 중간 파일이 생겨도 catalog에서 보이지 않으며, 무효 파일이 업무에 사용되지 않는다. 조회·내보내기도 catalog 잠금을 사용하여 반환 데이터와 리비전의 일관성을 유지한다. SQLite 특성상 쓰기를 직렬화하므로 대규모 동시 사용에 적합한 구조는 아니다.

업무 엔진의 내부 원자성과 리비전 발행을 함께 사용한다. API 응답 유실 후 재시도는 확정 영수증을 반환한다. transport 접근 감사와 동일 명령의 원래 request_id 연결은 API_CONTRACT를 참조한다.

## 기존 코드 변경

기존 `ChangeStore.advance` 안의 하루 처리 코드를 `advance_day`로 추출했다. 기존 CLI와 API가 동일한 적용 이벤트 생성·실행을 호출한다. API는 한 명령으로 다음 달력 하루만 처리하여 하루 스냅샷과 멱등성 확정을 일치시킨다. 근무일 선택·다음 적용 가능일 판단은 기존 엔진에 남는다. 기존 CLI의 기간 진행은 유지한다. 기존 업무·계획·회계·연간·통계 수식은 변경하지 않았다.

## 데이터 모델 추가

`users`(username PK, salt, password_hash, roles, enabled), `sessions`(token_hash PK, username, expires, boot, revoked), `login_attempts`(시간·사용자/peer 해시·실패 여부), `access_audit`, `technical_log`를 인증 DB에 추가했다. 업무 리비전에는 `api_receipts`(범위 키 해시 PK, payload_hash, 결과 JSON), `api_command_audit`(request_id, 사용자·역할, 동작, 키 지문, 요청 ID, domain audit seq 범위, revision)를 추가한다. 기존 요청·계획·문서·원장 스키마는 유지한다.

기존 학습 도구는 별도 기본 경로를 사용한다. 이 분리는 로컬 실습 중 우회 수정을 방지하는 기본값이며, 파일 소유자에 대한 보안 샌드박스는 아니다. API 루트와 학습 영역의 포함/상위 경로 겹침도 거절한다.
