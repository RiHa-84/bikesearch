"""Platforma wpj.cz – Kupkolo, Bikero, Kolokram, Cyklobest.

Výpis: JSON-LD ItemList, stránkování ?page=N.
Detail: novější verze publikuje JSON-LD ProductGroup.hasVariant (velikost z názvu varianty nebo
z HTML bloků `.variant`), starší (Kupkolo) má velikosti v dataLayer – viz kupkolo.parse_detail.
"""
from __future__ import annotations

from ..models import Item
from . import kupkolo as _legacy
from .jsonld import JsonLdScraper, parse_jsonld_detail


class WpjScraper(JsonLdScraper):
    page_url = "{url}{sep}page={page}"

    async def load_detail(self, item: Item) -> Item:
        html = await self.http.get(item.url)
        if _legacy._datalayer_variants(html):
            return _legacy.parse_detail(html, item)
        return parse_jsonld_detail(html, item)


class Kupkolo(WpjScraper):
    name = "kupkolo"
    label = "Kupkolo.cz"
    base_url = "https://www.kupkolo.cz/"
    categories = [("/horska-kola/", "mtb"), ("/jizdni-kola_k21/crossova-kola_k27/", "cross"),
                  ("/jizdni-kola_k21/gravel-bike_k882/", "gravel")]


class Bikero(WpjScraper):
    name = "bikero"
    label = "Bikero"
    base_url = "https://www.bikero.cz/"
    categories = [("/horska-kola-c17/", "mtb"), ("/krosova-a-trekingova-kola-c19/", "cross"),
                  ("/gravel-a-cyklokrosova-kola-c31/", "gravel")]


class Kolokram(WpjScraper):
    name = "kolokram"
    label = "Kolokrám"
    base_url = "https://www.kolokram.cz/"
    categories = [("/horska-kola/", "mtb"), ("/trekingova-a-krosova-kola/", "cross"),
                  ("/cyklokrosova-a-gravel-kola/", "gravel")]


class Cyklobest(WpjScraper):
    name = "cyklobest"
    label = "Cyklobest"
    base_url = "https://www.cyklobest.cz/"
    categories = [("/cz/horska-kola-c385/", "mtb"), ("/cz/trekingova-a-mestska-kola-c401/", "trek"),
                  ("/cz/gravel-c390/", "gravel")]
