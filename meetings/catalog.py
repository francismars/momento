"""Rebuildable local search index. Excluded folders are never returned."""
import sqlite3
import json
import threading
import time

_LAST_SYNC = {}

from . import store

LOCK = threading.Lock()
FILES = ("meeting.json", "notes.md", "transcript.txt")


def _stamp(folder):
    import os
    with os.scandir(folder) as entries:
        return "links2:" + repr(sorted((p.name, p.stat().st_mtime_ns, p.stat().st_size)
                           for p in entries if p.name in FILES))


def forget(name):
    with LOCK, _open() as db:
        _remove(db, name)


def _remove(db, name):
    db.execute("DELETE FROM words WHERE rowid IN (SELECT rowid FROM items WHERE name=?)", (name,))
    db.execute("DELETE FROM items WHERE name=?", (name,))


_database = None
_profile = None


def _open():
    # All callers hold LOCK across the transaction, including worker threads.
    global _database, _profile
    root = store.meetings_dir()
    if _database is not None:
        if root == _profile:
            return _database
        _database.close()
        _database = None
    db = sqlite3.connect(":memory:", check_same_thread=False)
    db.execute("PRAGMA temp_store=MEMORY")
    db.execute("CREATE TABLE IF NOT EXISTS items(name TEXT PRIMARY KEY, stamp TEXT, summary TEXT)")
    db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5(body, tokenize='trigram')")
    _database, _profile = db, root
    _LAST_SYNC.clear()
    return db


def search(query="", mode="", exclude=None, cancelled=lambda: False, force=False):
    with LOCK, _open() as db:
        folders = {f.name: f for f in store.list_meetings() if f != exclude}
        known = dict(db.execute("SELECT name,stamp FROM items"))
        for key in known.keys() - folders.keys():
            _remove(db, key)
        root = store.meetings_dir()
        refresh = force or time.monotonic() - _LAST_SYNC.get(root, -100) > 15
        for key, folder in folders.items():
            if not refresh and key in known:
                continue
            if cancelled():
                return []
            try:
                stamp = _stamp(folder)
                if stamp == known.get(key):
                    continue
                row = store.meeting_summary(folder, True)
                meta = store.read_json(folder / "meeting.json") if (folder / "meeting.json").exists() else {}
                row.pop("folder")
                row["tags"] = " ".join(meta.get("tags", []))
                row["favorite"] = "favorite" in row["tags"].lower().split()
                text = " ".join(str(v) for v in row.values()) + " " + " ".join(
                    str(s.get("ocr", "")) + " " + str(s.get("description", "")) for s in meta.get("screenshots", []))
                from .insights import keywords
                descriptions = " ".join(str(s.get("description","")) for s in meta.get("screenshots",[]))
                row["keywords"] = keywords(" ".join([row["title"], row["tags"],row["transcript"],row["moments"],descriptions]))
                for field in ("transcript", "notes", "moments"):
                    row.pop(field, None)
                row["state"] = meta.get("state", "")
                _remove(db, key)
                i = db.execute("INSERT INTO items VALUES(?,?,?)", (key, stamp, json.dumps(row))).lastrowid
                db.execute("INSERT INTO words(rowid,body) VALUES(?,?)", (i, text.casefold()))
            except (OSError, ValueError, TypeError, AttributeError):
                _remove(db, key)
                db.execute("INSERT INTO items VALUES(?,?,?)", (key, "", json.dumps(
                    dict(title=key, mode="", started="", duration="", shot_count=0, state="unreadable"))))
        if refresh:
            _LAST_SYNC[root] = time.monotonic()
        sql = "SELECT name,summary FROM items"
        needle = query.casefold().strip()
        params = ()
        if needle:
            match = "words MATCH ?" if len(needle) >= 3 else "instr(body,?) > 0"
            params = ('"' + needle.replace('"', '""') + '"' if len(needle) >= 3 else needle,)
            sql += " WHERE rowid IN (SELECT rowid FROM words WHERE " + match + ")"
        rows = []
        for key, summary in db.execute(sql + " ORDER BY name DESC", params):
            row = json.loads(summary)
            if not mode or row["mode"] == mode:
                rows.append(dict(row, folder=folders[key]))
        return sorted(rows, key=lambda row: not row.get("favorite", False))
