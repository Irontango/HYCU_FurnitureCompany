"""Start the local dashboard: python run_dashboard.py"""
import subprocess
import sys
from pathlib import Path
if __name__=='__main__':
    root=Path(__file__).resolve().parent
    sys.exit(subprocess.call([sys.executable,'-m','streamlit','run',str(root/'app.py'),'--server.address=127.0.0.1','--server.port=8501','--server.headless=true','--browser.gatherUsageStats=false'],cwd=root))
