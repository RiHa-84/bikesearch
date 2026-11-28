"""Starší verze platformy wpj.cz (Kupkolo): velikosti v dataLayer + JSON-LD offers.
Adaptér je v wpj.py; zde zůstávají parsovací funkce."""
from __future__ import annotations

import json
import re

from bs4 import BeautifulSoup

from ..models import Item, Variant
from .base import clean, parse_price


def _ld_blocks(html: str) -> list[dict]:
    s = BeautifulSoup(html, "lxml")
    out = []
    for sc in s.select('script[type="application/ld+json"]'):
        try:
            d = json.loads(sc.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        out.extend(d if isinstance(d, list) else [d])
    return out


def parse_listing(html: str, source: str = "kupkolo") -> list[Item]:
    out = []
    for d in _ld_blocks(html):
        if d.get("@type") != "ItemList":
            continue
        for el in d.get("itemListElement", []):
            p = el.get("item") or {}
            if not p.get("url"):
                continue
            offers = p.get("offers") or {}
            price = parse_price(offers.get("lowPrice") or offers.get("price"))
            out.append(Item(source=source, url=p["url"], name=clean(p.get("name")), price=price,
                            image=(p.get("image") or [""])[0] if isinstance(p.get("image"), list) else p.get("image") or ""))
    return out


_AVAIL = {"InStock": True, "InStoreOnly": True, "LimitedAvailability": True,
          "OutOfStock": False, "BackOrder": False, "PreOrder": False, "SoldOut": False, "Discontinued": False}


def _datalayer_variants(html: str) -> dict[str, dict]:
    dec = json.JSONDecoder()
    out: dict[str, dict] = {}
    for m in re.finditer(r'"(\d+_\d+)":\{"item_id"', html):
        try:
            obj, _ = dec.raw_decode(html, m.end() - len('{"item_id"'))
        except json.JSONDecodeError:
            continue
        out[m.group(1)] = obj
    return out


def parse_detail(html: str, item: Item) -> Item:
    s = BeautifulSoup(html, "lxml")
    prod = next((d for d in _ld_blocks(html) if d.get("@type") == "Product"), None)
    dl = _datalayer_variants(html)
    if prod:
        imgs = prod.get("image")
        if isinstance(imgs, list) and imgs:
            item.image = imgs[0]
        if prod.get("gtin13"):
            item.ean = str(prod["gtin13"])
        brand = prod.get("brand")
        if isinstance(brand, dict):
            item.brand = brand.get("name", "")
        offers = prod.get("offers") or {}
        sub = offers.get("offers") if isinstance(offers, dict) else None
        if sub is None:
            sub = [offers] if isinstance(offers, dict) else offers
        variants = []
        for o in sub:
            sku = str(o.get("sku", ""))
            avail = str(o.get("availability", "")).rsplit("/", 1)[-1]
            info = dl.get(sku, {})
            size = info.get("item_variant", "")
            size = re.sub(r"^Velikost[^:]*:\s*", "", size).strip()
            variants.append(Variant(size_raw=size or "?", in_stock=_AVAIL.get(avail),
                                    price=parse_price(o.get("price")),
                                    availability=info.get("availability") or avail))
        if len(variants) == 1 and variants[0].size_raw == "?":
            item.in_stock = variants[0].in_stock
            variants = []
        item.variants = variants
        if variants:
            item.in_stock = any(v.in_stock for v in variants)
            prices = [v.price for v in variants if v.price]
            if prices:
                item.price = min(prices)
    if dl:
        first = next(iter(dl.values()))
        item.brand = item.brand or first.get("item_brand", "")
        pwd = parse_price(first.get("price_without_discount"))
        if pwd and item.price and pwd > item.price:
            item.price_orig = pwd
    params = {}
    for tb in s.select("table"):
        for tr in tb.select("tr"):
            cells = tr.find_all(["th", "td"])
            if len(cells) >= 2:
                k = clean(cells[0].get_text()).rstrip(":")
                v = clean(cells[1].get_text(" "))
                if k and v and len(k) < 40 and k.lower() not in ("výrobce", "barva"):
                    params.setdefault(k, v)
    item.params.update(params)
    desc = s.select_one(".product-description, #description, .description")
    if desc:
        item.description = clean(desc.get_text(" "))[:4000]
    item.detail_loaded = True
    return item
