"""Additional planning history; does not change v1 business ledger schema."""
SCHEMA = '''
CREATE TABLE IF NOT EXISTS plan_versions(id INTEGER PRIMARY KEY,asof TEXT NOT NULL,trigger TEXT NOT NULL,digest TEXT NOT NULL,core TEXT NOT NULL,event_id TEXT REFERENCES events(id));
CREATE TABLE IF NOT EXISTS version_slots(version INTEGER REFERENCES plan_versions(id),wo TEXT REFERENCES work_orders(id),date TEXT,center TEXT,minutes INTEGER NOT NULL,completion_qty INTEGER NOT NULL,frozen INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS version_allocations(version INTEGER REFERENCES plan_versions(id),wo TEXT,item TEXT,source TEXT,qty INTEGER NOT NULL,available TEXT,need_date TEXT,state TEXT);
CREATE TABLE IF NOT EXISTS purchase_proposals(version INTEGER REFERENCES plan_versions(id),po TEXT,item TEXT,supplier TEXT,qty INTEGER NOT NULL,price INTEGER NOT NULL,expected TEXT,status TEXT NOT NULL,PRIMARY KEY(version,po,item));
CREATE TABLE IF NOT EXISTS plan_changes(version INTEGER REFERENCES plan_versions(id),wo TEXT,old_start TEXT,new_start TEXT,old_finish TEXT,new_finish TEXT,impact TEXT,detail TEXT);
CREATE TABLE IF NOT EXISTS allocation_changes(version INTEGER REFERENCES plan_versions(id),wo TEXT,item TEXT,old_allocation TEXT,new_allocation TEXT,reason TEXT);
CREATE TABLE IF NOT EXISTS queue(id TEXT PRIMARY KEY,version INTEGER REFERENCES plan_versions(id),date TEXT NOT NULL,rank INTEGER NOT NULL,kind TEXT NOT NULL,source TEXT NOT NULL,data TEXT NOT NULL,status TEXT CHECK(status IN ('pending','done','superseded')),executed_event TEXT REFERENCES events(id));
CREATE TABLE IF NOT EXISTS delay_notices(event_id TEXT REFERENCES events(id),po TEXT,item TEXT,old_expected TEXT,new_expected TEXT,reason TEXT);
CREATE TABLE IF NOT EXISTS daily_runs(day TEXT PRIMARY KEY,events INTEGER NOT NULL);
'''

def install(db):
    db.executescript(SCHEMA)
