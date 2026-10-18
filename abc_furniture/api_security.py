"""Local educational authentication. No credentials or session values in audit records."""
import hashlib,hmac,json,secrets,sqlite3,time,uuid,re
from contextlib import contextmanager
from pathlib import Path

ROLES={'viewer','sales','planner','approver','operator'}
ITERATIONS=600_000

class ApiFault(Exception):
 def __init__(self,status,code,message):self.status=status;self.code=code;self.message=message;super().__init__(code)

def digest(value):return hashlib.sha256(value.encode()).hexdigest()
def password_hash(password,salt):return hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),ITERATIONS).hex()

class AuthStore:
 def __init__(self,path,ttl=1800,clock=time.time):
  self.path=Path(path).resolve();self.path.parent.mkdir(parents=True,exist_ok=True);self.ttl=ttl;self.clock=clock;self.boot=uuid.uuid4().hex
  self.dummy_salt=secrets.token_hex(16);self.dummy_hash=password_hash(secrets.token_urlsafe(32),self.dummy_salt)
  with self.db() as db:db.executescript('''
CREATE TABLE IF NOT EXISTS users(username TEXT PRIMARY KEY,salt TEXT NOT NULL,password_hash TEXT NOT NULL,roles TEXT NOT NULL,enabled INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY,username TEXT NOT NULL,expires REAL NOT NULL,boot TEXT NOT NULL,revoked INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS login_attempts(at REAL NOT NULL,bucket TEXT NOT NULL,peer TEXT NOT NULL,failed INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS access_audit(seq INTEGER PRIMARY KEY,at REAL NOT NULL,request_id TEXT NOT NULL,username TEXT,roles TEXT NOT NULL,operation TEXT NOT NULL,run_id TEXT,change_id TEXT,idem_fingerprint TEXT,status INTEGER NOT NULL,code TEXT NOT NULL,revision INTEGER);
CREATE TABLE IF NOT EXISTS technical_log(seq INTEGER PRIMARY KEY,request_id TEXT NOT NULL,operation TEXT NOT NULL,status INTEGER NOT NULL,code TEXT NOT NULL);
''')
 @contextmanager
 def db(self):
  db=sqlite3.connect(self.path,timeout=120);db.row_factory=sqlite3.Row
  try:yield db
  finally:db.close()
 def create_user(self,username,password,roles):
  if not re.fullmatch(r'[a-zA-Z][a-zA-Z0-9_.-]{0,31}',username):raise ValueError('사용자명 형식 오류')
  if not 12<=len(password)<=128:raise ValueError('비밀번호는 12~128자')
  if not set(roles) or not set(roles)<=ROLES:raise ValueError('역할 오류')
  salt=secrets.token_hex(16)
  with self.db() as db:
   db.execute('INSERT INTO users VALUES(?,?,?,?,1)',(username,salt,password_hash(password,salt),json.dumps(sorted(set(roles)))));db.commit()
 def login(self,username,password,peer):
  now=self.clock();bucket=digest(username.lower());peer=digest(peer)
  with self.db() as db:
   db.execute('BEGIN IMMEDIATE');db.execute('DELETE FROM login_attempts WHERE at<?',(now-60,))
   attempts=db.execute('SELECT COUNT(*) FROM login_attempts WHERE failed=1 AND bucket=?',(bucket,)).fetchone()[0]
   peers=db.execute('SELECT COUNT(*) FROM login_attempts WHERE failed=1 AND peer=?',(peer,)).fetchone()[0]
   if attempts>=5 or peers>=20:db.commit();raise ApiFault(429,'LOGIN_RATE_LIMIT','로그인 시도가 많습니다. 잠시 후 다시 시도하세요')
   user=db.execute('SELECT * FROM users WHERE username=?',(username,)).fetchone()
   calculated=password_hash(password,user['salt'] if user else self.dummy_salt)
   valid=hmac.compare_digest(calculated,user['password_hash'] if user else self.dummy_hash) and bool(user and user['enabled'])
   db.execute('INSERT INTO login_attempts VALUES(?,?,?,?)',(now,bucket,peer,int(not valid)))
   if not valid:db.commit();raise ApiFault(401,'INVALID_CREDENTIALS','사용자명 또는 비밀번호를 확인하세요')
   token=secrets.token_urlsafe(32);expires=now+self.ttl
   db.execute('INSERT INTO sessions VALUES(?,?,?,?,0)',(digest(token),username,expires,self.boot));db.commit()
   return dict(access_token=token,token_type='bearer',expires_at=expires,user=dict(username=username,roles=json.loads(user['roles'])))
 def authenticate(self,token):
  with self.db() as db:
   r=db.execute('SELECT s.*,u.roles,u.enabled FROM sessions s JOIN users u ON u.username=s.username WHERE s.token_hash=?',(digest(token),)).fetchone()
  if not r or r['revoked'] or not r['enabled'] or r['boot']!=self.boot or r['expires']<=self.clock():raise ApiFault(401,'SESSION_INVALID','세션이 없거나 만료됐습니다. 다시 로그인하세요')
  return dict(username=r['username'],roles=json.loads(r['roles']))
 def logout(self,token):
  with self.db() as db:db.execute('UPDATE sessions SET revoked=1 WHERE token_hash=?',(digest(token),));db.commit()
 def audit(self,request_id,user,operation,status,code,run_id=None,change_id=None,idem=None,revision=None):
  with self.db() as db:
   db.execute('INSERT INTO access_audit(at,request_id,username,roles,operation,run_id,change_id,idem_fingerprint,status,code,revision) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(self.clock(),request_id,user['username'] if user else None,json.dumps(user['roles'] if user else []),operation,run_id,change_id,idem,status,code,revision))
   db.execute('INSERT INTO technical_log(request_id,operation,status,code) VALUES(?,?,?,?)',(request_id,operation,status,code));db.commit()
 def audit_rows(self,run_id=None):
  with self.db() as db:return [dict(r) for r in db.execute('SELECT * FROM access_audit '+('WHERE run_id=? ' if run_id else '')+'ORDER BY seq',(run_id,) if run_id else ())]
