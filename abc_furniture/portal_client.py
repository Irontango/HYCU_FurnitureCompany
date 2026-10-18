"""HTTP-only portal adapter. No database or domain/application service imports."""
import json,urllib.request,urllib.error
from urllib.parse import urlparse

class PortalError(Exception):
 def __init__(self,status,code,message):self.status=status;self.code=code;self.message=message;super().__init__(message)
class PortalClient:
 def __init__(self,url,token=None):
  parsed=urlparse(url)
  if parsed.scheme!='http' or parsed.hostname not in ('127.0.0.1','localhost') or parsed.username or parsed.password or parsed.query or parsed.fragment:raise ValueError('로컬 HTTP API 주소만 허용합니다')
  self.url=url.rstrip('/');self.token=token
 def call(self,method,path,body=None,key=None,binary=False):
  headers={'Content-Type':'application/json'}
  if self.token:headers['Authorization']='Bearer '+self.token
  if key:headers['Idempotency-Key']=key
  req=urllib.request.Request(self.url+path,data=json.dumps(body).encode() if body is not None else None,headers=headers,method=method)
  try:
   with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=60) as response:
    data=response.read();return data if binary else json.loads(data)
  except urllib.error.HTTPError as exc:
   try:body=json.loads(exc.read());error=body['error'];raise PortalError(exc.code,error['code'],error['message']) from None
   except (ValueError,KeyError):raise PortalError(exc.code,'HTTP_ERROR','API 응답을 확인하세요') from None
  except (urllib.error.URLError,TimeoutError,OSError):raise PortalError(0,'CONNECTION_ERROR','API에 연결할 수 없습니다. 같은 요청으로 재시도할 수 있습니다') from None
