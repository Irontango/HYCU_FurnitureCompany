"""Optional actual HTTP server smoke check; launched and queried in one process group."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT=Path(__file__).resolve().parents[1]

def main():
    with tempfile.TemporaryDirectory() as directory:
        environment=dict(os.environ,ABC_DATA_DIR=str(Path(directory)/'runs'))
        log_path=Path(directory)/'server.log'
        with log_path.open('w',encoding='utf-8') as log:
            server=subprocess.Popen([sys.executable,'-m','streamlit','run',str(ROOT/'app.py'),'--server.address=127.0.0.1','--server.port=18501','--server.headless=true','--browser.gatherUsageStats=false'],cwd=ROOT,env=environment,stdout=log,stderr=subprocess.STDOUT)
            opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
            try:
                deadline=time.monotonic()+20
                while True:
                    try:
                        with opener.open('http://127.0.0.1:18501/_stcore/health',timeout=1) as response:
                            health=response.read().decode();assert response.status==200
                        break
                    except Exception:
                        if server.poll() is not None or time.monotonic()>deadline:
                            raise RuntimeError(log_path.read_text(encoding='utf-8'))
                        time.sleep(0.2)
                with opener.open('http://127.0.0.1:18501/',timeout=5) as response:
                    html=response.read().decode();assert response.status==200 and '<html' in html.lower()
                print(json.dumps({'server':'127.0.0.1:18501','health_status':200,'health':health,'html_status':200,'browser_visual_check':False},ensure_ascii=False))
            finally:
                server.terminate()
                try:server.wait(timeout=5)
                except subprocess.TimeoutExpired:server.kill();server.wait()

if __name__=='__main__':main()
