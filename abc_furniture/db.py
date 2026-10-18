"""SQLite persistence. All domain writes go through Engine.execute()."""
import sqlite3

SCHEMA = '''
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY,date TEXT NOT NULL,kind TEXT NOT NULL,source TEXT NOT NULL,payload TEXT NOT NULL,reversal_of TEXT REFERENCES events(id));
CREATE UNIQUE INDEX IF NOT EXISTS unique_reversal ON events(reversal_of) WHERE reversal_of IS NOT NULL;
CREATE TABLE IF NOT EXISTS documents(id TEXT PRIMARY KEY,kind TEXT NOT NULL,parent TEXT REFERENCES documents(id),status TEXT NOT NULL,data TEXT NOT NULL,event_id TEXT NOT NULL REFERENCES events(id));
CREATE TABLE IF NOT EXISTS links(event_id TEXT REFERENCES events(id),relation TEXT,document_id TEXT REFERENCES documents(id));
CREATE TABLE IF NOT EXISTS items(id TEXT PRIMARY KEY,name TEXT,kind TEXT,unit TEXT,price INTEGER NOT NULL CHECK(price>=0),supplier TEXT,lead INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS bom(product TEXT REFERENCES items(id),component TEXT REFERENCES items(id),qty INTEGER NOT NULL CHECK(qty>0),PRIMARY KEY(product,component));
CREATE TABLE IF NOT EXISTS routing(product TEXT REFERENCES items(id),operation TEXT,sequence INTEGER,minutes INTEGER NOT NULL CHECK(minutes>0),PRIMARY KEY(product,operation));
CREATE TABLE IF NOT EXISTS centers(id TEXT PRIMARY KEY,capacity INTEGER NOT NULL CHECK(capacity>0));
CREATE TABLE IF NOT EXISTS order_lines(id TEXT PRIMARY KEY,order_id TEXT REFERENCES documents(id),product TEXT REFERENCES items(id),qty INTEGER NOT NULL CHECK(qty>0),price INTEGER NOT NULL CHECK(price>0),due TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS work_orders(id TEXT PRIMARY KEY REFERENCES documents(id),line_id TEXT UNIQUE REFERENCES order_lines(id),product TEXT,qty INTEGER NOT NULL,start_date TEXT,complete_date TEXT,shipped_date TEXT);
CREATE TABLE IF NOT EXISTS requirements(wo TEXT REFERENCES work_orders(id),item TEXT REFERENCES items(id),qty INTEGER NOT NULL,need_date TEXT NOT NULL,PRIMARY KEY(wo,item));
CREATE TABLE IF NOT EXISTS mrp(item TEXT PRIMARY KEY REFERENCES items(id),gross INTEGER,available INTEGER,shortage INTEGER);
CREATE TABLE IF NOT EXISTS allocations(wo TEXT REFERENCES work_orders(id),item TEXT REFERENCES items(id),source TEXT,qty INTEGER NOT NULL CHECK(qty>0),PRIMARY KEY(wo,item,source));
CREATE TABLE IF NOT EXISTS po_lines(po TEXT REFERENCES documents(id),item TEXT REFERENCES items(id),qty INTEGER NOT NULL CHECK(qty>0),price INTEGER NOT NULL,received INTEGER NOT NULL DEFAULT 0,expected TEXT,PRIMARY KEY(po,item));
CREATE TABLE IF NOT EXISTS operations(event_id TEXT PRIMARY KEY REFERENCES events(id),date TEXT,wo TEXT REFERENCES work_orders(id),center TEXT REFERENCES centers(id),minutes INTEGER NOT NULL CHECK(minutes>0),passed INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS movements(id INTEGER PRIMARY KEY,event_id TEXT REFERENCES events(id),date TEXT,location TEXT CHECK(location IN ('RM','WIP','FG')),item TEXT REFERENCES items(id),lot TEXT,qty INTEGER NOT NULL,amount INTEGER NOT NULL,wo TEXT REFERENCES work_orders(id));
CREATE TABLE IF NOT EXISTS costs(id INTEGER PRIMARY KEY,event_id TEXT REFERENCES events(id),date TEXT,wo TEXT REFERENCES work_orders(id),category TEXT,amount INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS completions(wo TEXT PRIMARY KEY REFERENCES work_orders(id),event_id TEXT REFERENCES events(id),date TEXT,qty INTEGER,cost INTEGER);
CREATE TABLE IF NOT EXISTS open_items(id TEXT PRIMARY KEY,kind TEXT CHECK(kind IN ('AR','AP')),document_id TEXT REFERENCES documents(id),partner TEXT,amount INTEGER NOT NULL CHECK(amount>0),due TEXT,event_id TEXT REFERENCES events(id));
CREATE TABLE IF NOT EXISTS settlements(event_id TEXT PRIMARY KEY REFERENCES events(id),open_id TEXT REFERENCES open_items(id),amount INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS journal(id INTEGER PRIMARY KEY,event_id TEXT NOT NULL REFERENCES events(id),date TEXT,account TEXT NOT NULL,debit INTEGER NOT NULL CHECK(debit>=0),credit INTEGER NOT NULL CHECK(credit>=0),CHECK((debit>0 AND credit=0) OR (credit>0 AND debit=0)));
CREATE TABLE IF NOT EXISTS periods(month TEXT PRIMARY KEY,event_id TEXT REFERENCES events(id));
CREATE TABLE IF NOT EXISTS year_closes(year TEXT PRIMARY KEY,event_id TEXT REFERENCES events(id));
CREATE TABLE IF NOT EXISTS snapshots(event_id TEXT PRIMARY KEY REFERENCES events(id),date TEXT,state TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS plan(id INTEGER PRIMARY KEY,wo TEXT REFERENCES work_orders(id),date TEXT,center TEXT REFERENCES centers(id),minutes INTEGER NOT NULL,completion_qty INTEGER NOT NULL DEFAULT 0);
'''

def connect(path):
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.executescript(SCHEMA)
    return connection
