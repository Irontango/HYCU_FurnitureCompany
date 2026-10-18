"""Local API launcher: one worker, no reload, no request/body/access logging."""
import uvicorn
from abc_furniture.api_app import create_app
if __name__=='__main__':uvicorn.run(create_app(),host='127.0.0.1',port=8000,access_log=False,log_level='warning',proxy_headers=False)
