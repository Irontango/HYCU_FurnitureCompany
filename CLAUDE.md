# CLAUDE.md — ABC 가구 v7 작업 안내

제조 ERP/MES 학습 시뮬레이터. Python 3.11+, SQLite, FastAPI(API), Streamlit(대시보드·포털), 별도 worker 프로세스.
사용자 문서는 README.md, 구조는 ARCHITECTURE.md, 업무 규칙은 docs/*.md를 본다.

## 구조
- `abc_furniture/` — 업무 엔진(simulation·planner·accounting), 변경 통제(change_*), 연간/몬테카를로(annual_*, experiment), 작업 대기열(jobs, job_api), API(api_*), UI(*_ui, job_portal)
- 루트 `run_*.py`, `prepare_*.py`, `init_api.py`, `import_job_examples.py` — CLI 진입점
- `data/` — 시나리오·설정 JSON(UTF-8), `data/v6_test_sources.zip`(보존 테스트 원본)
- `samples/` — 실제 실행으로 만든 샘플 출력·로그(손으로 고치지 않는다. 재생성 명령은 `samples/README.md`). `docs/presentation/` — 발표 자료와 화면 캡처
- `tests/` — `test_*.py`는 unittest, `validate_v*.py`·`http_*smoke.py`·`replay_v4_matrix.py`·`generate_validation.py`는 검증 스크립트(직접 실행)

## 명령
```bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v      # 158개, 이 컨테이너 기준 약 4~5분
```

## 인코딩 규칙(필수)
- 텍스트 파일 I/O는 **항상 인코딩을 명시**한다. 한국어 Windows 기본 인코딩은 cp949여서, 명시하지 않으면 UTF-8 JSON·MD를 읽다가 UnicodeDecodeError가 난다.
  - `read_text(encoding='utf-8')`, `write_text(s,encoding='utf-8')`, `open(p,'w',encoding='utf-8')`
  - Excel에서 여는 CSV는 기존대로 `utf-8-sig`(`reports.csv_bytes`, `csv.DictReader(... encoding='utf-8-sig')`)
  - `read_bytes`/`write_bytes`, URL `opener.open`, sqlite3는 해당하지 않는다.
- `subprocess ... text=True`는 일부러 인코딩을 지정하지 않는다. 자식 Python 프로세스도 같은 로캘 인코딩으로 출력하므로 둘이 일치한다.
- 누락 확인: `PYTHONWARNDEFAULTENCODING=1 python -W always::EncodingWarning -m unittest discover -s tests`를 실행했을 때 저장소 파일 경로에서 나오는 EncodingWarning은 위 subprocess 예외 7건(test_annual·test_changes·test_simulator)뿐이어야 한다.
- 코드 스타일은 기존처럼 압축형(쉼표 뒤 공백 없음, 한 줄에 여러 문장)을 유지한다.

## Git에 없는 런타임 폴더
`.gitignore`로 `annual_runtime/`, `change_runtime/`, `job_examples/`, `runtime/`, `api_runtime/`, `output/`이 제외된다. unittest는 이 폴더 없이 통과한다. `validate_v4~v7.py`, `replay_v4_matrix.py`, `http_jobs_smoke.py`는 이 폴더가 필요하다.
- `python prepare_annual.py` → `annual_runtime/`
- `python prepare_changes.py` → `change_runtime/`
- `job_examples/`는 원래 배포 ZIP에만 있다(`import_job_examples.py`가 이 폴더를 읽어 API 영역에 복사한다).

## 보존 테스트·체크섬
- `tests/validate_v7.py`는 v6 테스트 10개(`data/v6_test_sources.zip`)가 현재 `tests/`와 같은지 비교한다. 인코딩 명시를 추가했기 때문에, 비교 전에 `(encoding='utf-8')`→`()`, `,encoding='utf-8'`→빈 문자열로 정규화한다. 그 밖의 변경은 계속 불일치로 잡힌다. 보존 테스트 10개에는 인코딩 인자 외의 수정을 하지 않는다.
- `SHA256SUMS.txt`는 파일별 해시 목록이다. 파일을 수정하면 해당 줄을 갱신하고 `sha256sum -c SHA256SUMS.txt`로 확인한다(gitignore된 폴더의 항목은 저장소에 없어 FAILED open으로 나오는 것이 정상).

## 작업 이력
### 2026-10 — UTF-8 인코딩 명시(cp949 대응)
- 배경: 한국어 Windows에서 핵심 테스트 62개 중 17개가 UnicodeDecodeError로 실패했다(`PYTHONUTF8=1`이면 통과).
- 변경: 29개 파일, `read_text`/`write_text`/`open` 72곳에 `encoding='utf-8'`을 추가했다(인코딩 인자 외 코드 변경 없음). `validate_v7.py`의 보존 비교를 정규화했고, `SHA256SUMS.txt`를 갱신했다.
- 결과(Linux, Python 3.13, requirements.txt 고정 버전): 변경 전후 모두 `Ran 158 tests ... OK`. EncodingWarning은 변경 전 1158건에서 변경 후 7건이 됐다(남은 7건은 모두 의도적으로 제외한 subprocess `text=True`). 정규화한 보존 비교는 10/10 일치한다.
