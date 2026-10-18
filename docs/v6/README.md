# ABC 가구 v6 — 업무 API와 역할별 권한

Python 3.11 이상. v1~v5 계산 엔진과 CLI·학습 화면을 보존하고, 별도 운영 복사본을 HTTP API와 인증 포털로 다룬다. 금액은 정수 원이다.

## 설치·초기화

이 폴더를 VS Code에서 연다. Python 가상환경을 활성화한 후:

```bash
python -m pip install -r requirements.txt
python init_api.py users --generate
python init_api.py demo
```

users는 viewer/sales/planner/approver/operator 계정을 만든다. 생성 비밀번호는 터미널에 **한 번만** 표시한다. 파일·화면 캡처·공유 로그로 보관하지 않는다. `--generate`를 빼면 getpass로 직접 입력한다(12~128자). ZIP에 계정 DB·유효 비밀번호·세션은 없다. 같은 사용자명 재생성은 덮어쓰지 않고 실패한다. 복수 역할 계정은 별도로 `python init_api.py users --username teamlead --roles sales,approver`로 만든다. 자기 승인은 여전히 금지된다.

## 실행

서로 다른 터미널에서:

```bash
python run_api.py
python run_portal.py
```

API http://127.0.0.1:8000 · OpenAPI http://127.0.0.1:8000/docs · 인증 포털 http://127.0.0.1:8502. 기본 API 영역은 `api_runtime/`, 기존 학습 데이터와 겹치는 경로는 차단한다. API는 한 프로세스·한 worker로 실행한다. 서버 재시작하면 재로그인한다.

기존 무인증 학습 화면은 별도 명령 `python run_dashboard.py`(8501)이다. 이 화면은 인증 운영 포털이 아니다. 기존 CLI는 그대로 지원한다:

```bash
python -m abc_furniture run --reset
python run_v2.py --reset
python run_changes.py --help
python run_annual.py --help
```

이 CLI의 reset은 해당 **학습 영역**을 초기화한다. API 영역을 초기화하지 않는다. 운영 중단 후 API를 같은 폴더에서 다시 실행하면 업무 리비전·대기 요청·멱등성 영수증은 유지된다. 사용자·실행을 다시 초기화할 필요가 없다. 포털은 저장된 운영 실행을 다시 연다. 새 브라우저 세션에서는 로그인한다.

기존 운영 사례 가져오기는 관리 터미널에서만 수행한다. 원본을 보존한 복사본을 만든다:

```bash
python init_api.py import --scenario /absolute/scenario.json --database /absolute/immutable_revision.db
```

임의 파일 가져오기 HTTP API는 없다. 원본의 학습용 사용자 요청은 조회 전용이며, 신규 API 요청의 `api:사용자명`과 구분한다.

## 검증·실습

```bash
python -m unittest discover -s tests -v
python tests/http_api_smoke.py
python tests/replay_v4_matrix.py
python examples/api_workflow.py
```

마지막 예제는 실행 ID와 역할별 사용자명·비밀번호를 대화형으로 입력하며 비밀번호·토큰을 출력하지 않는다. `WALKTHROUGH.md`에 화면 실습이 있다. 실제 테스트 수·비교값은 `VALIDATION_REPORT.md`, `output/validation/`을 참고한다. CSV는 UTF-8 BOM이다.

## 범위

조회·변경/취소 요청·제출·영향 분석·승인/반려/철회·하루 진행·감사·내보내기를 제공한다. 인증 포털은 HTTP만 사용한다. 연간 실험·몬테카를로의 신규 API는 제공하지 않으며 기존 기능은 학습 도구에 남는다. 로컬 단일 회사 실습용 인증이다. 외부 공개·SSO·기업 IAM·다중 worker를 지원한다고 주장하지 않는다. 운영체제의 파일 접근권한을 가진 관리자가 직접 DB를 여는 것까지 통제하지 않는다.

권한·세션: `docs/API_SECURITY.md` · 계약·동시성: `docs/API_CONTRACT.md` · 저장 OpenAPI: `docs/openapi.json`. 기존 문서의 버전별 내용은 `docs/v1`~`docs/v5`에 보존한다.
