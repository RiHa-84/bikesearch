"""Orchestrace stahování: všechny zdroje paralelně, uvnitř zdroje sekvenčně se zpožděním."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone

from . import db
from .models import Item
from .normalize import extract_specs, group_key, norm_size, sizes_from_text, strip_accents
from .scrapers import SCRAPERS
from .scrapers.base import BlockedError

log = logging.getLogger(__name__)

# Detail (velikosti, sklad, parametry) se stáhne znovu, pokud je starší než tolik hodin
DETAIL_TTL_HOURS = float(os.environ.get("DETAIL_TTL_HOURS", "12"))

STATE: dict = {"running": False, "started": None, "finished": None, "sources": {}}
_task: asyncio.Task | None = None


def is_irrelevant(item: Item) -> bool:
    """Elektrokola a dětská kola s malými koly nemá smysl detailně stahovat (výška 160+ cm)."""
    n = strip_accents(item.name.lower()) + " " + item.url.lower()
    if re.search(r"elektrokol|\be-kol|\be-bike|\bebike|\be-mtb|hybride", n):
        return True
    if re.search(r"\b(12|14|16|20)\s*(\"|”|″|palc)", n) or re.search(r"\b(12|14|16|20)\"", item.name):
        return True
    return False


def needs_detail(item: Item, old, full: bool) -> bool:
    if old is None or full or not old["detail_at"]:
        return True
    if item.price and old["price"] and abs(item.price - old["price"]) > 0.5:
        return True
    if item.in_stock is not None and old["in_stock"] is not None and bool(old["in_stock"]) != item.in_stock:
        return True
    age = datetime.now(timezone.utc) - datetime.fromisoformat(old["detail_at"])
    return age > timedelta(hours=DETAIL_TTL_HOURS)


def to_record(item: Item) -> tuple[dict, list[dict] | None]:
    specs = extract_specs(item)
    variants = None
    if item.is_bazar:
        variants = [{"size_raw": s, "size": s, "in_stock": True, "price": item.price, "availability": "",
                     "rider_min": None, "rider_max": None}
                    for s in sizes_from_text(item.name + " " + item.description, item.name, specs.bike_type)]
    elif item.detail_loaded:
        variants = [{"size_raw": v.size_raw, "size": norm_size(v.size_raw, specs.bike_type), "in_stock": v.in_stock,
                     "price": v.price, "availability": v.availability,
                     "rider_min": v.rider_min, "rider_max": v.rider_max} for v in item.variants]
    rec = {
        "source": item.source, "url": item.url, "name": item.name, "brand": item.brand, "image": item.image,
        "category": item.category, "ean": item.ean, "is_bazar": int(item.is_bazar), "location": item.location,
        "posted": item.posted, "description": item.description, "price": item.price,
        "price_orig": item.price_orig, "in_stock": None if item.in_stock is None else int(item.in_stock),
        "availability": item.availability, "params": item.params, "specs": specs.as_dict(),
        "group_key": group_key(item, specs), "detail_loaded": item.detail_loaded,
    }
    return rec, variants


def _merge_stored(item: Item, old) -> None:
    """Bez nového detailu doplníme parametry z minula, aby se specifikace spočítaly stejně."""
    if old is None:
        return
    item.params = json.loads(old["params"] or "{}") or item.params
    item.brand = item.brand or old["brand"]
    item.description = item.description or old["description"]
    item.ean = item.ean or old["ean"]
    if not item.image:
        item.image = old["image"]


async def run_source(name: str, full: bool) -> None:
    cls = SCRAPERS[name]
    st = STATE["sources"][name]
    scraper = cls()
    st.update(status="výpis", error=None)
    try:
        items = await scraper.list_items()
        st["listed"] = len(items)
        todo = []
        for it in items:
            old = db.get_product(it.url)
            if scraper.has_detail and not is_irrelevant(it) and needs_detail(it, old, full):
                todo.append((it, old))
            else:
                _merge_stored(it, old)
                rec, variants = to_record(it)
                _, change = db.upsert_product(rec, variants, keep_detail=True)
                _count(st, change)
        st["details_total"] = len(todo)
        st["status"] = "detaily"
        for it, old in todo:
            try:
                it = await scraper.load_detail(it)
            except BlockedError:
                raise
            except Exception as e:  # jeden rozbitý produkt nezastaví zbytek
                log.warning("%s detail %s: %s", name, it.url, e)
                st["detail_errors"] += 1
                _merge_stored(it, old)
            rec, variants = to_record(it)
            _, change = db.upsert_product(rec, variants, keep_detail=not it.detail_loaded)
            _count(st, change)
            st["details_done"] += 1
        st["deactivated"] = db.deactivate_missing(name, {i.url for i in items})
        st["status"] = "hotovo"
    except Exception as e:
        log.exception("zdroj %s selhal", name)
        st["status"] = "chyba"
        st["error"] = str(e) or e.__class__.__name__
    finally:
        st["requests"] = scraper.http.requests
        await scraper.close()


def _count(st: dict, change: str) -> None:
    if change == "new":
        st["new"] += 1
    elif change == "drop":
        st["price_drops"] += 1


async def run_all(sources: list[str] | None = None, full: bool = False) -> dict:
    names = [n for n in (sources or SCRAPERS.keys()) if n in SCRAPERS]
    STATE.update(running=True, started=db.now(), finished=None)
    STATE["sources"] = {n: {"label": SCRAPERS[n].label, "status": "čeká", "listed": 0, "details_total": 0,
                            "details_done": 0, "detail_errors": 0, "new": 0, "price_drops": 0,
                            "deactivated": 0, "error": None, "requests": 0} for n in names}
    try:
        await asyncio.gather(*(run_source(n, full) for n in names))
    finally:
        STATE.update(running=False, finished=db.now())
        db.save_run(STATE["started"], STATE["sources"])
    return STATE


def start_background(sources: list[str] | None = None, full: bool = False) -> bool:
    global _task
    if STATE["running"]:
        return False
    _task = asyncio.get_running_loop().create_task(run_all(sources, full))
    return True
