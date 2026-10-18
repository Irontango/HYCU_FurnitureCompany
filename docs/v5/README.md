# ABC 가구 v5 — 주문 변경·취소, 승인과 감사 추적

책상 두 종류를 만드는 회사의 ERP·MES 학습 프로젝트입니다. v1~v4의 단일 주문·자동계획·회계·연간 운영·몬테카를로와 기존 화면을 유지하고, **요청 → 영향 분석 → 승인 → 다음 근무일 적용 → 감사 추적**을 추가했습니다.

## 설치와 실행

Python 3.11 이상. 이번 검증은 Python 3.12 환경입니다. 기존과 같은 Streamlit·pandas·Altair를 사용하며 추가 외부 의존성은 없습니다. 업무·CLI는 표준 라이브러리로 실행합니다.

```bash
python -m venv .venv
# macOS/Linux
source .venv/bin/activate
# Windows cmd: .venv\Scripts\activate
python -m pip install -r requirements.txt
python run_dashboard.py
```

http://127.0.0.1:8501 에 접속하세요. VS Code에서 ZIP 안의 `abc_furniture_v5` 폴더를 여세요. 서버는 localhost 전용입니다.

## 첫 실습

왼쪽 **주문 변경·승인** 화면을 선택하세요. 포함된 A~G 실행을 선택하면 완료/대기 상태와 감사 자료를 확인할 수 있습니다. ‘독립 검증 사례 생성’은 별도의 새 실습을 만듭니다. 기존 수주·납기 화면의 **변경·취소 운영 복사본 만들기**로 실제 진행 DB를 보존한 운영 분기를 만들 수도 있습니다. 최초 복사 이후 변경은 그 운영 DB 안의 미래 업무 이벤트로 처리하며 시나리오 JSON을 고쳐 과거를 다시 실행하지 않습니다.

새 사례의 주문 R1은 기본형4대, R2는2대, 약속 납기는 모두1월25일입니다. 현재 시계1월18일에서 R1 수량을6대로 요청하려면 다음을 입력합니다.

```json
{"quantities":{"R1/10":6}}
```

사유·요청자를 입력하고 생성 → 제출 → 영향 분석 → 다른 실습 사용자로 승인을 누르세요. 승인만으로 실제 주문·재고·회계가 변하지 않습니다. 진행 목표일을1월19일로 바꾸고 **변경 운영 진행**을 눌러 적용하세요. 실제 적용 결과는 상태 applied, 적용 이벤트와 계획 버전으로 확인합니다.

전체 취소는 종류 cancel, JSON `{}`입니다. 납기 변경은 `{"due":"2027-01-27"}`입니다. 수량은 양의 정수이며 제품 변경·부분 취소·생산 착수 후 변경은 차단합니다. 사용자 이름은 실습용 표시이며 인증/권한 시스템이 아닙니다.

## CLI: 화면과 같은 서비스

```bash
python run_changes.py create
python run_changes.py request --id <운영ID> --order R1 --action change --patch '{"quantities":{"R1/10":6}}' --reason 추가수량 --actor sales
python run_changes.py submit --id <운영ID> --request <요청ID> --actor sales
python run_changes.py analyze --id <운영ID> --request <요청ID> --actor planner
python run_changes.py approve --id <운영ID> --request <요청ID> --actor manager
python run_changes.py advance --id <운영ID> --until 2027-01-19
python run_changes.py view --id <운영ID> --asof 2027-01-18
python run_changes.py export --id <운영ID>
```

Windows cmd의 JSON 인자는 바깥 큰따옴표와 내부 이스케이프를 사용하세요: `--patch "{\"quantities\":{\"R1/10\":6}}"`.

`reject`·`withdraw`에는 `--reason`이 필요합니다. `--root`는 기본 change_runtime을 바꿉니다. `--token`을 주면 동일 요청의 생성·상태 처리에 멱등성을 적용합니다. 같은 토큰의 다른 입력은 거절합니다. 토큰 없이 이미 끝난 상태 전이를 반복하면 오류로 차단하며 중복 변경을 만들지 않습니다.

실제 DB에서 운영 분기 생성:

```bash
python run_changes.py fork --scenario <원본scenario.json> --database <원본현재DB경로>
```

v1 고정 일정은 원형대로 보존합니다. v5 변경 운영은 자동계획 live 모드만 허용하며 v2·v3 또는 v4 연간 live 실행의 체크포인트를 복사할 수 있습니다. 종료일까지 완료한 실행에서는 기간을 넘어 적용할 수 없습니다. v4 연간 현재 DB는 experiments.sqlite3의 dbfile로 식별하며, 최초 빈 simulation.sqlite3와 혼동하지 마세요.

## 보존·적용·조회

- 요청·분석·반려·철회는 **업무 원장 테이블을 변경하지 않습니다**. 같은 운영 DB의 별도 workflow 테이블에는 상태와 감사 기록을 남깁니다. 파일 전체가 바뀌지 않는다는 뜻은 아닙니다.
- 분석은 메모리 복사본에서만 실행합니다. 변경 후 예상 주문금액은 실제 매출이 아닙니다.
- 분석일/승인일은 현재 완료된 시계, 적용일은 다음 근무일입니다. 미래 신규 주문·통지는 예측하지 않습니다.
- 적용일의 신규 주문·통지를 먼저 접수한 뒤 업무 상태 해시를 재검증합니다. 변했으면 needs_reanalysis로 차단합니다. 기존 계획으로 그날 정상 운영은 계속됩니다.
- 승인된 요청 하나의 주문·예약·계획·대기열·상태·감사 기록은 한 업무 트랜잭션으로 처리합니다.
- 원 수주와 이벤트 payload는 덮어쓰지 않습니다. 현재 주문행/작업지시는 projection이며 변경 문서에 before/after와 이력을 보관합니다.
- 과거 조회는 해당 날짜의 마지막 불변 리비전으로 읽습니다. 날짜 내 시각 단위 조회는 제공하지 않습니다. 운영 복사본 생성 이전은 원본 실행에서 조회합니다.
- 중단하면 같은 실행 ID로 재개합니다. 하루 단위 체크포인트가 보존되고 실패한 날의 후보는 실제 DB로 확정하지 않습니다.

## 포함된 실제 사례와 보고서

`change_runtime/demo_index.json`: A증가, B감소, C취소, D납기, E착수 차단, F재분석 대기, G충돌 사례. A~D는2월28일까지 실제 운영했습니다. E/G의 차단 사유 파일과 F의 승인/차단 감사 기록도 포함합니다. 기존 runtime·annual_runtime의 v3/v4 결과는 보존했습니다.

각 실행의 reports에 기존 재고·원가·분개·월별 재무 CSV와 다음을 추가했습니다.

- change_requests.csv, change_audit.csv: 상태·승인·분석·적용 이력
- change_links.csv: 요청→주문→작업지시→공급→계획버전→적용 이벤트
- controlled_orders.csv: 원래/현재 납기·수량·취소 상태·계획·실제 출하
- change_state.json: 서비스가 반환하는 전체 조회 결과

CSV는 UTF-8 BOM입니다. 기존 범용 보고서의 주문행 수량은 현재값/취소 원문이 섞일 수 있으므로 취소 여부와 원래 납기는 controlled_orders 및 감사자료를 함께 확인하세요. 연간 v4 통계에는 변경 요청을 주입하지 않으며 종전 입력·결과를 그대로 유지합니다.

## 테스트·검증

```bash
python -m unittest discover -s tests -v
python tests/validate_v5.py
python tests/replay_v4_matrix.py
python tests/http_smoke.py
```

기존85개 테스트 파일은 수정하지 않았습니다. 신규 테스트, A~G 실제 결과, 연간31회 재실행 비교와 기존46항목 검산 결과는 VALIDATION_REPORT.md를 확인하세요. `prepare_changes.py`는 포함된 사례가 있으면 보존하고 재생성하지 않습니다. 종전 v4 설명은 docs/v4, 세부 정책은 docs/CHANGE_CONTROL.md에 있습니다.

## 제약

확정발주는 자동 취소하지 않습니다. 해제된 예약은 다른 미착수 수요가 날짜·공급조건을 만족하면 재사용하고, 없으면 미할당 확정 공급/미예약 재고로 남깁니다. 시작된 주문의 수량/납기/취소는 모두 차단합니다. 일부 행만 시작돼도 전체 주문을 차단합니다.

전체 업무 상태 해시를 보수적으로 비교하므로 관련 없는 거래나 다른 승인 적용도 재분석을 요구할 수 있습니다. 여러 요청의 동시 일괄 승인은 제공하지 않습니다. 로컬 실습 사용자이며 실제 인증·SSO·외부 API·부분출하·반품·환불·착수 후 보상거래는 범위 밖입니다. 동기 실행이며 리비전 보존으로 저장공간이 늘어납니다. 화면 검증 환경 범위는 검증보고서에 구분했습니다.
