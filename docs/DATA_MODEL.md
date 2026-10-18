# 논리 데이터 모델 초안
물리 DB 설계 전 초안. 모든 거래는 company_id, document_id, status, business_date, created_at, version을 가진다. 영속 ID와 사람이 읽는 문서번호는 분리한다.

|개체|주요 필드·관계|
|---|---|
|item|id, code, type(raw/finished), unit|
|bom_version / bom_line|product_id, effective_from/to, component_id, quantity; 승인버전 고정|
|partner / payment_terms|customer/supplier, lead_days, due_days, calendar_rule|
|work_center / routing_operation|daily_capacity_minutes, product_id, sequence, minutes_per_unit|
|calendar|date, is_workday, year_month, iso_week|
|sales_order / sales_order_line|customer_id, product_id, qty, price, promised_date|
|plan_version / schedule_operation|status, demand_line_id, wo_id, work_center_id, date, minutes|
|material_requirement|wo_id, component_id, qty, need_date, bom_version_id|
|reservation / demand_supply_allocation|demand_id, stock_lot_id 또는 supply_line_id, qty, state|
|purchase_order / purchase_line|supplier_id, item_id, qty, expected_date, unit_cost|
|goods_receipt / receipt_line|purchase_line_id, qty, actual_date, lot_id|
|work_order / operation_actual / inspection|sales_line_id, product_id, planned_qty, actual_minutes, good_qty, decision|
|inventory_movement|event_id, item_id, lot_id, from/to_location, qty, amount, wo_id|
|cost_entry|wo_id, material/labor/overhead/adjustment, amount, source_event_id|
|shipment / shipment_line|sales_line_id, fg_lot_id, qty, date|
|open_item / settlement|customer/supplier, invoice_source, amount, outstanding, due_date, settlement_date|
|journal / journal_line|source_event_id, account_id, debit, credit, business_date, reversal_of|
|accounting_period|year_month, open/closing/closed, close_version|
|business_event|id, type, source_document_id, idempotency_key, payload_version|

제약: 문서번호·이벤트 중복키 유일. 승인 BOM 적용기간 중복 금지. 전표 2행 이상·합계 차대일치. 재고 음수 금지. 완료·출하·입고 누계가 승인수량을 초과하지 않음. 원전표·역전표 추적. 원자재 수량과 이동평균 금액의 갱신, 업무상태·재고·분개 기록을 동일 트랜잭션으로 처리한다. 계획 재실행은 새 버전으로 대체하고 확정 실적은 변경하지 않는다. 정수 원/분, 금액배부 잔여 원 처리 규칙 필수. 월별 스냅샷은 조회 최적화용이며 재고이동·분개가 원장이다.


# v2 물리 모델 추가
plan_versions, version_slots, version_allocations, purchase_proposals, plan_changes, allocation_changes, queue, delay_notices, daily_runs를 추가했다. 기존plan/allocations/mrp는 현재계획이고 버전별 이력은 불변 보존한다. 자세한 필드·트랜잭션 경계는 ARCHITECTURE.md와 advanced_db.py에 있다.


# v3 추가 사항
runtime/catalog.sqlite3에 runs(id,name,created,scenario_hash,start,end,clock,revision,status,error)와requests(token,payload,result)를 추가했다. 각실행은 별도scenario.json 및 리비전별DB·보고서를 가진다. 도메인 DB 테이블은 기존 구조를 유지한다.


# v4 추가 모델
annual_runtime/experiments.sqlite3: experiments(id,config,cases,created,token), runs(id,experiment,rep,case_name,status,clock,error,elapsed,summary,dbfile). 각 실행은 불변 scenario.json·고유 SQLite 체크포인트·summary.json을 가진다. worker_lock.sqlite3는 진행 직렬화 전용이다. exogenous-반복.json은 계획자가 읽지 않는 공통 잠재 조건 감사자료다. 원장·이벤트·계획 테이블은 기존 구조를 사용한다.


# v5 추가 사항
V5: change_requests(id,order_id,action,patch,reason,requester,status,requested_day,effective,approver,analysis,analysis_hash,order_version,applied_event,plan_version,error), change_audit(seq,request_id,day,wall_time,actor,action,before_state,after_state,detail), change_versions, change_tokens를 업무 DB의 별도 workflow 테이블로 추가한다. control.sqlite3에는 controlled_runs와 controlled_revisions가 불변 DB파일/시계를 가리킨다. 원 주문행/WO는 현재 projection, 원문/변경문서/계획이력/리비전은 이력이다.


## v6 추가

인증 DB users/sessions/login_attempts/access_audit/technical_log와 업무 리비전 api_receipts/api_command_audit 추가. 상세 ARCHITECTURE.md. 기존 금융/제조 테이블 불변.


## v7 추가

jobs/jobs.sqlite3의 jobs·receipts·audit 추가. 연간 experiments/runs와 실행 원장은 기존 모델이다. 두 catalog는 각각 확정되며 연간 catalog를 업무 복구 기준으로 한다. ARCHITECTURE와 JOB_CONTROL 참조.
