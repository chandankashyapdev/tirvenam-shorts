import json
import sqlite3
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS videos(
  id INTEGER PRIMARY KEY, source TEXT, source_key TEXT UNIQUE, fingerprint TEXT UNIQUE,
  path TEXT, duration REAL, status TEXT, attempts INTEGER DEFAULT 0, created REAL);
CREATE TABLE IF NOT EXISTS clips(
  id INTEGER PRIMARY KEY, video_id INTEGER REFERENCES videos(id), start REAL, end REAL, peak REAL,
  score REAL, category TEXT, reason TEXT, features TEXT, hashes TEXT, path TEXT,
  title TEXT, description TEXT, tags TEXT, status TEXT, youtube_id TEXT, publish_at TEXT,
  attempts INTEGER DEFAULT 0, verdict INTEGER, created REAL, UNIQUE(video_id, start, end));
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY, at REAL, level TEXT, stage TEXT, ref TEXT, message TEXT);
"""


class DB:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(path, timeout=30)
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA journal_mode=WAL")
        self.con.executescript(SCHEMA)

    def q(self, sql, args=()):
        return self.con.execute(sql, args).fetchall()

    def one(self, sql, args=()):
        return self.con.execute(sql, args).fetchone()

    def insert(self, table, **values):
        values.setdefault("created", time.time())
        cols = ",".join(values)
        marks = ",".join("?" * len(values))
        with self.con:
            cur = self.con.execute(f"INSERT INTO {table}({cols}) VALUES({marks})",
                                   [json.dumps(v) if isinstance(v, (list, dict)) else v
                                    for v in values.values()])
        return cur.lastrowid

    def update(self, table, row_id, **values):
        sets = ",".join(f"{k}=?" for k in values)
        with self.con:
            self.con.execute(f"UPDATE {table} SET {sets} WHERE id=?",
                             [*(json.dumps(v) if isinstance(v, (list, dict)) else v
                                for v in values.values()), row_id])

    def log(self, level, stage, ref, message):
        print(f"[{level}] {stage} {ref}: {message}", flush=True)
        with self.con:
            self.con.execute("INSERT INTO events(at,level,stage,ref,message) VALUES(?,?,?,?,?)",
                             (time.time(), level, stage, str(ref), str(message)[:2000]))
