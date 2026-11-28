"""Obecný adaptér pro e-shopy, které v detailu produktu publikují schema.org JSON-LD
(`Product`, nebo `ProductGroup` s `hasVariant`). Platí pro platformu wpj.cz (Kupkolo, Bikero,
Kolokram, Cyklobest), Bike-life, Katmar a další.

Konfigurace obchodu = potomek `JsonLdScraper`:
    categories   [(url, typ_kola)]
    page_url     jak vypadá N-tá stránka výpisu (format s {url} a {page})
    link_rx      regex na odkazy produktů ve výpisu (pokud výpis nemá JSON-LD ItemList)
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from ..models import Item, Variant
from .base import Scraper, clean, parse_price, stock_from_text

MAX_PAGES = 40

AVAIL = {"InStock": True, "InStoreOnly": True, "LimitedAvailability": True, "OnlineOnly": True,
         "OutOfStock": False, "BackOrder": False, "PreOrder": False, "SoldOut": False,
         "Discontinued": False, "PreSale": False}

SIZE_TOKEN = re.compile(
    r"^(?:vel(?:ikost)?\.?\s*)?(XXS|XS|S/M|M/L|L/XL|SM|MD|LG|XXL|XL|S|M|L|\d{2}(?:[.,]\d)?\s*(?:\"|”|″|cm)?"
    r"(?:\s*/\s*\d{2}(?:[.,]\d)?\s*(?:\"|”|″|cm)?)?)$", re.I)


# ---------------- JSON-LD ----------------

def ld_blocks(html: str | BeautifulSoup) -> list[dict]:
    s = html if isinstance(html, BeautifulSoup) else BeautifulSoup(html, "lxml")
    out: list[dict] = []
    for sc in s.select('script[type="application/ld+json"]'):
        try:
            d = json.loads(sc.string or sc.get_text() or "")
        except (json.JSONDecodeError, TypeError):
            continue
        stack = d if isinstance(d, list) else [d]
        for x in stack:
            if isinstance(x, dict) and "@graph" in x:
                out.extend(g for g in x["@graph"] if isinstance(g, dict))
            elif isinstance(x, dict):
                out.append(x)
    return out


def _type(d: dict) -> str:
    t = d.get("@type")
    return " ".join(t) if isinstance(t, list) else str(t or "")


def _first_offer(offers) -> dict:
    if isinstance(offers, list):
        return offers[0] if offers else {}
    if isinstance(offers, dict):
        if offers.get("offers"):
            sub = offers["offers"]
            return sub[0] if isinstance(sub, list) and sub else (sub if isinstance(sub, dict) else offers)
        return offers
    return {}


def _avail(offer: dict) -> bool | None:
    a = str(offer.get("availability", "")).rsplit("/", 1)[-1]
    return AVAIL.get(a)


def _offer_price(offers) -> float | None:
    if isinstance(offers, dict) and offers.get("lowPrice") is not None:
        return parse_price(offers.get("lowPrice"))
    return parse_price(_first_offer(offers).get("price"))


def _list_price(offers) -> float | None:
    """Původní cena z priceSpecification (ListPrice / StrikethroughPrice)."""
    o = _first_offer(offers)
    specs = o.get("priceSpecification")
    for sp in specs if isinstance(specs, list) else [specs] if specs else []:
        if isinstance(sp, dict):
            pt = str(sp.get("priceType", "")) + str(sp.get("name", ""))
            if "ListPrice" in pt or "Strikethrough" in pt or not pt:
                p = parse_price(sp.get("price"))
                if p:
                    return p
    return None


def _brand(d: dict) -> str:
    b = d.get("brand")
    if isinstance(b, dict):
        return clean(b.get("name"))
    if isinstance(b, list) and b and isinstance(b[0], dict):
        return clean(b[0].get("name"))
    return clean(b) if isinstance(b, str) else ""


def _image(d: dict) -> str:
    img = d.get("image")
    if isinstance(img, list):
        img = img[0] if img else ""
    if isinstance(img, dict):
        img = img.get("url") or img.get("contentUrl") or ""
    return img or ""


_SIZE_IN_TEXT = re.compile(
    r"(?:(?<=\s)|^)(?:\d{2}(?:[.,]\d)?\s*(?:\"|”|″)?\s*/\s*)?(XXS|XS|S/M|M/L|XXL|XL|S|M|L)(?=$|[\s,)/-])"
    r"|(?:(?<=\s)|^)(\d{2}(?:[.,]\d)?\s*(?:\"|”|″|cm))(?=$|[\s,)/-])")


def size_from_variant_name(variant_name: str, group_name: str) -> str | None:
    """'KTM Ultra 1964 Pro 29 Black L' vs 'KTM Ultra 1964 Pro 29 Black' -> 'L';
    'AMULET 29" Shift 7.1 2026 19/L - kosmetická vada' -> 'L'."""
    vn, gn = clean(variant_name), clean(group_name)
    if gn and vn.lower().startswith(gn.lower()):
        rest = vn[len(gn):]
    else:
        # společný začátek slov
        a, b = vn.split(), gn.split()
        i = 0
        while i < min(len(a), len(b)) and a[i].lower() == b[i].lower():
            i += 1
        rest = " ".join(a[i:]) if i else vn.rsplit(" ", 1)[-1]
    rest = rest.strip(" -–,()")
    if not rest:
        return None
    if SIZE_TOKEN.match(rest):
        return rest
    m = _SIZE_IN_TEXT.search(rest)
    if m:
        return (m.group(1) or m.group(2)).strip()
    return None


def _selector_sizes(soup: BeautifulSoup) -> list[tuple[str, str]]:
    """wpj.cz výběr varianty: 'Velikost rámu | M | Skladem | L | Na dotaz' -> [('M','Skladem'), ('L','Na dotaz')]."""
    box = soup.select_one("[class*=VariantSelector]")
    if not box:
        return []
    toks = [clean(x) for x in box.get_text("|").split("|") if clean(x)]
    out = []
    for i, tok in enumerate(toks):
        if SIZE_TOKEN.match(tok) and not tok.lower().startswith("vel"):
            nxt = toks[i + 1] if i + 1 < len(toks) and not SIZE_TOKEN.match(toks[i + 1]) else ""
            out.append((tok, nxt))
    return out


def _html_variant_sizes(soup: BeautifulSoup) -> dict[str, tuple[str, str]]:
    """wpj.cz: bloky `.variant` s odkazem `?vid=N`, velikostí a dostupností. Vrací {vid: (size, avail)}."""
    out = {}
    for v in soup.select(".variant"):
        a = v.select_one("a[href*='vid=']")
        if not a:
            continue
        vid = parse_qs(urlparse(a["href"]).query).get("vid", [""])[0]
        attrs = [clean(x.get_text()) for x in v.select(".commonAttributes .attr, .attr")]
        size = next((x for x in attrs if SIZE_TOKEN.match(x)), "")
        av = v.select_one(".AvailabilityInfo, [class*=Availability]")
        out[vid] = (size, clean(av.get_text()) if av else "")
    return out


def prestashop_sizes(soup: BeautifulSoup) -> list[str]:
    """PrestaShop: `.product-variants-item` s popiskem 'velikost…' a radio/select hodnotami."""
    out: list[str] = []
    for box in soup.select(".product-variants-item"):
        label = clean((box.select_one(".control-label") or box).get_text(" ")).lower()
        if "velik" not in label and "size" not in label:
            continue
        for el in box.select(".radio-label, option"):
            v = clean(el.get_text())
            if v and v not in out:
                out.append(v)
    return out


def parse_params(soup: BeautifulSoup) -> dict[str, str]:
    """Parametry z tabulek (th/td i td/td) a definičních seznamů (dt/dd)."""
    params: dict[str, str] = {}
    for tr in soup.select("table tr"):
        cells = [c for c in tr.find_all(["th", "td"], recursive=False) if clean(c.get_text()) not in ("", ":")]
        if len(cells) == 2:
            k = clean(cells[0].get_text()).rstrip(":").strip()
            v = clean(cells[1].get_text(" "))
            if k and v and len(k) <= 40 and len(v) <= 400:
                params.setdefault(k, v)
    for row in soup.select("[class*=param] [class*=row], [class*=Param] [class*=row], [class*=spec] [class*=row], [class*=spec] li"):
        lab = row.select_one("[class*=label], [class*=name], [class*=title], dt, th")
        val = row.select_one("[class*=value], dd, td")
        if lab and val and lab is not val:
            k, v = clean(lab.get_text()).rstrip(":"), clean(val.get_text(" "))
            if k and v and len(k) <= 40 and len(v) <= 400:
                params.setdefault(k, v)
    for dl in soup.select("dl"):
        for dt in dl.find_all("dt"):
            dd = dt.find_next_sibling("dd")
            if dd:
                k, v = clean(dt.get_text()).rstrip(":"), clean(dd.get_text(" "))
                if k and v and len(k) <= 40 and len(v) <= 400:
                    params.setdefault(k, v)
    return params


def rider_heights_from_params(params: dict[str, str]) -> dict[str, tuple[int, int]]:
    """Tabulka 'Velikost – Výška jezdce' rozparsovaná jako parametry: {'M': '165 - 175'} -> {'M': (165, 175)}."""
    out = {}
    for k, v in params.items():
        m = re.fullmatch(r"\s*(\d{3})\s*[-–]\s*(\d{3})\s*(?:cm)?\s*", v)
        if m and SIZE_TOKEN.match(k.strip()):
            out[k.strip().upper()] = (int(m.group(1)), int(m.group(2)))
    return out


def parse_jsonld_detail(html: str, item: Item) -> Item:
    soup = BeautifulSoup(html, "lxml")
    blocks = ld_blocks(soup)
    group = next((d for d in blocks if "ProductGroup" in _type(d)), None)
    prod = next((d for d in blocks if _type(d) == "Product" or "Product" in _type(d).split()), None)
    main = group or prod
    if main:
        item.brand = _brand(main) or item.brand
        item.image = _image(main) or item.image
        if main.get("gtin13") or main.get("gtin"):
            item.ean = str(main.get("gtin13") or main.get("gtin"))
        if main.get("description") and not item.description:
            item.description = clean(BeautifulSoup(str(main["description"]), "lxml").get_text(" "))[:4000]

    if not item.image:
        og = soup.select_one('meta[property="og:image"], meta[itemprop=image], link[rel=image_src], img[itemprop=image]')
        if og is not None:
            item.image = urljoin(item.url or "", og.get("content") or og.get("href") or og.get("src") or "")
    html_sizes = _html_variant_sizes(soup)
    variants: list[Variant] = []
    if group:
        hv = group.get("hasVariant") or []
        group_variants = [v for v in (hv if isinstance(hv, list) else [hv]) if isinstance(v, dict)]
        for v in group_variants:
            offer = _first_offer(v.get("offers"))
            vid = parse_qs(urlparse(str(offer.get("url") or v.get("url") or "")).query).get("vid", [""])[0] \
                or str(v.get("identifier") or "")
            hs, havail = html_sizes.get(vid, ("", ""))
            size = clean(str(v.get("size") or "")) or size_from_variant_name(v.get("name", ""), group.get("name", "")) or hs
            if isinstance(v.get("size"), dict):
                size = clean(v["size"].get("name", "")) or hs
            variants.append(Variant(size_raw=size or "?", in_stock=_avail(offer),
                                    price=parse_price(offer.get("price")), availability=havail))
        # stejná velikost ve více barvách: varianty bez velikosti zahodit, pokud máme jiné
        if any(v.size_raw != "?" for v in variants):
            variants = [v for v in variants if v.size_raw != "?"]
        else:
            variants = [Variant(size_raw=sz, in_stock=stock_from_text(av), availability=av)
                        for sz, av in _selector_sizes(soup)]
        prices = [v.price for v in variants if v.price]
        if prices:
            item.price = min(prices)
        stocks = [v.in_stock for v in variants]
        if any(stocks):
            item.in_stock = True
        elif stocks and all(s is False for s in stocks):
            item.in_stock = False
        if not variants:
            offs = [_first_offer(v.get("offers")) for v in group_variants]
            ps = [parse_price(o.get("price")) for o in offs if o.get("price") is not None]
            if ps:
                item.price = min(ps)
            av = [_avail(o) for o in offs]
            if av:
                item.in_stock = any(av)
        lp = _list_price(group_variants[0].get("offers")) if group_variants else None
        if lp and item.price and lp > item.price:
            item.price_orig = lp
    elif prod:
        offers = prod.get("offers")
        sub = offers.get("offers") if isinstance(offers, dict) and isinstance(offers.get("offers"), list) else None
        if sub and len(sub) > 1:
            for o in sub:
                size = clean(str(o.get("name") or o.get("sku") or ""))
                variants.append(Variant(size_raw=size, in_stock=_avail(o), price=parse_price(o.get("price"))))
            variants = [v for v in variants if SIZE_TOKEN.match(v.size_raw)]
        p = _offer_price(offers)
        if p:
            item.price = p
        a = _avail(_first_offer(offers))
        if a is not None:
            item.in_stock = a
        lp = _list_price(offers)
        if lp and item.price and lp > item.price:
            item.price_orig = lp

    if not variants:
        variants = [Variant(size_raw=sz, price=item.price) for sz in prestashop_sizes(soup)]

    params = parse_params(soup)
    heights = rider_heights_from_params(params)
    for k in list(params):
        if k.strip().upper() in heights:
            params.pop(k)
    item.params.update(params)
    for v in variants:
        h = heights.get(v.size_raw.strip().upper())
        if h:
            v.rider_min, v.rider_max = h
    if not item.availability:
        for v in variants:
            if v.in_stock and v.availability:
                item.availability = v.availability
                break
    if variants or not item.variants:   # velikosti z výpisu nepřepisujeme prázdným seznamem
        item.variants = variants
    for v in item.variants:
        h = heights.get(v.size_raw.strip().upper())
        if h and not v.rider_min:
            v.rider_min, v.rider_max = h
    item.detail_loaded = True
    return item


# ---------------- výpis ----------------

def parse_itemlist(html: str, source: str, category: str, base_url: str) -> list[Item]:
    out = []
    for d in ld_blocks(html):
        if "ItemList" not in _type(d):
            continue
        for el in d.get("itemListElement", []):
            p = el.get("item") if isinstance(el.get("item"), dict) else el
            url = p.get("url") or (el.get("url") if isinstance(el, dict) else None)
            if not url:
                continue
            offers = p.get("offers") or {}
            out.append(Item(source=source, url=urljoin(base_url, url), name=clean(p.get("name")),
                            price=_offer_price(offers) if offers else None, image=_image(p), category=category))
    return out


def parse_links(html: str, source: str, category: str, base_url: str, link_rx: str) -> list[Item]:
    """Výpis bez JSON-LD: odkazy podle regexu, název z textu odkazu/obrázku, cena dočte detail."""
    s = BeautifulSoup(html, "lxml")
    out: dict[str, Item] = {}
    for a in s.select("a[href]"):
        href = a["href"]
        if not re.search(link_rx, href):
            continue
        url = urljoin(base_url, href).split("#")[0]
        name = clean(a.get("title") or a.get_text(" "))
        if not name:
            img = a.select_one("img[alt]")
            name = clean(img["alt"]) if img else ""
        it = out.get(url)
        if it is None:
            out[url] = Item(source=source, url=url, name=name, category=category)
        elif len(name) > len(it.name):
            it.name = name
    return [i for i in out.values() if i.name]


@dataclass
class CardSpec:
    """CSS selektory karty produktu ve výpisu (pro obchody bez JSON-LD ve výpisu)."""
    card: str
    link: str = "a[href]"
    name: str | None = None          # jinak text/title odkazu
    price: str | None = None
    price_last: bool = False         # cena = poslední prvek odpovídající selektoru `price`
    orig: str | None = None          # původní (přeškrtnutá) cena
    stock: str | None = None
    sizes: str | None = None         # štítky velikostí na kartě
    size_on_class: str | None = None   # třída štítku velikosti, která znamená "skladem"
    size_off_class: str | None = None  # třída štítku velikosti, která znamená "není skladem"
    image: str = "img"


def parse_cards(html: str, source: str, category: str, base_url: str, spec: CardSpec) -> list[Item]:
    s = BeautifulSoup(html, "lxml")
    out: dict[str, Item] = {}
    for card in s.select(spec.card):
        a = card.select_one(spec.link)
        if not a or not a.get("href"):
            continue
        url = urljoin(base_url, a["href"]).split("#")[0]
        if url in out:
            continue
        name_el = card.select_one(spec.name) if spec.name else None
        name = clean(name_el.get_text(" ") if name_el else (a.get("title") or a.get_text(" ")))
        if not name:
            img = card.select_one("img[alt]")
            name = clean(img["alt"]) if img else ""
        price = orig = None
        if spec.price and card.select(spec.price):
            el = card.select(spec.price)[-1 if spec.price_last else 0]
            price = parse_price(el.get_text(" "))
        if spec.orig and card.select_one(spec.orig):
            orig = parse_price(card.select_one(spec.orig).get_text(" "))
            if orig and price and orig <= price:
                orig = None
        avail = clean(card.select_one(spec.stock).get_text(" ")) if spec.stock and card.select_one(spec.stock) else ""
        img = card.select_one(spec.image)
        image = ""
        if img is not None:
            image = img.get("data-src") or img.get("src") or ""
            if image.startswith("data:"):
                image = img.get("data-src", "")
            image = urljoin(base_url, image.split()[0]) if image else ""
        variants = []
        if spec.sizes:
            for el in card.select(spec.sizes):
                sz = clean(el.get_text(" "))
                if not sz or len(sz) > 16:
                    continue
                cls = " ".join(el.get("class") or []) + " " + " ".join(
                    c for ch in el.find_all(True) for c in (ch.get("class") or []))
                stock = None
                if spec.size_on_class:
                    stock = spec.size_on_class in cls
                if spec.size_off_class and spec.size_off_class in cls:
                    stock = False
                variants.append(Variant(size_raw=sz, in_stock=stock, price=price))
        if name:
            out[url] = Item(source=source, url=url, name=name, price=price, price_orig=orig,
                            in_stock=stock_from_text(avail), availability=avail, image=image,
                            category=category, variants=variants)
    return list(out.values())


def rel_next(html: str) -> str | None:
    """Odkaz na další stránku výpisu z <link rel="next"> nebo <a rel="next">."""
    for rx in (r'<(?:link|a)\b[^>]*\brel="next"[^>]*\bhref="([^"]+)"', r'<(?:link|a)\b[^>]*\bhref="([^"]+)"[^>]*\brel="next"'):
        m = re.search(rx, html)
        if m:
            return m.group(1).replace("&amp;", "&")
    return None


class JsonLdScraper(Scraper):
    categories: list[tuple[str, str]] = []
    page_url = "{url}?page={page}"
    page_base = 0                    # posun čísla stránky (-1, když obchod čísluje stránky od 0)
    link_rx: str | None = None       # None = výpis z JSON-LD ItemList
    url_filter: str | None = None    # regex, který musí URL produktu splnit (např. jen kola, ne díly)
    cards: CardSpec | None = None    # výpis z karet podle CSS selektorů

    async def list_items(self) -> list[Item]:
        items: dict[str, Item] = {}
        for cat, kind in self.categories:
            url: str | None = cat
            for page in range(1, MAX_PAGES + 1):
                try:
                    html = await self.http.get(url)
                except httpx.HTTPStatusError as e:
                    if page > 1 and e.response.status_code in (404, 410):
                        break   # za poslední stránkou výpisu
                    raise
                found = self.parse_listing(html, kind)
                new = [i for i in found if i.url not in items]
                for it in new:
                    items[it.url] = it
                if not new:
                    break
                # přednostně <link rel="next">, jinak šablona stránkování
                nxt = rel_next(html)
                if nxt:
                    url = urljoin(urljoin(self.base_url, url), nxt)
                elif self.page_url:
                    url = self.page_url.format(url=cat, page=page + 1 + self.page_base, sep="&" if "?" in cat else "?")
                else:
                    break
        return list(items.values())

    def parse_listing(self, html: str, kind: str) -> list[Item]:
        if self.cards:
            items = parse_cards(html, self.name, kind, self.base_url, self.cards)
        elif self.link_rx:
            items = parse_links(html, self.name, kind, self.base_url, self.link_rx)
        else:
            items = parse_itemlist(html, self.name, kind, self.base_url)
        if self.url_filter:
            items = [i for i in items if re.search(self.url_filter, i.url)]
        return items

    async def load_detail(self, item: Item) -> Item:
        return parse_jsonld_detail(await self.http.get(item.url), item)

