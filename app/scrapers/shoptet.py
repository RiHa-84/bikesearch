"""Obecný adaptér pro e-shopy na platformě Shoptet (velká část českých cykloshopů).

Výpis kategorie: `.product .p` s mikrodaty (cena, dostupnost), stránkování `/strana-N/`.
Detail: `<select id="simple-variants-select">` s velikostmi a skladem, tabulka parametrů
`.extended-description .detail-parameters`, značka v itemprop="brand".
"""
from __future__ import annotations

import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from ..models import Item, Variant
from .base import Scraper, clean, parse_price, stock_from_text

MAX_PAGES = 60


class ShoptetScraper(Scraper):
    categories: list[tuple[str, str]] = []   # [(url, typ kola)]

    async def list_items(self) -> list[Item]:
        items: dict[str, Item] = {}
        for cat, kind in self.categories:
            page = 1
            while page <= MAX_PAGES:
                url = cat if page == 1 else f"{cat.rstrip('/')}/strana-{page}/"
                html = await self.http.get(url)
                found, last_page = parse_listing(html, self.base_url, self.name, kind)
                for it in found:
                    items.setdefault(it.url, it)
                if not found or page >= last_page:
                    break
                page += 1
        return list(items.values())

    async def load_detail(self, item: Item) -> Item:
        html = await self.http.get(item.url)
        return parse_detail(html, item)


def parse_listing(html: str, base_url: str, source: str, category: str = "") -> tuple[list[Item], int]:
    s = BeautifulSoup(html, "lxml")
    out: list[Item] = []
    for p in s.select(".products .product .p, .product .p[data-micro='product']"):
        a = p.select_one("a.name") or p.select_one("a.image")
        if not a or not a.get("href"):
            continue
        url = urljoin(base_url, a["href"])
        name_el = p.select_one("[data-micro='name']") or a
        offer = p.select_one("[data-micro='offer']")
        price = parse_price(offer.get("data-micro-price")) if offer else None
        if price is None:
            price = parse_price(_text(p.select_one(".price-final")))
        orig = parse_price(_text(p.select_one(".price-standard")))
        if orig is not None and price is not None and orig <= price:
            orig = None
        avail = clean(_text(p.select_one(".availability")))
        in_stock = stock_from_text(avail)
        if in_stock is None and offer is not None:
            micro = offer.get("data-micro-availability", "")
            in_stock = "InStock" in micro if micro else None
        img = p.select_one("img")
        image = ""
        if img is not None:
            image = img.get("data-micro-image") or img.get("data-src") or img.get("src") or ""
            if image.startswith("data:"):
                image = img.get("data-src", "")
        out.append(Item(
            source=source, url=url, name=clean(name_el.get_text()), price=price, price_orig=orig,
            in_stock=in_stock, availability=avail, image=image, category=category,
        ))
    last = 1
    for a in s.select(".pagination a, .pagination-wrapper a"):
        m = re.search(r"/strana-(\d+)/", a.get("href", ""))
        if m:
            last = max(last, int(m.group(1)))
    return out, last


def parse_detail(html: str, item: Item) -> Item:
    s = BeautifulSoup(html, "lxml")

    brand = s.select_one("[itemprop='brand'] meta[itemprop='name']")
    if brand and brand.get("content"):
        item.brand = clean(brand["content"])
    else:
        m = re.search(r'"manufacturer"\s*:\s*"([^"]+)"', html)
        if m:
            item.brand = m.group(1).encode().decode("unicode_escape") if "\\u" in m.group(1) else m.group(1)
    gtin = s.select_one("meta[itemprop^='gtin']")
    if gtin and gtin.get("content"):
        item.ean = gtin["content"].strip()
    og = s.select_one("meta[property='og:image']")
    if og and og.get("content"):
        item.image = og["content"]

    # Parametry
    params: dict[str, str] = {}
    for tr in s.select(".extended-description tr, .detail-parameters tr, #description table tr, .basic-description table tr"):
        cells = tr.find_all(["th", "td"], recursive=False)
        cells = [c for c in cells if clean(c.get_text()) not in ("", ":")]
        if len(cells) < 2:
            continue
        k = clean(cells[0].get_text()).rstrip(":").strip()
        v = clean(cells[1].get_text(" "))
        if len(k) > 40:
            continue
        if k and v and k.lower() not in ("varianta", "kategorie", "ean", "můžeme doručit do", "kód"):
            v = re.sub(r"\s+,", ",", v)
            params.setdefault(k, v)
    desc = s.select_one("#description .basic-description, .basic-description, #description")
    if desc:
        item.description = clean(desc.get_text(" "))[:4000]
    item.params.update(params)

    # Varianty (velikosti)
    variants: list[Variant] = []
    for opt in s.select("select#simple-variants-select option, select[name='priceId'] option"):
        if not opt.get("value"):
            continue
        variants.append(_variant_from_text(clean(opt.get_text()), opt.get("data-customerprice")))
    if not variants:
        # Shoptet "split" varianty – parametr velikost jako samostatný select
        for sel in s.select("select.hidden-split-parameter, select[data-parameter-name]"):
            label = (sel.get("data-parameter-name") or "").lower()
            if "velikost" in label or "rám" in label:
                for opt in sel.select("option"):
                    if opt.get("value"):
                        variants.append(Variant(size_raw=clean(opt.get_text())))
    if not variants:
        # tabulka variant (některé šablony)
        for row in s.select(".variant-list .table-row, table.variants tr"):
            txt = clean(row.get_text(" "))
            if txt:
                variants.append(_variant_from_text(txt, None))
    if not variants:
        # obchody, které mají každou velikost jako samostatný produkt ("Kona Kahuna vel. S")
        m = _size_in_name.search(item.name)
        if m:
            variants.append(Variant(size_raw=m.group(1).strip(), in_stock=item.in_stock, price=item.price,
                                    availability=item.availability))
    if not variants:
        # nabízené velikosti jen jako parametr ("Velikost rámu: S, M, L, XL"), sklad za celé kolo
        for k, v in item.params.items():
            if re.search(r"velikost(?:i)? r[aá]mu|^velikosti$", k, re.I):
                for sz in re.split(r"\s*[,;]\s*", v):
                    if sz and len(sz) <= 12:
                        variants.append(Variant(size_raw=sz, price=item.price))
                break
        heights = next((v for k, v in item.params.items() if re.search(r"výška (?:postavy|jezdce)", k, re.I)), "")
        rngs = re.findall(r"(\d{3})\s*[-–]\s*(\d{3})", heights)
        if variants and len(rngs) == len(variants):
            for var, (lo, hi) in zip(variants, rngs):
                var.rider_min, var.rider_max = int(lo), int(hi)
    item.variants = variants

    # Cena z detailu (přesnější, i když byla na výpisu)
    price_el = s.select_one(".p-final-price-wrapper .price-final-holder, .price-final strong, .price-final")
    if price_el and not variants:
        p = parse_price(price_el.get_text())
        if p:
            item.price = p
    std = s.select_one(".p-final-price-wrapper .price-standard, .price-standard span")
    if std:
        po = parse_price(std.get_text())
        if po and item.price and po > item.price:
            item.price_orig = po
    if variants:
        stock_prices = [v.price for v in variants if v.price]
        if stock_prices and item.price is None:
            item.price = min(stock_prices)
        if any(v.in_stock for v in variants):
            item.in_stock = True
        elif all(v.in_stock is False for v in variants):
            item.in_stock = False
    item.detail_loaded = True
    return item


_price_tail = re.compile(r"\(\s*([\d\s\u00a0]+(?:,\d+)?)\s*Kč\s*\)\s*$")
_size_in_name = re.compile(r"\bvel(?:ikost)?\.?\s*:?\s*(XXS|XS|S|M|L|XL|XXL|\d{2}(?:[.,]\d)?\s*(?:\"|”|″|palc\w*|cm)?)(?![\w])", re.I)


def _variant_from_text(text: str, price_attr: str | None) -> Variant:
    """Rozebere text volby varianty Shoptetu, např.
    'Varianta: XS - Na dotaz  (14 552 Kč)'
    'Velikost rámu: XL, Výška jezdce: 185 - 200 cm, Průměr kol: 29" - Skladem >5 ks (15 290 Kč)'
    """
    price = parse_price(price_attr) if price_attr else None
    m = _price_tail.search(text)
    if m:
        price = price or parse_price(m.group(1))
        text = text[:m.start()].strip()
    label, avail = (text.rsplit(" - ", 1) + [""])[:2] if " - " in text else (text, "")
    # rozsah výšky "185 - 200 cm" nesmí být brán jako dostupnost
    if re.match(r"^\d{2,3}\s*cm", avail.strip()):
        label, avail = text, ""
    size, rmin, rmax = label, None, None
    if ":" in label:
        pairs = {}
        for part in re.split(r",\s*(?=[^,:]+:)", label):
            if ":" in part:
                k, v = part.split(":", 1)
                pairs[k.strip().lower()] = v.strip()
        size = next((v for k, v in pairs.items() if "velikost" in k or "rám" in k), None) \
            or next((v for k, v in pairs.items() if "varianta" in k), None) or label
        height = next((v for k, v in pairs.items() if "výška" in k or "vyska" in k), "")
        hm = re.search(r"(\d{3})\s*[-–]\s*(\d{3})", height)
        if hm:
            rmin, rmax = int(hm.group(1)), int(hm.group(2))
    size = re.sub(r"^(Varianta|Velikost)\s*:\s*", "", size).strip()
    return Variant(size_raw=size, in_stock=stock_from_text(avail), price=price, availability=clean(avail),
                   rider_min=rmin, rider_max=rmax)


def _text(el) -> str:
    return el.get_text(" ") if el is not None else ""


# ---------- konkrétní obchody ----------

class Velosport(ShoptetScraper):
    name = "velosport"
    label = "Velosport Valenta"
    base_url = "https://www.velosport.cz/"
    categories = [("/horska-kola/", "mtb"), ("/krosova-a-mestska-kola/", "cross"), ("/gravel-kola/", "gravel")]


class BikeCentrum(ShoptetScraper):
    name = "bikecentrum"
    label = "Bike-centrum"
    base_url = "https://www.bike-centrum.cz/"
    categories = [("/horska-kola/", "mtb"), ("/krosova-kola/", "cross"), ("/gravel/", "gravel")]


class Bikemax(ShoptetScraper):
    name = "bikemax"
    label = "Bikemax"
    base_url = "https://www.bikemax.cz/"
    categories = [("/horska-kola/", "mtb"), ("/krosova-a-trekingova-kola/", "cross"),
                  ("/gravel-kola--sterkolety/", "gravel")]


class Bikeway(ShoptetScraper):
    name = "bikeway"
    label = "Bikeway (Specialized)"
    base_url = "https://www.bikeway.cz/"
    categories = [("/horska-kola/", "mtb"), ("/krosova--trekingova-kola/", "cross"), ("/gravel-kola/", "gravel")]


class MtbShop(ShoptetScraper):
    name = "mtbshop"
    label = "MTBshop"
    base_url = "https://www.mtbshop.cz/"
    categories = [("/horska-kola-29--pevna/", "mtb"), ("/horska-kola-celoodpruzena-29/", "mtb"),
                  ("/horska-pevna-29-carbon/", "mtb"), ("/kola-27-5-palcu/", "mtb"),
                  ("/krosove/", "cross"), ("/gravel/", "gravel")]
