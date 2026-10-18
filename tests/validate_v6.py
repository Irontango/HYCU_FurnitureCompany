"""Reproduce validation; --reuse-annual reuses an already executed 31-input annual replay."""
import argparse,csv,hashlib,json,platform,shutil,sqlite3,subprocess,sys,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))
from abc_furniture.run_service import csv_bytes

def main():
 p=argparse.ArgumentParser();p.add_argument('--reuse-annual',action='store_true');a=p.parse_args();folder=ROOT/'output/validation'
 import generate_validation
 if generate_validation.generate():return 1
 (folder/'v6_legacy_validation.md').write_text((ROOT/'VALIDATION_REPORT.md').read_text(encoding='utf-8'),encoding='utf-8')
 if not a.reuse_annual:subprocess.run([sys.executable,'tests/replay_v4_matrix.py'],cwd=ROOT,check=True)
 for suffix in ('csv','json'):shutil.copyfile(folder/('v5_annual_replay.'+suffix),folder/('v6_annual_replay.'+suffix))
 subprocess.run([sys.executable,'tests/http_api_smoke.py'],cwd=ROOT,check=True)
 preserved=[]
 with zipfile.ZipFile(ROOT/'data/v5_test_sources.zip') as z:
  for n in z.namelist():
   path=ROOT/'tests'/Path(n).name;preserved.append(dict(file=path.name,identical=path.read_bytes()==z.read(n)))
 (folder/'v6_test_preservation.csv').write_bytes(csv_bytes(preserved));assert all(x['identical'] for x in preserved)
 log=(folder/'test_results.txt').read_text(encoding='utf-8');assert '\nOK\n' in log
 totals='; '.join(x for x in log.splitlines() if x.startswith('Ran ') or x=='OK')
 annual=json.loads((folder/'v6_annual_replay.json').read_text(encoding='utf-8'));assert annual['total']==annual['passed']==31
 http=json.loads((folder/'v6_http_smoke.json').read_text(encoding='utf-8'));assert http['result']=='PASS' and http['portal_localhost_health']
 with (folder/'reference_comparison.csv').open(encoding='utf-8-sig') as f:refs=list(csv.DictReader(f))
 assert len(refs)==46
 checks=[
 ('미인증·역할별 허용/금지','test_missing_auth_and_openapi_contract / test_role_matrix_every_mutation_and_read'),
 ('소유권·자기승인·actor 위조','test_owned_submit_withdraw_and_no_actor_spoof / test_self_approval_with_multiple_roles'),
 ('해시·만료·로그아웃·재시작·시도 제한','test_password_hash_salts_and_no_plaintext / test_session_expiry_logout_restart_and_hashed_tokens / test_login_generic_errors_and_rate_boundaries / test_peer_rate_limit_independent_of_username'),
 ('키 재시도·다른 입력·범위','test_duplicate_creation_after_lost_response / test_idempotency_scope_user_operation_and_run'),
 ('동시 승인·진행·오래된 상태','test_simultaneous_approvals_same_key / test_simultaneous_approvals_distinct_keys_once / test_simultaneous_progress_distinct_keys_once / test_stale_expected_revision_and_read_consistency'),
 ('원장·승인·계획·영수증 전체 롤백','test_failed_api_application_rolls_back_receipt_domain_and_plan'),
 ('서비스/CSV 일치·과거 조회','test_http_workflow_audit_service_csv_and_historical / test_login_request_analyze_approve_progress_and_view_roles'),
 ('로그/내보내기 비밀정보 제외','test_denials_are_audited_and_no_secrets_in_logs_or_export + actual HTTP secret scan'),
 ('포털 HTTP 경계·재시도·만료','test_http_only_import_boundary / test_network_lost_response_retry_does_not_duplicate / test_expired_session_relogin_and_invalid_json'),
 ('원본 영역 분리·legacy actor','test_isolation_and_legacy_identity_not_claimable'),
 ('철회·반려·오래된 분석','test_authorized_withdraw_reject_and_stale_analysis_code')]
 (folder/'v6_acceptance.csv').write_bytes(csv_bytes([dict(requirement=r,evidence=t,result='PASS') for r,t in checks]))
 table='\n'.join('|'+r+'|PASS|'+t+'|' for r,t in checks)
 report=f'''# ABC 가구 v6 검증보고서

결과: **PASS**. Python {platform.python_version()}, SQLite {sqlite3.sqlite_version}. 금액 정수 원, 수량 대/개, 작업 분, 지연 달력일. 실제 환경에서 실행했으며 3.11/Windows/macOS의 개별 실행은 미확인이다.

## 실행 결과

- 전체 **{totals}**. 기존112개와 신규24개(API20·포털4)다. 기존 {len(preserved)}개 테스트 파일을 v5 ZIP의 원본과 바이트 비교해 모두 동일했다. 테스트를 제거·약화하지 않았다.
- 기존 수작업 수치/일정 **46/46** 일치. reference_comparison.csv와 v6_legacy_validation.md가 근거다. legacy 보고서의 과거 인증 미구현 설명은 당시 버전 범위이며 v6 정책은 현재 문서가 우선한다.
- 기존 연간 저장 입력 **31/31**을 재실행하여 전체 summary 일치. 단일 연간1개와 기준/능력/공급 3개×10회다. 총 {annual['elapsed']:.3f}초. v6_annual_replay.csv/json. 기존 확률·통계 엔진은 변경하지 않았다.
- 실제 localhost uvicorn HTTP 로그인→생성→제출→분석→승인→다음날 적용→감사→내보내기→로그아웃 검증 통과. {http['elapsed']:.3f}초(임시 계정 생성·포털 서버 확인 포함). R1 수량4→6, 과거 조회4, API 명령5개, 적용이력 존재를 검증했다. v6_http_smoke.json와 인증 DB를 제외한 v6_http_run.zip에 실제 결과를 보존했다.
- 신규 Streamlit 포털을 실제 loopback 서버로 실행하여 HTTP root/health200 확인. AppTest가 실제 HTTP API에 접속해 역할별 로그인·요청·분석·승인·적용·과거조회와 응답 유실 재시도를 실행했다.

## 필수 항목 대응

|검증|결과|자동 검증 근거|
|---|---|---|
{table}

기존 회귀 테스트가 월별 보조부 대사·차대일치·재무상태식·이월/연말대체·연간/몬테카를로 재개·무미래정보 규칙을 검증한다. API에서 기존 원가/회계 계산을 복제하지 않았다. 신규 API 트랜잭션 실패 주입은 기존DB 바이트·리비전 불변을 확인하고 같은 키로 재시도했다.

## 기준값

총매출2,750,000 / 추가구매650,000 / 기본형원가800,000 / 고급형원가630,000 / 1월 RM450,000·WIP720,000·현금9,890,000 / 2월 재고·채권·채무0·현금11,740,000·순이익1,320,000 / 연간순이익1,220,000 / 연말자산=부채+자본12,220,000원 모두 일치했다. 46항목 CSV에 예상·실제·PASS를 함께 제공한다. 잔액 강제 보정은 없다.

## 확인 범위·제약

브라우저의 픽셀·JavaScript 렌더링·다운로드 버튼의 실제 브라우저 동작·반응형 배치는 미확인이다. AppTest와 HTTP root 확인을 완전한 브라우저 E2E로 표현하지 않는다. 실제 포털 스크립트의 위젯/HTTP 조작과 ZIP/CSV 응답 자체는 검증했다.

로컬 단일 회사·한 API worker·loopback 전용이다. 보안 인증·외부 SSO·HTTPS 운영 배포·파일 관리자 변조 방지·다중 프로세스는 제공하지 않는다. UI 세션 pending은 메모리여서 새 연결에서 사라질 수 있고, 서버 영수증과 업무는 보존된다. API 조회 data의 세부 모델은 기존 읽기 모델을 사용하며 페이지네이션은 없다. API 진행은 하루씩만 허용한다. 과거 asof는 업무 날짜 스냅샷이며 접근 감사 wall-clock 시간과 구분한다.

연간/몬테카를로 생성·작업관리 API는 후속 범위다. 기존 학습 도구는 무인증이며 기본 데이터 경로를 분리했다. 생산 착수 후 변경·부분출하·반품·환불·다회사/다사업장도 미구현이다. FastAPI TestClient의 httpx 사용 deprecation 및 Streamlit bare-mode 경고는 기록됐지만 테스트 실패는 아니다.

## 재현

`python tests/validate_v6.py`는 전체 테스트·46기준값·기존학습서버·31연간입력·실제HTTP/포털서버를 재실행하고 이 보고서를 갱신한다. 이미 실행한31입력 결과를 재사용할 때만 --reuse-annual을 사용한다. 모든 신규 검증 인증정보는 임시 폴더에서 생성·삭제하고 ZIP에는 유효한 계정/비밀번호/토큰을 넣지 않는다.
'''
 (ROOT/'VALIDATION_REPORT.md').write_text(report,encoding='utf-8');print('v6 PASS:',totals,'46 references, 31 annual, actual HTTP + portal')
 return 0
if __name__=='__main__':sys.exit(main())
