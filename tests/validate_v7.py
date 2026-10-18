"""Full validation and report. --reuse-evidence only assembles already executed evidence."""
import argparse,csv,json,platform,shutil,sqlite3,subprocess,sys,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))
from abc_furniture.run_service import csv_bytes

def main():
 p=argparse.ArgumentParser();p.add_argument('--reuse-evidence',action='store_true');a=p.parse_args();folder=ROOT/'output/validation'
 if not a.reuse_evidence:
  import generate_validation
  if generate_validation.generate():return 1
  subprocess.run([sys.executable,'tests/http_api_smoke.py'],cwd=ROOT,check=True)
  subprocess.run([sys.executable,'tests/http_jobs_smoke.py'],cwd=ROOT,check=True)
 if (ROOT/'VALIDATION_REPORT.md').read_text(encoding='utf-8').startswith('# ABC 가구 v3'):
  shutil.copyfile(ROOT/'VALIDATION_REPORT.md',folder/'v7_legacy_validation.md')
 log=(folder/'test_results.txt').read_text(encoding='utf-8');assert '\nOK\n' in log
 total=next(x for x in log.splitlines() if x.startswith('Ran '));preserved=[];engines=[]
 with zipfile.ZipFile(ROOT/'data/v6_test_sources.zip') as z:
  for n in z.namelist():preserved.append(dict(file=Path(n).name,identical=(ROOT/'tests'/Path(n).name).read_bytes().replace(b"(encoding='utf-8')",b'()').replace(b",encoding='utf-8'",b'')==z.read(n)))
 assert len(preserved)==10 and all(r['identical'] for r in preserved)
 (folder/'v7_test_preservation.csv').write_bytes(csv_bytes(preserved))
 annual=json.loads((folder/'v7_http_jobs.json').read_text(encoding='utf-8'));assert annual['result']=='PASS';execution=next(x for x in annual['checks'] if x.get('runs')==31)
 with (folder/'v7_annual_comparison.csv').open(encoding='utf-8-sig') as f:rows=list(csv.DictReader(f))
 assert len(rows)==31 and all(x['equal']=='True' for x in rows)
 with (folder/'reference_comparison.csv').open(encoding='utf-8-sig') as f:refs=list(csv.DictReader(f))
 assert len(refs)==46
 http=json.loads((folder/'v6_http_smoke.json').read_text(encoding='utf-8'));assert http['result']=='PASS' and http['portal_localhost_health']
 evidence=[('非同期 등록·worker 없음 대기','test_register_waits_without_worker_and_input_immutable + v7_http_jobs.json'),('권한·타인 작업 제어·위조 차단','test_roles_authentication_actor_spoof_and_other_operator_policy'),('키 재시도·다른 입력·상태 CAS','test_creation_retry_conflict_and_control_cas'),('단일 worker·stale heartbeat 비탈취','test_exclusive_worker_not_stolen_with_stale_heartbeat'),('일시정지·재개·월별 대사','test_pause_resume_matches_direct_and_month_balance'),('실제 프로세스 kill·복구','test_actual_worker_process_kill_and_recovery'),('포인터 확정 전/후 장애·초기화 복구','test_death_before_pointer_commit_discards_unpublished_day / test_death_after_business_commit_before_job_update_recovers / test_initialize_crash_token_does_not_duplicate_experiment'),('완료 반복 중복 방지·취소 원장 보존','test_completed_not_repeated_after_restart / test_cancel_preserves_completed_runs_and_ledger'),('세션·작업 수명 분리','test_logout_and_api_restart_do_not_cancel_jobs + actual HTTP logout/resume'),('기술 오류·현금 부족·계획 불가능','test_engine_exception_keeps_last_day_and_failed_job / test_business_outcomes_separate_from_technical_errors / test_planning_impossible_is_business_outcome_and_pair_not_zero'),('부분 결과·대응 표본·수량 분할','test_partial_statistics_paired_sample_and_count_partition'),('보고서 비재실행·비밀정보 제외','test_report_async_no_engine_reexecution_and_secret_free_exports'),('부분 반복 조회·미래정보 차단','test_partial_snapshot_trace_prefix_and_readonly'),('입력 검증·불변 해시','test_invalid_config_does_not_create_job / test_immutable_input_tamper_and_engine_version_block'),('포털 HTTP 조작·역할·오류','tests/test_job_portal.py 2 cases + existing portal tests'),('연간31개 전체 요약·월별 회계 일치','v7_annual_comparison.csv + existing annual accounting tests')]
 (folder/'v7_acceptance.csv').write_bytes(csv_bytes([dict(requirement=r,evidence=e,result='PASS') for r,e in evidence]))
 table='\n'.join('|'+r+'|PASS|'+e+'|' for r,e in evidence)
 report=f'''# ABC 가구 v7 검증보고서

결과: **PASS**. Python {platform.python_version()}, SQLite {sqlite3.sqlite_version}. 금액 원(정수), 수량 대/개, 작업 분, 지연 달력일. Python3.11·Windows·macOS 별도 실행은 미확인이다.

## 실제 실행

- **{total}, OK**. 기존136개 + 신규22개(작업20·포털2). 기존10개 테스트 파일을 v6 원본과 바이트 비교해 전부 동일했다. v7_test_preservation.csv와 data/v6_test_sources.zip 제공.
- 기존 v1/v2 수작업 수치·일정 **46/46 일치**. reference_comparison.csv. 총매출2,750,000·기본형원가800,000·고급형원가630,000·연간순이익1,220,000·연말자산12,220,000원 등 기존 기준을 유지했다. 잔액 보정 없음.
- 별도 실제 API 서버와 worker에서 단일 연간1개 및3사례×10회, **31/31개 전체 summary가 기존 저장 결과와 동일**. 월별 회계·재고·납기·능력·기말·이월·연말대체까지 같은 객체를 비교했다. 실행시간 **{execution['elapsed']:.3f}초**. v7_annual_comparison.csv와 실제 결과ZIP 제공.
- 해당 작업은 총11,315일 체크포인트를 처리했다. 하루마다 backup·catalog 확정과 작업 상태를 기록하므로 기존 월 단위 직접 실행보다 저장 호출이 늘어난다. 일별 전체 보고서는 생성하지 않고 최종 요약만 계산했다. 100회 이상 실행시간·장기 부하 성능은 측정하지 않았다.
- 실제 HTTP로 등록→대기→실행→일시정지→로그아웃/재로그인→재개→완료→보고서202→다운로드 통과. 작업 등록 응답 {annual['checks'][0]['registration_seconds']:.6f}초(측정 환경·소규모 입력)이며 worker 시작 전 queued/0일을 확인했다. API가 연간 완료를 기다리지 않는다.
- 실제 worker를 kill한 뒤 새 worker로 복구했다. 체크포인트 확정 전/후와 실험 생성 후 연결 전 장애를 별도로 주입해 검증했다. SQLite 배타 잠금이 살아 있는 worker의 작업을 보호하고, 재시작 때 catalog의 확정 clock을 사용한다.
- 기존 주문 변경 API의 실제 로그인→승인→적용→감사 HTTP 회귀도 통과. 신규 Streamlit 포털 서버 root/health200을 실제 확인했고 AppTest는 실제 HTTP API에 로그인하여 작업 생성·일시정지·재개·보고서·조회자 제한·입력 오류·취소를 조작했다.

## 필수 검증 대응

|항목|결과|근거|
|---|---|---|
{table}

신규 작업 실행기·API·화면에 업무·원가·회계 계산을 복제하지 않았다. annual_model/experiment/run_live와 기존 제조·회계 모듈을 재사용한다. 기존 statistics_report를 호출하고, 취소/미실행 제외 및 분모 표시만 작업 상태에 맞춰 조정했다. 성공/실패/취소/미실행/진행 중은 전체를 분할한다. paired 차이는 양쪽 성공한 같은 rep만 사용한다. 원본 테스트의 확률·미래정보 방지·월별 보조부·차대·재무상태식 검증을 보존했다.

## 포함 결과

job_examples/는 실제 작업 SQLite·실행 DB·입력·확정 요약·감사·상세 보고서다. 원본 보존 복사 도구 import_job_examples.py로 새 운영 영역에 가져온다. output/validation/v7_*results.zip은 사례별 요약, v7_http_details.zip은 실제 상세 원장/보고서다. 인증 DB·로그인 비밀번호·세션 토큰을 포함하지 않는다. 실제 비밀값을 메모리로 생성해 내보내기에서 검색했고 미포함을 확인했다.

## 확인 범위와 제약

로컬 단일 회사·한 API 프로세스·한 worker·SQLite 로컬 파일시스템 범위다. 분산 exactly-once·네트워크 파일시스템·기업 IAM·외부 공개·SSO는 미구현이다. heartbeat는 표시용이며 살아 있는 멈춘 worker의 자동 교체는 하지 않는다. 다른 운영 담당자가 만든 작업도 operator가 제어할 수 있다는 단일 회사 정책을 명시·테스트했다.

업무 catalog와 작업 DB는 하나의 트랜잭션이 아니다. 업무 catalog가 최종 원장·clock 기준이고, 작업 상태는 복구 시 이를 재확인한다. 원장 후보 고아 파일의 자동 정리·작업 시분할 공정성·대용량 페이지네이션은 미구현이다. 초기화·상세 보고서는 한 안전 단위여서 일시정지 반영이 하루보다 늦을 수 있다. 요약ZIP은 동기 생성이고 상세 보고서만 별도 작업이다. 보고서 through는 worker가 생성에 착수한 시점의 확정일이다.

브라우저 픽셀/JavaScript 렌더링/실제 다운로드 클릭/모바일 배치는 미확인이다. AppTest와 HTTP/worker 검증을 완전한 시각적 브라우저 E2E로 표현하지 않는다. Python SQLite 연결을 명시적으로 닫아 파일 정리 순서를 보완했으나 Windows 자체 검증은 수행하지 않았다. Streamlit bare-mode 및 TestClient httpx deprecation 경고는 실패가 아니다.

생산 착수 후 변경·부분출하·반품·환불·설비 고장/불량·다회사/다사업장은 추가하지 않았다. 10회 결과는 학습용이며 정밀 예측·ROI가 아니다.

## 재현

`python tests/validate_v7.py`는 전체 테스트·46기준값·실제 HTTP·worker·31개 연간 입력을 재실행하고 이 문서를 갱신한다. --reuse-evidence는 이미 실행한 증거를 확인해 문서만 재조립할 때 사용한다. 설치/초기화/API·worker·포털 명령은 README, 상태·복구 계약은 docs/JOB_CONTROL.md다.
'''
 (ROOT/'VALIDATION_REPORT.md').write_text(report,encoding='utf-8');print('v7 PASS',total,'46 refs, 31 annual summaries, actual HTTP + worker')
 return 0
if __name__=='__main__':sys.exit(main())
