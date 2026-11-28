"""Obchody s vlastní strukturou HTML: výpis z karet produktů (CSS selektory), detail obecným
parserem (JSON-LD, pokud je, + tabulky parametrů) a případně vlastní doplněk."""
from __future__ import annotations

import html as htmllib
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from ..models import Item, Variant
from .base import clean, parse_price, stock_from_text
from .jsonld import CardSpec, JsonLdScraper, parse_jsonld_detail


class OneMove(JsonLdScraper):
    """Mojekolo.cz (nově OneMove) – detail má JSON-LD ProductGroup s velikostmi a skladem."""
    name = "onemove"
    label = "Mojekolo / OneMove"
    base_url = "https://www.onemove.store/"
    page_url = None  # rel="next"
    cards = CardSpec(card=".product-list-item", link="a[href][title]",
                     orig=".product-list-item__price--old")
    categories = [("/cs/cyklistika/jizdni-kola/horska-kola/", "mtb"),
                  ("/cs/cyklistika/jizdni-kola/celoodpruzena-kola/", "mtb"),
                  ("/cs/cyklistika/jizdni-kola/crossova-a-trekingova-kola/", "cross"),
                  ("/cs/cyklistika/jizdni-kola/gravel-a-cyklokrosova-kola/", "gravel")]


class SterbaBike(JsonLdScraper):
    """ŠtěrbaBike – JSON-LD Product (cena, sklad), velikosti s dostupností v přepínačích `.size-input`."""
    name = "sterbabike"
    label = "ŠtěrbaBike"
    base_url = "https://www.sterbabike.cz/"
    page_base = -1   # ?page=1 je druhá stránka
    cards = CardSpec(card=".card-product", link="h2 a[href]", price=".card-product__more__price strong",
                     orig=".card-product__more__price small", stock=".card-product__stock",
                     sizes=".size-list a")   # is-active = nabízená velikost, ne skladem; sklad dočte detail
    categories = [("/horska-kola-mtb", "mtb"), ("/trekingova-urban", "trek"), ("/gravel-cx", "gravel")]

    async def load_detail(self, item: Item) -> Item:
        html = await self.http.get(item.url)
        item = parse_jsonld_detail(html, item)
        sizes = sterba_sizes(html)
        if sizes:
            item.variants = sizes
            if any(v.in_stock for v in sizes):
                item.in_stock = True
        return item


def sterba_sizes(html: str) -> list[Variant]:
    out = []
    for lab in BeautifulSoup(html, "lxml").select(".size-input label"):
        inp, span = lab.select_one("input"), lab.select_one("span")
        if not span:
            continue
        stock_html = htmllib.unescape(inp.get("data-sklad", "")) if inp else ""
        avail = clean(BeautifulSoup(stock_html, "lxml").get_text(" ")) if stock_html else ""
        size = clean(span.get_text()).replace('"', "").strip()
        m = re.match(r"^(\d{2}(?:[.,]\d)?)\s*\((\w+)\)$", size)   # '19 (L)' -> 'L'
        if m:
            size = m.group(2)
        out.append(Variant(size_raw=size, in_stock=stock_from_text(avail) if avail else "available" in (span.get("class") or []),
                           price=parse_price(inp.get("data-pricestrong")) if inp else None, availability=avail))
    return out


class KurSport(JsonLdScraper):
    """KUR sport – každá velikost je samostatný produkt, ale karta výpisu ukazuje všechny velikosti.
    Cena a sklad z karty, parametry z detailu."""
    name = "kursport"
    label = "KUR sport"
    base_url = "https://www.kursport.cz/"
    page_url = "{url}?eshopGrid-p={page}"
    cards = CardSpec(card=".card-product", link="a.variant-link[href]", name=".card-product__label",
                     price=".card-product__footer__price strong", orig=".card-product__footer__price small",
                     stock=".card-product__footer__stock", sizes=".card-product__sizes a strong")
    def parse_listing(self, html: str, kind: str) -> list[Item]:
        # Odkaz karty míří na náhodnou velikost – jako adresu bereme stabilně první z odkazů na velikosti.
        items = super().parse_listing(html, kind)
        stable = {}
        for card in BeautifulSoup(html, "lxml").select(".card-product"):
            a = card.select_one("a.variant-link[href]")
            sizes = sorted(urljoin(self.base_url, x["href"]) for x in card.select(".card-product__sizes a[href]"))
            if a and sizes:
                stable[urljoin(self.base_url, a["href"]).split("#")[0]] = sizes[0]
        for it in items:
            it.url = stable.get(it.url, it.url)
        return items

    categories = [("/pevna-horska-kola", "mtb"), ("/celoodpruzena-horska-kola", "mtb"),
                  ("/damska-horska-kola", "mtb"), ("/panska-trekingova-kola", "trek"),
                  ("/damska-trekingova-kola", "trek"), ("/gravel-kola", "gravel")]


class Axit(JsonLdScraper):
    """Axit – výpis z karet, velikosti se skladem v detailu (`.detail-variants .item`)."""
    name = "axit"
    label = "Axit"
    base_url = "https://www.axit.cz/"
    page_url = "{url}?strana={page}"
    page_base = -1   # ?strana=0 je první stránka
    cards = CardSpec(card="div.wrap:has(> .info-box)", link="h3 a[href]", price=".info-box .price",
                     orig=".info-box .original-price", stock=".availability")
    categories = [("/pevna-29er/", "mtb"), ("/celoodpruzena-29er/", "mtb"), ("/pevna-27-5er/", "mtb"),
                  ("/celoodpruzena-27-5er/", "mtb"), ("/pevna-26er/", "mtb"),
                  ("/krosova-kola/", "cross"), ("/gravel-kola/", "gravel")]

    async def load_detail(self, item: Item) -> Item:
        html = await self.http.get(item.url)
        item = parse_jsonld_detail(html, item)
        sizes = []
        for box in BeautifulSoup(html, "lxml").select(".detail-variants .item"):
            sz = box.select_one(".size")
            av = box.select_one(".availability")
            if sz:
                avail = clean(av.get_text()) if av else ""
                sizes.append(Variant(size_raw=clean(sz.get_text()), in_stock=stock_from_text(avail),
                                     price=item.price, availability=avail))
        if sizes:
            item.variants = sizes
            item.in_stock = any(v.in_stock for v in sizes)
        return item


class Elementstore(JsonLdScraper):
    """ElementStore (Trek) – velikosti se skladem přímo na kartě výpisu."""
    name = "elementstore"
    label = "ElementStore (Trek)"
    base_url = "https://www.elementstore.cz/"
    page_url = None
    cards = CardSpec(card=".item-detail", link=".product-name a[href]", price="[itemprop=lowPrice], .cost",
                     orig=".old-cost", sizes=".size-list .size", size_on_class="in-stock")
    categories = [("/kola-trek/horska-kola/kola-trek-pevna/", "mtb"),
                  ("/kola-trek/horska-kola/celoodpruzena-horska-kola-trek/", "mtb"),
                  ("/kola-trek/trekingova-krosova-kola/", "cross"),
                  ("/kola-trek/silnicni-kola/gravel-kola/", "gravel")]

    async def load_detail(self, item: Item) -> Item:
        listing_variants = item.variants
        item = parse_jsonld_detail(await self.http.get(item.url), item)
        if listing_variants and not any(v.in_stock is not None for v in item.variants):
            item.variants = listing_variants   # karta zná sklad po velikostech, detail ne
        if item.variants:
            item.in_stock = any(v.in_stock for v in item.variants) or item.in_stock
        return item


class CykloNemcik(JsonLdScraper):
    name = "cyklonemcik"
    label = "CykloNěmčík"
    base_url = "https://www.cyklonemcik.cz/"
    page_url = None
    cards = CardSpec(card="div.p10.bb", link="h2 a[href]", price=".cena", orig=".preskrtnute")
    categories = [("/kola-mtb-29", "mtb"), ("/kola-mtb-27-5", "mtb"), ("/kola-mtb-26", "mtb"),
                  ("/kola-crossova-28", "cross"), ("/kola-silnicni-gravel", "gravel")]


class CykloPoint(JsonLdScraper):
    """Cyklo Point (Merida) – výpis z karet, stránkování rel=next."""
    name = "cyklopoint"
    label = "Cyklo Point (Merida)"
    base_url = "https://www.cyklopoint.cz/"
    page_url = None
    cards = CardSpec(card=".prodbox .box", link="h2 a.stiplname[href]", price=".wvat span",
                     stock=".availability .text_stock")
    categories = [("/kola-horska_c2.html", "mtb"), ("/kola-trekova-a-mestska_c83.html", "trek"),
                  ("/kola-gravel_c1992.html", "gravel")]


class Harfasport(JsonLdScraper):
    """Harfasport – cena z karty (detail ji v JSON-LD nemá), velikosti z tlačítek variant."""
    name = "harfasport"
    label = "Harfasport"
    base_url = "https://www.harfasport.cz/"
    page_url = None
    cards = CardSpec(card=".ProductCard-layout", link="a.ProductCard-nameLink[href]", price=".Price-price",
                     price_last=True, orig=".PriceCard-discount .Price-price", sizes=".ProductCardVariants-button")
    categories = [("/c/horska-kola", "mtb"), ("/c/trekova-a-krosova-kola", "cross"), ("/c/gravel-kola", "gravel")]
