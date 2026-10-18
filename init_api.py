"""Trusted local initialization/import. Never pass passwords on command lines."""
import argparse,getpass,json,secrets
from pathlib import Path
from abc_furniture.api_app import api_root,ROOT
from abc_furniture.api_security import AuthStore
from abc_furniture.change_service import ChangeStore
PROFILES={'viewer':['viewer'],'sales':['sales'],'planner':['planner'],'approver':['approver'],'operator':['operator']}

def main():
 p=argparse.ArgumentParser();p.add_argument('command',choices=['users','demo','import']);p.add_argument('--root',default=str(ROOT/'api_runtime'));p.add_argument('--generate',action='store_true');p.add_argument('--username');p.add_argument('--roles');p.add_argument('--scenario');p.add_argument('--database');a=p.parse_args();root=api_root(a.root)
 if a.command=='users':
  auth=AuthStore(root/'auth.sqlite3');profiles={a.username:a.roles.split(',')} if a.username and a.roles else PROFILES
  for username,roles in profiles.items():
   password=secrets.token_urlsafe(24) if a.generate else getpass.getpass(username+' 비밀번호(12자 이상): ')
   auth.create_user(username,password,roles)
   if a.generate:print(username+' (이번 한 번만 표시): '+password)
   else:print(username+' 생성 완료')
 else:
  store=ChangeStore(root/'business')
  if a.command=='demo':identity=store.create(json.loads((ROOT/'data/change_scenario.json').read_text(encoding='utf-8')),'2027-01-18','API 독립 실습')
  else:
   if not a.scenario or not a.database:p.error('--scenario와 --database가 필요합니다')
   identity=store.fork(json.loads(Path(a.scenario).read_text(encoding='utf-8')),a.database,origin='trusted-local-import')
  print(identity)
if __name__=='__main__':main()
