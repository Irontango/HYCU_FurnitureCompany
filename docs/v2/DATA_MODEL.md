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
