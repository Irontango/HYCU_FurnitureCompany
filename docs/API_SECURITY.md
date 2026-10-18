# 권한표와 로컬 인증 정책

|작업|조회자|영업|계획|승인|운영|추가 조건|
|---|---|---|---|---|---|---|
|업무·감사·내보내기|허용|허용|허용|허용|허용|인증 필수|
|변경/취소 요청 생성|금지|허용|금지|금지|금지|미착수·기존 v5 정책|
|제출·철회|금지|허용|금지|금지|금지|본인 요청만|
|영향 분석|금지|금지|허용|금지|금지|허용 상태·미착수|
|승인·반려|금지|금지|금지|허용|금지|자기 승인 금지|
|시뮬레이션 하루 진행|금지|금지|금지|금지|허용|다음 달력 날짜|

역할 ID는 viewer/sales/planner/approver/operator. 복수 역할은 합집합이며 자기 승인 금지가 우선한다. 모든 역할은 조회할 수 있다. 서버가 인증 사용자에서 `api:username` 행위자를 만들고, body의 actor/requester/approver 추가 필드는 422로 거절한다. 이름이 같은 예전 학습용 actor의 요청을 자기 것으로 인정하지 않는다. 가져온 legacy 요청은 API 변경 금지이며 신규 요청으로 실습한다. 사용자 생성·실행 생성/가져오기는 신뢰된 로컬 관리 명령만 제공한다.

## 인증 흐름

브라우저는 localhost Streamlit에 접속한다. 입력한 자격 증명은 Streamlit 서버가 loopback FastAPI 로그인에 전달한다. API는 PBKDF2-HMAC-SHA256 600,000회·사용자별 무작위 16바이트 salt로 검증한다. 해시는 표준 라이브러리 hashlib, 비교는 hmac.compare_digest다. 알 수 없는 사용자도 같은 비용의 dummy 검증을 하고 일반적인 실패 문구를 반환한다. 학습용으로 선택한 방식이며 OWASP의 PBKDF2 권고를 참고했다: https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html

성공 시 32바이트 무작위 opaque 토큰을 반환한다. API DB에는 SHA-256 토큰 해시만 저장한다. Streamlit은 bearer 토큰을 해당 연결의 서버 메모리 session_state에만 보관하고 HTTP Authorization 헤더로 전달한다. 브라우저 cookie/localStorage·URL·파일·보고서에 토큰을 저장하지 않는다. 로그인 폼은 제출 후 비운다. Streamlit 특성상 브라우저 새 연결/서버 재시작에는 재로그인이 필요할 수 있다. API HTTPBearer 계약 참고: https://fastapi.tiangolo.com/reference/security/

세션은 발급 후 30분 절대 만료(활동으로 연장하지 않음), 로그아웃하면 DB에서 revoked 처리한다. API 서버 boot ID가 달라지면 기존 세션은 무효다. 한 worker만 지원한다. 로그아웃 시 API 연결이 끊기면 포털 메모리 토큰만 지우며 서버 세션은 만료/재시작까지 남을 수 있다. 이는 정상 서버 응답을 받은 로그아웃 무효화와 구분한다.

## 시도 제한·로그

60초 내 실패 사용자 bucket 5회 또는 peer 20회부터 429. bucket은 소문자 사용자명 해시, peer는 직접 연결 주소 해시다. forwarded 헤더를 신뢰하지 않는다. 성공 여부와 무관하게 알려진/미지 사용자 실패 문구를 통일한다. localhost 포털 사용자는 같은 peer 제한을 공유한다. 대규모 서비스용 공격 방어나 계정 복구 기능은 아니다.

API 요청 본문·Authorization·비밀번호·토큰·원시 멱등성 키를 로그로 남기지 않는다. 접근 감사에는 사용자·역할·route template·request_id·실행/요청 ID·키 해시·결과 코드만, 기술 로그에는 request_id·route·상태·코드만 남긴다. 업무 감사는 기존 문서·계획·이벤트 연결을 보존한다. 감사 삭제/승인자 수정 API는 없다. 정상/차단 감사는 보존하지만 로컬 파일 관리자에 대한 변조 방지 서명은 구현하지 않았다.

외부 공개·HTTPS 배포·SSO·MFA·기업 IAM·비밀번호 재설정·사용자 관리 UI·보안 인증은 이번 범위 밖이다. localhost 기본 바인딩을 유지한다. API docs/health는 공개되지만 업무 자료는 인증 필수다. ZIP에는 운영 인증 DB를 넣지 않는다.


## v7 작업 권한

작업 조회/감사/다운로드는 모든 인증 역할, 생성/일시정지/재개/취소/상세 보고서 등록은 operator만 가능하다. 같은 회사의 다른 사용자가 만든 작업도 제어 가능하다. 세션과 worker 수명은 독립이다. 상세 JOB_CONTROL.md.
