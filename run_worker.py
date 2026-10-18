"""A separate, single local worker; holds an OS-managed SQLite writer lock."""
import argparse,os,threading,time
from pathlib import Path
from abc_furniture.api_app import api_root,ROOT
from abc_furniture.jobs import JobStore,Worker

def main():
 p=argparse.ArgumentParser();p.add_argument('--root',default=os.environ.get('ABC_API_DIR',str(ROOT/'api_runtime')));p.add_argument('--once',action='store_true');p.add_argument('--drain',action='store_true');p.add_argument('--tick-seconds',type=float,default=.05);a=p.parse_args();store=JobStore(api_root(a.root)/'jobs');stop=threading.Event()
 with Worker(store) as worker:
  def heartbeat():
   while not stop.wait(2):worker.beat()
  thread=threading.Thread(target=heartbeat,daemon=True);thread.start()
  try:
   while True:
    worked=worker.step()
    if a.once or (a.drain and not worked):break
    time.sleep(max(0,a.tick_seconds) if worked else .5)
  finally:stop.set();thread.join(timeout=3)
if __name__=='__main__':main()
