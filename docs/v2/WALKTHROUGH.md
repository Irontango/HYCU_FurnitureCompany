# 6주 동안 ABC 가구를 운영해보기

## 1. 첫날 계획만 보기

```bash
python run_v2.py --reset --until 2027-01-18
```

고객3곳의 주문3건이 접수된다. `output/multi_reports/order_plan_history.csv`의 버전1에서O01은1/22, O02는1/26, O03은1/28 완료 계획이다. 조립능력120분/일 때문에 이미 일부 주문은 늦는다. `material_projection.csv`에는 부족 자재가 구매제안으로 충당된다. `purchase_proposals.csv`의 제안은 실제 발주로 전환됐지만 아직 입고하지 않아 구매 관련 재고·분개는 발생하지 않았다.

## 2. 공급사 지연을 반영하기

```bash
python run_v2.py --resume --until 2027-01-19
```

S02의1월18일 발주 입고가1/20→1/27로 지연된다. 버전2는 당시 알려진 지연만 반영한다. O01은 초기재고가 있어서 그대로이고 O02·O03은 그 발주에 연결된 다리가 필요하다. plan_changes의 DIRECT_MATERIAL과 delay_notices를 같이 확인한다. 고객 약속납기는 바뀌지 않는다.

## 3. 새 주문이 들어오면

```bash
python run_v2.py --resume --until 2027-01-25
```

O04·O05·O06이 각자의 접수일에 추가된다. 미리 존재하지 않았던 주문이다. 이제 계획 버전은5개다. 이미1/20 조립을 시작한O01의 남은 일정은 신규 주문으로 이동하지 않았다. 기존 확정 자재예약도 다른 주문이 빼앗지 않는다.

execution_queue에서 superseded는 실행 전에 교체한 명령, done은 실제 거래까지 완료한 명령이다. 과거 명령은 지우지 않는다. reservations_current는 작업을 시작한 자재할당을 consumed로 표시하며, 예약 이력은 각 버전 당시의 상태다.

## 4. 월말 재공을 확인하기

```bash
python run_v2.py --resume --until 2027-01-31
```

1월에는O01과O04만 출하되어 매출900,000원, 매출원가480,000원, 이익420,000원이다. O02재공488,000원+O03재공408,000원+O05재공408,000원=1,304,000원이 남는다. O06용 자재240,000원은 아직 원자재이다. 월별 시산표와 재고 원장을 함께 읽으면 제조비가 발생한 달과 매출원가가 인식되는 달의 차이를 볼 수 있다.

## 5. 끝까지 실행하기

```bash
python run_v2.py --resume
python run_v2.py --resume
```

첫 명령으로2/28까지 생산·출하·결제·결산이 끝나고, 다음 명령은 신규 이벤트0건이다. O01을 제외한5건이 늦게 출하되며 지연은 숨기지 않는다. 최종 누적 매출4,400,000원, 원가2,288,000원, 이익2,112,000원이다. 현금12,532,000원, 설비순액580,000원으로 자산13,112,000원이다.

## 6. 변경 원인과 능력 보기
plan_changes는 변경의 직접 연결과 파급을 구분한다. order_plan_history는 MATERIAL/CAPACITY/LEAD_TIME을 보여준다. capacity는 능력과 부하를, version_plan_vs_actual은 과거 계획과 현재 실적의 날짜 차이를 보여준다. 일·주·월은 같은 데이터를 다른 단위로 집계한 것이므로 함께 합산하지 않는다.

주 시나리오의 첫 지연은O02/O03에 직접 연결된다. 별도 테스트는 각자 다른 자재 발주를 가진T1/T2/T3를 사용해, T1의 입고만 늦어도T2의 조립일이 능력 충돌로 바뀌고T3는 그대로인 경우를 확인한다. 상세 계산은 docs/HAND_CALCULATIONS.md에 있다.

## 7. 원본 회귀검증과 실험

```bash
python -m abc_furniture run --reset
python -m unittest discover -s tests -v
python tests/generate_validation.py
```

기존 단일 주문의 매출2,750,000원·연간이익1,220,000원은 그대로다. 복수 주문의2,112,000원과 비교해 같은 실험으로 해석하면 안 된다. 다른 수요·능력을 실험하려면 multi_order.json을 복사하고 별도 DB·보고서 경로로 실행한다. 원본 실행DB에 바뀐 시나리오를 resume하지 않는다.
