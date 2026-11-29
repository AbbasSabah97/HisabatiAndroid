# -*- coding: utf-8 -*-
"""منطق المزامنة المشترك (نفس صيغة ملف hisabati_sync.json في الآيفون والحاسوب): آخر تعديل يفوز."""
import json, sqlite3

TABLES = {"income": ("d", "src", "amount", "note"), "expenses": ("d", "cat", "amount", "note"), "budgets": ("cat", "lim")}
NOW = "CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)"
SCHEMA = """CREATE TABLE IF NOT EXISTS income(id INTEGER PRIMARY KEY AUTOINCREMENT, d TEXT, src TEXT, amount REAL, note TEXT);
CREATE TABLE IF NOT EXISTS expenses(id INTEGER PRIMARY KEY AUTOINCREMENT, d TEXT, cat TEXT, amount REAL, note TEXT);
CREATE TABLE IF NOT EXISTS budgets(cat TEXT PRIMARY KEY, lim REAL);"""


def init_db(db):
    db.executescript(SCHEMA)
    for t in TABLES:
        for col, ddl in (("uid", "TEXT"), ("upd", "INTEGER DEFAULT 0"), ("del", "INTEGER DEFAULT 0")):
            try:
                db.execute(f"ALTER TABLE {t} ADD COLUMN {col} {ddl}")
            except sqlite3.OperationalError:
                pass
        key = "cat" if t == "budgets" else "lower(hex(randomblob(16)))"
        newkey = "NEW.cat" if t == "budgets" else "lower(hex(randomblob(16)))"
        db.execute(f"UPDATE {t} SET uid={key} WHERE uid IS NULL")
        db.execute(f"UPDATE {t} SET upd={NOW} WHERE upd IS NULL OR upd=0")
        db.executescript(f"""
CREATE TRIGGER IF NOT EXISTS {t}_ai AFTER INSERT ON {t} WHEN NEW.uid IS NULL BEGIN
  UPDATE {t} SET uid={newkey}, upd={NOW} WHERE rowid=NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS {t}_au AFTER UPDATE ON {t} WHEN NEW.upd=OLD.upd BEGIN
  UPDATE {t} SET upd={NOW} WHERE rowid=NEW.rowid; END;""")
    db.commit()


def apply(db, t, r):
    cols = TABLES[t]
    row = db.execute(f"SELECT upd FROM {t} WHERE uid=?", (r["uid"],)).fetchone()
    if row and (row[0] or 0) >= r["upd"]:
        return 0
    vals = [r.get(c) for c in cols]
    if row:
        db.execute(f"UPDATE {t} SET {','.join(c + '=?' for c in cols)},upd=?,del=? WHERE uid=?", vals + [r["upd"], r.get("del") or 0, r["uid"]])
    else:
        db.execute(f"INSERT INTO {t}(uid,{','.join(cols)},upd,del) VALUES({','.join('?' * (len(cols) + 3))})", [r["uid"]] + vals + [r["upd"], r.get("del") or 0])
    return 1


def export_obj(db):
    return {t: [dict(zip(("uid",) + cols + ("upd", "del"), r)) for r in db.execute(f"SELECT uid,{','.join(cols)},upd,del FROM {t}")]
            for t, cols in TABLES.items()}


def merge_text(path, text):
    """يدمج نص JSON الوارد مع القاعدة، ويُرجع (عدد التغييرات الواردة، النص الكامل المحدَّث للكتابة)."""
    db = sqlite3.connect(path, timeout=15)
    try:
        init_db(db)
        remote = json.loads(text) if text and text.strip() else {}
        n = sum(apply(db, t, r) for t in TABLES for r in remote.get(t, []))
        db.commit()
        return n, json.dumps(export_obj(db), ensure_ascii=False)
    finally:
        db.close()


def export_text(path):
    db = sqlite3.connect(path, timeout=15)
    try:
        init_db(db)
        return json.dumps(export_obj(db), ensure_ascii=False)
    finally:
        db.close()


def restore_text(path, text):
    """استعادة نسخة احتياطية: تستبدل بيانات الجداول الحالية بمحتوى الملف."""
    remote = json.loads(text)
    if not any(t in remote for t in TABLES):
        raise ValueError("ملف غير صالح")
    db = sqlite3.connect(path, timeout=15)
    try:
        init_db(db)
        for t in TABLES:
            db.execute(f"DELETE FROM {t}")
        n = sum(apply(db, t, r) for t in TABLES for r in remote.get(t, []))
        db.commit()
        return n
    finally:
        db.close()
