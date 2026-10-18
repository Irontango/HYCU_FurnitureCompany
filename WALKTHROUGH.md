# v7 역할별 실습

README대로 사용자·API·포털을 준비한다. 처음에는 worker를 실행하지 않는다.

1. operator로 로그인 → 사이드바 연간 작업 → single 선택. JSON에서 replications1, end를2027-02-05로 바꿔 등록한다. 즉시queued가 보이고 실제 원장 진행일은0이다.
2. 별도 터미널에서 `python run_worker.py`를 실행한다. 포털은2초 polling으로 상태·현재 사례/반복·확정일·heartbeat를 표시한다. 거래가 없는 날도 clock이 전진한다.
3. 일시정지를 누르면 pause_requested 후 하루 경계에서paused가 된다. 확정 일수가 멈췄는지 확인한다. 로그아웃해도 작업은 남는다.
4. 다시 로그인해 재개한다. worker가 없으면queued, 있으면running이다. 앞선 일의 실적·분개를 중복 실행하지 않는다.
5. 완료 후 성공/업무 실패/기술 실패 수를 확인한다. 분포 표본 n과 비교 차이의 대응 n을 확인한다. 미완료 주문·재고·채권·채무는 강제로 청산하지 않는다.
6. 특정 반복을 선택해 주문 ID를 입력하고 문서·자재·원가·분개를 추적한다. 상세 보고서 작업 등록 후 작업 목록에서 report 작업을 선택한다. completed 뒤 ZIP을 다운로드한다. 보고서의 through가 생성에 사용한 확정일이다.
7. comparison을 선택해 반복10회·동일 master_seed로3사례를 실행한다. 기본·조립능력 증대·공급 개선의 차이와 변경 입력을 확인한다. 투자비가 없으므로 ROI로 해석하지 않는다.

## 중단·장애 실습

진행 중 worker를 종료하고 같은 명령으로 다시 실행한다. 잠금이 해제된 새 프로세스만 복구하며 attempt가 증가한다. API를 재시작하면 재로그인이 필요하지만 worker/작업 수명과 무관하다. 두 번째 worker를 동시에 실행하면 중복 실행을 거절한다. heartbeat가 오래됐다는 이유만으로 살아 있는 worker를 자동 대체하지 않는다.

작업 취소는 주문 취소가 아니다. 이미 확정된 원장과 완료 반복은 보존되고 취소된 작업은 재개할 수 없다. 새 작업에 입력을 복사한다. 취소 시 시작하지 않은 반복은 unexecuted, 시작 후 미완료는cancelled로 구분한다. 기술 오류는failed, 현금 부족/계획 불가능은 별도 업무 결과다.

viewer/sales/planner/approver는 작업 조회·감사·다운로드만 가능하다. operator는 다른 운영 담당자가 만든 작업도 제어할 수 있다. 서버가 역할을 다시 검사한다. 주문 변경·자기 승인 금지는 기존 ‘변경 운영’ 영역의 정책 그대로다.

## HTTP 예제

`python examples/jobs_workflow.py`는 getpass 로그인 후 작업 등록·조회·일시정지/재개·결과 다운로드를 실습한다. 별도 worker가 필요하다. 비밀번호·세션을 CLI 인수나 소스에 넣지 않는다. 실제 전체 HTTP·worker 검증은 `python tests/http_jobs_smoke.py`이며 계정은 임시 생성·삭제한다.

브라우저 픽셀·JavaScript 렌더링은 미확인이다. AppTest 위젯 조작과 실제 localhost HTTP/worker 검증 범위는 VALIDATION_REPORT.md에 구분한다. 기존 실습은 docs/v6/WALKTHROUGH.md를 참고한다.
