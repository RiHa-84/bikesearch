"""Základ všech adaptérů: HTTP klient s limitem rychlosti, robots.txt a retry."""
from __future__ import annotations

import asyncio
import logging
import re
import time
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx

from ..models import Item

log = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0 Safari/537.36 kola-agregator/1.0 (osobni srovnani cen)"
)


class BlockedError(Exception):
    """Obchod nás odmítl (Cloudflare, 403…) – adaptér skončí s chybou, ostatní pokračují."""


class Http:
    """Asynchronní klient pro jeden web: max. 1 požadavek za `delay` sekund, respektuje robots.txt."""

    def __init__(self, base_url: str, delay: float = 0.7, timeout: float = 25.0):
        self.base_url = base_url
        self.delay = delay
        self._last = 0.0
        self._lock = asyncio.Lock()
        self._robots: RobotFileParser | None = None
        self.client = httpx.AsyncClient(
            headers={"User-Agent": USER_AGENT, "Accept-Language": "cs-CZ,cs;q=0.9",
                     "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"},
            timeout=timeout,
            follow_redirects=True,
            http2=False,
        )
        self.requests = 0

    async def close(self) -> None:
        await self.client.aclose()

    async def _load_robots(self) -> None:
        rp = RobotFileParser()
        parsed = urlparse(self.base_url)
        robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
        try:
            r = await self.client.get(robots_url)
            rp.parse(r.text.splitlines() if r.status_code == 200 else [])
        except httpx.HTTPError:
            rp.parse([])
        self._robots = rp

    async def allowed(self, url: str) -> bool:
        if self._robots is None:
            await self._load_robots()
        assert self._robots is not None
        return self._robots.can_fetch("*", url) and _wildcard_allowed(self._robots, url)

    async def get(self, url: str, retries: int = 2) -> str:
        url = urljoin(self.base_url, url)
        if not await self.allowed(url):
            raise PermissionError(f"robots.txt nepovoluje {url}")
        for attempt in range(retries + 1):
            async with self._lock:
                wait = self._last + self.delay - time.monotonic()
                if wait > 0:
                    await asyncio.sleep(wait)
                self._last = time.monotonic()
            try:
                self.requests += 1
                r = await self.client.get(url)
            except httpx.HTTPError as e:
                if attempt == retries:
                    raise
                log.info("retry %s (%s)", url, e)
                await asyncio.sleep(2 * (attempt + 1))
                continue
            if r.status_code in (403, 429, 503) and "Just a moment" in r.text[:2000]:
                raise BlockedError(f"{urlparse(url).netloc} blokuje automatický přístup (Cloudflare)")
            if r.status_code == 429 or r.status_code >= 500:
                if attempt == retries:
                    r.raise_for_status()
                await asyncio.sleep(3 * (attempt + 1))
                continue
            if r.status_code == 403:
                if attempt == retries:
                    raise BlockedError(f"{urlparse(url).netloc} vrací 403 (dočasně blokuje – zkuste později)")
                await asyncio.sleep(8 * (attempt + 1))
                continue
            r.raise_for_status()
            return r.text
        raise RuntimeError("unreachable")


def _wildcard_allowed(rp: RobotFileParser, url: str) -> bool:
    """urllib.robotparser neumí wildcardy (`Disallow: /*?order=`) – doplníme je sami pro '*'."""
    parsed = urlparse(url)
    path = parsed.path + (("?" + parsed.query) if parsed.query else "")
    entry = rp.default_entry
    if entry is None:
        return True
    for line in entry.rulelines:
        pattern = line.path
        if "*" not in pattern and "$" not in pattern:
            continue
        rx = "^" + re.escape(pattern).replace(r"\*", ".*").replace(r"\$", "$")
        # robotparser path je URL-encodovaná; porovnáme obě podoby
        if re.match(rx, path) or re.match(rx, httpx.URL(url).raw_path.decode()):
            if not line.allowance:
                return False
    return True


class Scraper:
    """Rozhraní adaptéru. Potomek implementuje list_items() a případně load_detail()."""

    name: str = ""          # interní id (velosport)
    label: str = ""         # zobrazované jméno (Velosport Valenta)
    base_url: str = ""
    is_bazar: bool = False
    has_detail: bool = True  # zda má smysl stahovat detail produktu (velikosti, parametry)
    delay: float = 0.7

    def __init__(self) -> None:
        self.http = Http(self.base_url, delay=self.delay)

    async def list_items(self) -> list[Item]:
        raise NotImplementedError

    async def load_detail(self, item: Item) -> Item:
        return item

    async def close(self) -> None:
        await self.http.close()


# ---------- pomocné funkce pro parsování ----------

_price_rx = re.compile(r"(\d[\d\s  .]*)(?:,(\d{1,2}))?")


def parse_price(text: str | None) -> float | None:
    """'16 990 Kč' -> 16990.0, '14552.00' -> 14552.0, 'Dohodou' -> None."""
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return float(text)
    t = str(text).strip()
    if re.fullmatch(r"\d+(\.\d+)?", t):
        return float(t)
    m = _price_rx.search(t)
    if not m:
        return None
    whole = re.sub(r"[\s  .]", "", m.group(1))
    if not whole:
        return None
    val = float(whole)
    if m.group(2):
        val += float("0." + m.group(2))
    return val


def clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def stock_from_text(text: str) -> bool | None:
    t = text.lower()
    if not t:
        return None
    if any(k in t for k in ("vyprodáno", "nedostupn", "na dotaz", "na objednávku", "momentálně nemáme",
                             "není skladem", "do týdne", "dní", "týdn", "u dodavatele", "očekáváme")):
        return False
    if any(k in t for k in ("skladem", "dostupné", "na prodejně", "ihned", "in stock")):
        return True
    if re.search(r"(?:^|[\s>])(?:[1-9]\d*)\s*ks\b", t):   # "Prodejna 4 ks", "> 5 ks"
        return True
    return None
