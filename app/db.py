"""SQLite úložiště: produkty, varianty (velikosti), historie cen, běhy stahování, oblíbené."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

DB_PATH = Path(os.environ.get("KOLA_DB", Path(__file__).resolve().parent.parent / "data" / "kola.sqlite"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    url TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    brand TEXT DEFAULT '',
    image TEXT DEFAULT '',
    category TEXT DEFAULT '',
    ean TEXT DEFAULT '',
    is_bazar INTEGER DEFAULT 0,
    location TEXT DEFAULT '',
    posted TEXT DEFAULT '',
    description TEXT DEFAULT '',
    price REAL,
    price_orig REAL,
    in_stock INTEGER,
    availability TEXT DEFAULT '',
    params TEXT DEFAULT '{}',
    specs TEXT DEFAULT '{}',
    group_key TEXT DEFAULT '',
    first_seen TEXT,
    last_seen TEXT,
    detail_at TEXT,
    active INTEGER DEFAULT 1
);
CREATE INDEX IF NOT EXISTS ix_products_source ON products(source);
CREATE TABLE IF NOT EXISTS variants (
    product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    size_raw TEXT,
    size TEXT,
    in_stock INTEGER,
    price REAL,
    availability TEXT,
    rider_min INTEGER,
    rider_max INTEGER
);
CREATE INDEX IF NOT EXISTS ix_variants_product ON variants(product_id);
CREATE TABLE IF NOT EXISTS price_history (
    product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    ts TEXT NOT NULL,
    price REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_hist_product ON price_history(product_id);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY,
    started TEXT,
    finished TEXT,
    report TEXT
);
CREATE TABLE IF NOT EXISTS favorites (
    url TEXT PRIMARY KEY,
    starred INTEGER DEFAULT 1,
    note TEXT DEFAULT ''
);
"""

_lock = threading.RLock()
_conn: sqlite3.Connection | None = None
VERSION = 0  # zvyšuje se při každé změně produktů (pro cache v API)


def _bump() -> None:
    global VERSION
    VERSION += 1


def data_version() -> tuple[int, int]:
    """Mění se při zápisu z tohoto procesu (VERSION) i z jiného procesu (PRAGMA data_version)."""
    with _lock:
        return VERSION, conn().execute("PRAGMA data_version").fetchone()[0]


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        _conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.execute("PRAGMA foreign_keys=ON")
        _conn.executescript(SCHEMA)
    return _conn


def reset_for_tests(path: str) -> None:
    global _conn, DB_PATH
    if _conn is not None:
        _conn.close()
    _conn = None
    DB_PATH = Path(path)


def get_product(url: str) -> sqlite3.Row | None:
    with _lock:
        return conn().execute("SELECT * FROM products WHERE url=?", (url,)).fetchone()


def upsert_product(rec: dict, variants: list[dict] | None, keep_detail: bool) -> tuple[int, str]:
    """Uloží produkt. Vrací (id, změna) kde změna je 'new' | 'drop' | 'up' | ''."""
    ts = now()
    with _lock:
        c = conn()
        old = c.execute("SELECT id, price FROM products WHERE url=?", (rec["url"],)).fetchone()
        cols = ["source", "name", "brand", "image", "category", "ean", "is_bazar", "location", "posted",
                "description", "price", "price_orig", "in_stock", "availability", "params", "specs", "group_key"]
        vals = {k: rec.get(k) for k in cols}
        vals["params"] = json.dumps(rec.get("params") or {}, ensure_ascii=False)
        vals["specs"] = json.dumps(rec.get("specs") or {}, ensure_ascii=False)
        change = ""
        if old is None:
            cur = c.execute(
                f"INSERT INTO products (url, {', '.join(cols)}, first_seen, last_seen, detail_at, active) "
                f"VALUES (?, {', '.join('?' for _ in cols)}, ?, ?, ?, 1)",
                [rec["url"], *[vals[k] for k in cols], ts, ts, ts if rec.get("detail_loaded") else None],
            )
            pid = cur.lastrowid
            change = "new"
        else:
            pid = old["id"]
            if keep_detail:
                # bez nového detailu nepřepisujeme to, co přineslo jen stažení detailu
                for k in ("brand", "ean", "description", "params"):
                    vals.pop(k, None)
                if not rec.get("image"):
                    vals.pop("image", None)
            sets = ", ".join(f"{k}=?" for k in vals)
            extra = ", detail_at=?" if rec.get("detail_loaded") else ""
            args = [*vals.values(), ts] + ([ts] if rec.get("detail_loaded") else []) + [pid]
            c.execute(f"UPDATE products SET {sets}, last_seen=?, active=1{extra} WHERE id=?", args)
            if old["price"] and rec.get("price"):
                if rec["price"] < old["price"] - 0.5:
                    change = "drop"
                elif rec["price"] > old["price"] + 0.5:
                    change = "up"
        if variants is not None:
            c.execute("DELETE FROM variants WHERE product_id=?", (pid,))
            c.executemany(
                "INSERT INTO variants (product_id, size_raw, size, in_stock, price, availability, rider_min, rider_max) "
                "VALUES (?,?,?,?,?,?,?,?)",
                [(pid, v["size_raw"], v["size"], _b(v["in_stock"]), v["price"], v["availability"],
                  v["rider_min"], v["rider_max"]) for v in variants],
            )
        if rec.get("price"):
            last = c.execute("SELECT price FROM price_history WHERE product_id=? ORDER BY ts DESC LIMIT 1",
                             (pid,)).fetchone()
            if last is None or abs(last["price"] - rec["price"]) > 0.5:
                c.execute("INSERT INTO price_history (product_id, ts, price) VALUES (?,?,?)", (pid, ts, rec["price"]))
        c.commit()
        _bump()
        return pid, change


def _b(v: bool | None) -> int | None:
    return None if v is None else int(bool(v))


# Produkt, který ve výpisu chybí, skryjeme až po této době. Některé obchody (Axit) mají nestabilní
# pořadí výpisu a při jednom průchodu část produktů "přeskočí".
MISSING_GRACE_HOURS = float(os.environ.get("MISSING_GRACE_HOURS", "36"))


def deactivate_missing(source: str, seen_urls: set[str]) -> int:
    limit = (datetime.now(timezone.utc) - timedelta(hours=MISSING_GRACE_HOURS)).replace(microsecond=0).isoformat()
    with _lock:
        c = conn()
        rows = c.execute("SELECT id, url, last_seen FROM products WHERE source=? AND active=1", (source,)).fetchall()
        gone = [r["id"] for r in rows if r["url"] not in seen_urls and (r["last_seen"] or "") < limit]
        c.executemany("UPDATE products SET active=0 WHERE id=?", [(i,) for i in gone])
        c.commit()
        _bump()
        return len(gone)


def save_run(started: str, report: dict) -> None:
    with _lock:
        c = conn()
        c.execute("INSERT INTO runs (started, finished, report) VALUES (?,?,?)",
                  (started, now(), json.dumps(report, ensure_ascii=False)))
        c.commit()


def last_run() -> dict | None:
    with _lock:
        r = conn().execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
    if not r:
        return None
    return {"started": r["started"], "finished": r["finished"], "report": json.loads(r["report"] or "{}")}


def favorites() -> dict[str, dict]:
    with _lock:
        rows = conn().execute("SELECT url, starred, note FROM favorites").fetchall()
    return {r["url"]: {"starred": bool(r["starred"]), "note": r["note"] or ""} for r in rows}


def all_products(include_inactive: bool = False, pid: int | None = None) -> list[dict]:
    with _lock:
        c = conn()
        where = "" if include_inactive else "WHERE p.active=1"
        if pid is not None:
            where = f"WHERE p.id={int(pid)}"
        rows = c.execute(f"""
            SELECT p.*, f.starred AS starred, f.note AS note,
                   (SELECT MIN(price) FROM price_history h WHERE h.product_id=p.id) AS price_min,
                   (SELECT MAX(price) FROM price_history h WHERE h.product_id=p.id) AS price_max,
                   (SELECT COUNT(*) FROM price_history h WHERE h.product_id=p.id) AS price_points,
                   (SELECT price FROM price_history h WHERE h.product_id=p.id ORDER BY ts DESC LIMIT 1 OFFSET 1) AS price_prev
            FROM products p LEFT JOIN favorites f ON f.url=p.url {where}
        """).fetchall()
        vrows = c.execute("SELECT * FROM variants" + (f" WHERE product_id={int(pid)}" if pid is not None else "")).fetchall()
    by_pid: dict[int, list[dict]] = {}
    for v in vrows:
        by_pid.setdefault(v["product_id"], []).append({
            "size_raw": v["size_raw"], "size": v["size"],
            "in_stock": None if v["in_stock"] is None else bool(v["in_stock"]),
            "price": v["price"], "availability": v["availability"],
            "rider_min": v["rider_min"], "rider_max": v["rider_max"],
        })
    out = []
    for r in rows:
        d = dict(r)
        d["params"] = json.loads(d["params"] or "{}")
        d["specs"] = json.loads(d["specs"] or "{}")
        d["variants"] = by_pid.get(d["id"], [])
        d["in_stock"] = None if d["in_stock"] is None else bool(d["in_stock"])
        d["is_bazar"] = bool(d["is_bazar"])
        d["starred"] = bool(d["starred"])
        out.append(d)
    return out


def history(pid: int) -> list[dict]:
    with _lock:
        rows = conn().execute("SELECT ts, price FROM price_history WHERE product_id=? ORDER BY ts", (pid,)).fetchall()
    return [dict(r) for r in rows]


def set_favorite(url: str, starred: bool, note: str) -> None:
    with _lock:
        c = conn()
        if not starred and not note:
            c.execute("DELETE FROM favorites WHERE url=?", (url,))
        else:
            c.execute("INSERT INTO favorites (url, starred, note) VALUES (?,?,?) "
                      "ON CONFLICT(url) DO UPDATE SET starred=excluded.starred, note=excluded.note",
                      (url, int(starred), note))
        c.commit()
