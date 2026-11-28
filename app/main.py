"""FastAPI aplikace: REST API pro UI + servírování stránky."""
from __future__ import annotations

import logging
import re
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import db, refresh
from .models import Item
from .normalize import extract_specs, group_key, norm_size, size_height_range, sizes_from_text
from .scoring import RULES, equipment_score, value_index
from .scrapers import BLOCKED, SCRAPERS

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

STATIC = Path(__file__).parent / "static"
@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Obohacení ~4 000 kol trvá pár sekund – spočítáme ho hned po startu na pozadí.
    threading.Thread(target=lambda: products(), daemon=True).start()
    yield


app = FastAPI(title="Bikesearch – agregátor kol", lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=2000)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


def enrich(p: dict) -> dict:
    # Parametry počítáme z uložených surových dat při každém čtení – vylepšení normalizace
    # se tak projeví hned, bez nového stahování.
    item = Item(source=p["source"], url=p["url"], name=p["name"], brand=p["brand"] or "",
                category=p["category"] or "", params=p["params"], description=p["description"] or "",
                is_bazar=p["is_bazar"])
    specs = extract_specs(item)
    p["specs"] = specs.as_dict()
    p["group_key"] = group_key(item, specs)
    if p["is_bazar"]:
        p["variants"] = [{"size_raw": s, "size": s, "in_stock": True, "price": p["price"], "availability": "",
                          "rider_min": None, "rider_max": None}
                         for s in sizes_from_text(p["name"] + " " + (p["description"] or ""), p["name"], specs.bike_type)]
    else:
        for v in p["variants"]:
            v["size"] = norm_size(v["size_raw"], specs.bike_type)
    score, why = equipment_score(specs)
    p["score"] = score
    p["score_why"] = why
    p["value"] = value_index(score, p["price"])
    # stejná velikost ve více barvách -> jedna položka (skladem, pokud je skladem kterákoli barva)
    merged: dict[str, dict] = {}
    for v in p["variants"]:
        key = (v["size"] or v["size_raw"] or "").strip()
        if key in merged:
            m = merged[key]
            if v["in_stock"]:
                m["in_stock"], m["availability"] = True, v["availability"]
            m["rider_min"] = m["rider_min"] or v["rider_min"]
            m["rider_max"] = m["rider_max"] or v["rider_max"]
        else:
            merged[key] = dict(v)
    order = {s: i for i, s in enumerate(["XXS", "XS", "XS/S", "S", "S/M", "M", "M/L", "L", "L/XL", "XL", "XXL"])}
    p["variants"] = sorted(merged.values(), key=lambda v: order.get(v["size"] or "", 50))
    for v in p["variants"]:
        if not v["rider_min"]:
            # výška jezdce přímo ve štítku velikosti: '52 (163 - 168cm)'
            m = re.search(r"(\d{3})\s*[-–]\s*(\d{3})\s*cm", v["size_raw"] or "")
            if m:
                v["rider_min"], v["rider_max"] = int(m.group(1)), int(m.group(2))
        if v["rider_min"] and v["rider_max"]:
            v["height_src"] = "obchod/výrobce"
        else:
            rng = size_height_range(v["size"])
            if rng:
                v["rider_min"], v["rider_max"] = rng
                v["height_src"] = "orientačně"
            else:
                v["height_src"] = None
    p["discount_pct"] = (round(100 * (1 - p["price"] / p["price_orig"]))
                         if p.get("price") and p.get("price_orig") and p["price_orig"] > p["price"] else None)
    p.pop("description", None) if not p["is_bazar"] else None
    if p["is_bazar"] and p.get("description"):
        p["description"] = p["description"][:600]
    return p


_cache: dict = {"version": None, "items": None}


@app.get("/api/products")
def products() -> dict:
    """Seznam pro UI. Obohacená data se cachují do další změny v DB; parametry obchodu (params)
    se posílají až v detailu /api/products/{id}, aby byl seznam malý."""
    version = db.data_version()
    if _cache["version"] != version or _cache["items"] is None:
        items = []
        for p in db.all_products():
            e = enrich(p)
            e.pop("params", None)
            items.append(e)
        _cache.update(version=version, items=items)
    favs = db.favorites()
    items = []
    for p in _cache["items"]:
        f = favs.get(p["url"])
        items.append({**p, "starred": bool(f and f["starred"]), "note": f["note"] if f else ""})
    return {"items": items,
            "sources": {k: {"label": c.label, "bazar": c.is_bazar, "url": c.base_url} for k, c in SCRAPERS.items()},
            "blocked": BLOCKED, "last_run": db.last_run(), "score_rules": RULES}


@app.get("/api/products/{pid}")
def product_detail(pid: int) -> dict:
    rows = db.all_products(include_inactive=True, pid=pid)
    if not rows:
        raise HTTPException(404, "neznámý produkt")
    return enrich(rows[0])


@app.get("/api/products/{pid}/history")
def product_history(pid: int) -> list[dict]:
    return db.history(pid)


class RefreshReq(BaseModel):
    sources: list[str] | None = None
    full: bool = False


@app.post("/api/refresh")
async def start_refresh(req: RefreshReq | None = None) -> dict:
    req = req or RefreshReq()
    started = refresh.start_background(req.sources, req.full)
    return {"started": started, "state": refresh.STATE}


@app.get("/api/status")
def status() -> dict:
    return refresh.STATE


class FavReq(BaseModel):
    url: str
    starred: bool = True
    note: str = ""


@app.post("/api/favorite")
def favorite(req: FavReq) -> dict:
    if not db.get_product(req.url):
        raise HTTPException(404, "neznámý produkt")
    db.set_favorite(req.url, req.starred, req.note)
    return {"ok": True}
