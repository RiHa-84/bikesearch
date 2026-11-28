"""Kolasport.cz (PrestaShop) – výpis `.product-miniature`, detail z JSON-LD + výběru velikostí.

Kolasport u velikostí uvádí výšku jezdce podle tabulky výrobce – tu přebíráme.
Sklad po jednotlivých velikostech web nezveřejňuje; nabízené velikosti jsou ty,
které lze objednat, dostupnost je na úrovni produktu.
"""
from __future__ import annotations

import json
import re

from bs4 import BeautifulSoup

from ..models import Item, Variant
from .base import Scraper, clean, parse_price, stock_from_text

MAX_PAGES = 40


class Kolasport(Scraper):
    name = "kolasport"
    label = "Kolasport"
    base_url = "https://kolasport.cz/"
    categories = [("/651-horska-kola", "mtb"), ("/652-krosova-kola", "cross"),
                  ("/655-mestska-a-trekingova-kola", "trek"), ("/654-gravel-kola", "gravel")]

    async def list_items(self) -> list[Item]:
        items: dict[str, Item] = {}
        for cat, kind in self.categories:
            for page in range(1, MAX_PAGES + 1):
                html = await self.http.get(cat if page == 1 else f"{cat}?page={page}")
                found, has_next = parse_listing(html, self.name)
                new = [i for i in found if i.url not in items]
                for it in new:
                    it.category = kind
                    items[it.url] = it
                if not new or not has_next:
                    break
        return list(items.values())

    async def load_detail(self, item: Item) -> Item:
        return parse_detail(await self.http.get(item.url), item)


def parse_listing(html: str, source: str = "kolasport") -> tuple[list[Item], bool]:
    s = BeautifulSoup(html, "lxml")
    out = []
    for a in s.select("article.product-miniature"):
        link = a.select_one("a.product-miniature__title")
        if not link:
            continue
        url = link["href"].split("#")[0]
        url = re.sub(r"/(\d+)-\d+-", r"/\1-", url)  # bez id kombinace -> kanonická URL produktu
        img = a.select_one("img")
        avail = clean(a.select_one(".ks-stock").get_text()) if a.select_one(".ks-stock") else ""
        rrp = a.select_one(".ks-rrp, .regular-price")
        price = parse_price(a.select_one(".product-miniature__price").get_text()) if a.select_one(".product-miniature__price") else None
        orig = parse_price(rrp.get_text()) if rrp else None
        if orig and price and orig <= price:
            orig = None
        brand = a.select_one(".product-miniature__brand")
        out.append(Item(
            source=source, url=url, name=clean(link.get_text()), price=price, price_orig=orig,
            in_stock=stock_from_text(avail), availability=avail,
            brand=clean(brand.get_text()) if brand else "",
            image=(img.get("data-full-size-image-url") or img.get("src") or "") if img else "",
        ))
    has_next = bool(re.search(r"[?&]page=\d+", html)) and bool(
        s.select_one("a[rel='next'], .pagination .next, a.next")
        or re.search(r'href="[^"]*\?page=(\d+)"', html))
    return out, has_next


def parse_detail(html: str, item: Item) -> Item:
    s = BeautifulSoup(html, "lxml")
    for sc in s.select('script[type="application/ld+json"]'):
        try:
            d = json.loads(sc.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        if d.get("@type") != "Product":
            continue
        for p in d.get("additionalProperty", []):
            k, v = clean(p.get("name")), clean(str(p.get("value", "")))
            if k and v and k not in ("Barva",):
                item.params.setdefault(k, v)
        if isinstance(d.get("brand"), dict):
            item.brand = d["brand"].get("name") or item.brand
        if d.get("gtin13"):
            item.ean = str(d["gtin13"])
        imgs = d.get("image")
        if isinstance(imgs, list) and imgs:
            item.image = imgs[0]
        if d.get("description"):
            item.description = clean(d["description"])[:4000]

    details = s.select_one(".js-product-details[data-product]")
    if details:
        try:
            pd = json.loads(details["data-product"])
            item.price = parse_price(pd.get("price_amount")) or item.price
            reg = parse_price(pd.get("regular_price_amount"))
            if reg and item.price and reg > item.price:
                item.price_orig = reg
            msg = pd.get("availability_message") or ""
            if msg:
                item.availability = clean(msg)
            # stejné pravidlo jako ve výpisu ("Dostupné u dodavatele" = není na skladě obchodu)
            from_text = stock_from_text(item.availability)
            if from_text is not None:
                item.in_stock = from_text
            elif pd.get("availability"):
                item.in_stock = pd["availability"] in ("available", "in_stock", "last_remaining_items")
        except (ValueError, KeyError):
            pass

    variants = []
    for fs in s.select(".js-product-variants fieldset"):
        legend = clean(fs.select_one("legend").get_text()) if fs.select_one("legend") else ""
        if "velikost" not in legend.lower():
            continue
        for radio in fs.select(".product-variant__radio, li"):
            inp = radio.select_one("input")
            lab = radio.select_one("label")
            if not lab:
                continue
            hidden = lab.select(".visually-hidden")
            for h in hidden:
                h.decompose()
            height_el = lab.select_one(".ks-m11h")
            rmin = rmax = None
            if height_el:
                m = re.search(r"(\d{3})\s*[–-]\s*(\d{3})", height_el.get_text())
                if m:
                    rmin, rmax = int(m.group(1)), int(m.group(2))
                height_el.decompose()
            size = clean(lab.get_text())
            disabled = inp is not None and (inp.has_attr("disabled") or "disabled" in (inp.get("class") or []))
            variants.append(Variant(size_raw=size, in_stock=False if disabled else None,
                                    price=item.price, rider_min=rmin, rider_max=rmax,
                                    availability="nedostupné" if disabled else ""))
        for opt in fs.select("select option"):
            if opt.get("value"):
                variants.append(Variant(size_raw=clean(opt.get_text()), price=item.price))
    item.variants = variants
    item.detail_loaded = True
    return item
