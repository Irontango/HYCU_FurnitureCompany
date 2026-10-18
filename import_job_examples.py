"""Trusted local import, copy only; never overwrite an operating jobs area."""
import argparse,os,shutil
from pathlib import Path
from abc_furniture.api_app import ROOT,api_root
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--root',default=os.environ.get('ABC_API_DIR',str(ROOT/'api_runtime')));a=p.parse_args();destination=api_root(a.root)/'jobs'
 if destination.exists():p.error('운영 jobs 폴더가 이미 있습니다. 다른 새 --root를 사용하세요')
 shutil.copytree(ROOT/'job_examples',destination);print('작업 예제 복사 완료. 원본은 보존했습니다.')
