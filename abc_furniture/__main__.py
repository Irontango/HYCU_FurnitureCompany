"""Run from the project directory: python -m abc_furniture run --reset."""
import argparse
from pathlib import Path
from .db import connect
from .simulation import load_scenario,run
from .reports import export
from .accounting import BusinessError

def main():
    parser=argparse.ArgumentParser(description='ABC 가구 ERP·MES 학습 시뮬레이터')
    sub=parser.add_subparsers(dest='command',required=True)
    p=sub.add_parser('run'); p.add_argument('--reset',action='store_true',help='지정 DB를 삭제하고 초기화')
    p.add_argument('--resume',action='store_true',help='기존 DB의 미처리 이벤트만 실행')
    p.add_argument('--until',help='종료일 YYYY-MM-DD')
    p.add_argument('--scenario',default='data/scenario.json')
    p.add_argument('--db',default='output/simulation.sqlite3')
    p.add_argument('--reports',default='output/reports')
    args=parser.parse_args()
    path=Path(args.db)
    if args.reset and args.resume: parser.error('--reset과 --resume은 함께 사용할 수 없습니다')
    if path.exists() and not (args.reset or args.resume): parser.error('기존 DB가 있습니다. --resume 또는 --reset을 명시하세요')
    if args.resume and not path.exists(): parser.error('재개할 DB가 없습니다')
    # Parse and validate data before performing an explicit reset.
    scenario=load_scenario(args.scenario)
    if args.reset and path.exists(): path.unlink()
    path.parent.mkdir(parents=True,exist_ok=True)
    db=connect(str(path))
    try:
        live=scenario.get('mode')=='live'
        if live:
            from .live_simulation import run_live
            from .advanced_reports import export_live
            count=run_live(db,scenario,args.until)
        else:
            count=run(db,scenario,args.until)
        print(f'신규 처리 이벤트: {count}건 / 원장 대사: PASS')
        print(export_live(db,args.reports) if live else export(db,args.reports))
    except (BusinessError,ValueError) as exc:
        parser.exit(1,f'업무 오류: {exc}\n')
    finally: db.close()

if __name__=='__main__':main()
