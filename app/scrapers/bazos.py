"""Bazoš.cz – rubriky Horská kola, Silniční kola (jen gravel) a Ostatní cyklistika (jen krosová/treková). Procházíme nejnovější inzeráty (vyhledávání je
v robots.txt zakázané, kategorie ne). Parametry se čtou z titulku a popisu inzerátu."""
from __future__ import annotations

import os
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from ..models import Item
from .base import Scraper, clean, parse_price

PER_PAGE = 20


class Bazos(Scraper):
    name = "bazos"
    label = "Bazoš (bazar)"
    base_url = "https://sport.bazos.cz/"
    is_bazar = True
    has_detail = False
    delay = 1.0
    # (rubrika, typ kola, filtr textu inzerátu, podíl stránek z BAZOS_PAGES)
    rubrics = [
        ("/horska/", "mtb", None, 1.0),
        ("/silnicni/", "gravel", r"gravel|cyklokros|\bcx\b|sterkol|štěrkol", 0.4),
        ("/cyklistika/", "cross", r"krosov|crossov|\bcross\b|treking|trekking|trekov", 0.4),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.max_pages = int(os.environ.get("BAZOS_PAGES", "25"))

    async def list_items(self) -> list[Item]:
        items: dict[str, Item] = {}
        for rubric, kind, text_rx, share in self.rubrics:
            offset, step = 0, None
            for _ in range(max(1, int(self.max_pages * share))):
                url = rubric if offset == 0 else f"{rubric}{offset}/"
                html = await self.http.get(url)
                found, page_step = parse_listing(html, self.base_url, self.name)
                if not found:
                    break
                for it in found:
                    if text_rx and not re.search(text_rx, (it.name + " " + it.description).lower()):
                        continue
                    it.category = kind
                    items.setdefault(it.url, it)
                step = step or page_step or len(found)  # krok určí první stránka (Bazoš: 20/40 na stránku)
                offset += step
        return list(items.values())


def parse_listing(html: str, base_url: str, source: str = "bazos") -> tuple[list[Item], int]:
    s = BeautifulSoup(html, "lxml")
    out = []
    for ad in s.select(".inzeraty"):
        a = ad.select_one("h2.nadpis a")
        if not a:
            continue
        date = ""
        dspan = ad.select_one(".velikost10")
        if dspan:
            m = re.search(r"\[(\d{1,2}\.\d{1,2}\.\s*\d{4})\]", dspan.get_text())
            date = m.group(1).replace(" ", "") if m else ""
        price_txt = clean(ad.select_one(".inzeratycena").get_text()) if ad.select_one(".inzeratycena") else ""
        lok = ad.select_one(".inzeratylok")
        img = ad.select_one("img.obrazek")
        popis = ad.select_one(".popis")
        out.append(Item(
            source=source, url=urljoin(base_url, a["href"]), name=clean(a.get_text()),
            price=parse_price(price_txt), availability=price_txt if parse_price(price_txt) is None else "",
            in_stock=True, is_bazar=True,
            location=clean(lok.get_text(" ")) if lok else "",
            image=img.get("src", "") if img else "",
            description=clean(popis.get_text(" ")) if popis else "",
            posted=date,
        ))
    step = PER_PAGE
    offsets = sorted({int(m) for m in re.findall(r'href="/[a-z]+/(\d+)/"', html)})
    if offsets:
        step = offsets[0]
    return out, step
