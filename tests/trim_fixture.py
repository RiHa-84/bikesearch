"""Ořízne uloženou stránku obchodu na minimum potřebné pro test (do veřejného repozitáře
nepatří celé stránky obchodů).

    python tests/trim_fixture.py <vstup.html> <výstup.html> <css selektor> [<css selektor> ...] [--max N] [--scripts REGEX]

Zachová: JSON-LD skripty, <link rel="next">, meta og:image, prvky podle selektorů (max N od každého)
a volitelně inline skripty obsahující REGEX (např. dataLayer s variantami).
"""
from __future__ import annotations

import re
import sys

from bs4 import BeautifulSoup


def trim(html: str, selectors: list[str], max_each: int = 6, script_rx: str | None = None) -> str:
    s = BeautifulSoup(html, "lxml")
    head, body = [], []
    for sc in s.select('script[type="application/ld+json"]'):
        head.append(str(sc))
    for el in s.select('link[rel="next"], meta[property="og:image"]'):
        head.append(str(el))
    if script_rx:
        for sc in s.find_all("script"):
            if sc.string and re.search(script_rx, sc.string):
                body.append(str(sc))
    seen = set()
    for sel in selectors:
        for el in s.select(sel)[:max_each]:
            if id(el) in seen or any(id(p) in seen for p in el.parents):
                continue
            seen.add(id(el))
            for junk in el.find_all(["svg", "style", "noscript"]):
                junk.decompose()
            body.append(str(el))
    return ("<!doctype html><html><head><meta charset=\"utf-8\">" + "\n".join(head) + "</head><body>\n"
            + "\n".join(body) + "\n</body></html>\n")


if __name__ == "__main__":
    args = sys.argv[1:]
    max_each, script_rx = 6, None
    if "--max" in args:
        i = args.index("--max")
        max_each = int(args[i + 1])
        del args[i:i + 2]
    if "--scripts" in args:
        i = args.index("--scripts")
        script_rx = args[i + 1]
        del args[i:i + 2]
    src, dst, *sels = args
    out = trim(open(src, encoding="utf-8", errors="ignore").read(), sels, max_each, script_rx)
    open(dst, "w", encoding="utf-8").write(out)
    print(dst, len(out))
