import subprocess,sys
from pathlib import Path
if __name__=='__main__':subprocess.run([sys.executable,'-m','streamlit','run',str(Path(__file__).with_name('portal_app.py')),'--server.address=127.0.0.1','--server.port=8502','--server.headless=true','--browser.gatherUsageStats=false'],check=True)
