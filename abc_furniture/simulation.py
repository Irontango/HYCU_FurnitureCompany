"""Calendar clock invokes data-driven commands; contains no manufacturing rules."""
import hashlib
import json
from datetime import date,timedelta
from .engine import Engine
from .accounting import require


def load_scenario(path):
    with open(path,encoding='utf-8') as stream:
        scenario=json.load(stream)
    ids=[e['id'] for e in scenario['events']]
    require(len(ids)==len(set(ids)),'시나리오 이벤트 ID 중복')
    require(all(scenario['start']<=e['date']<=scenario['end'] for e in scenario['events']),'시나리오 기간 밖 이벤트')
    require([e['date'] for e in scenario['events']]==sorted(e['date'] for e in scenario['events']),'이벤트 날짜 순서 오류')
    return scenario


def run(db, scenario, until=None):
    digest=hashlib.sha256(json.dumps(scenario,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    existing=db.execute("SELECT value FROM meta WHERE key='scenario_hash'").fetchone()
    require(existing is None or existing[0]==digest,'재개 시나리오 변경 감지: 별도 DB에서 실행하세요')
    engine=Engine(db)
    count=0
    end=min(until or scenario['end'],scenario['end'])
    require(scenario['start']<=end,'시작일 이전 종료일')
    events={}
    for event in scenario['events']: events.setdefault(event['date'],[]).append(event)
    current=date.fromisoformat(scenario['start'])
    # Every calendar day is visited, including no-transaction days.
    while current.isoformat()<=end:
        for event in events.get(current.isoformat(),[]):
            count+=int(engine.execute(event))
        if existing is None and db.execute("SELECT 1 FROM meta WHERE key='config'").fetchone():
            with db:
                db.execute("INSERT OR IGNORE INTO meta VALUES('scenario_hash',?)",(digest,))
            existing=(digest,)
        current+=timedelta(days=1)
    engine.day=db.execute('SELECT MAX(date) FROM events').fetchone()[0]
    engine.validate()
    return count
