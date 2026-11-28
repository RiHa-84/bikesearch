"""Spuštění:
    python -m app                 # webová aplikace na http://localhost:8000
    python -m app refresh         # stažení nabídky z příkazové řádky (bez webu)
    python -m app refresh --full  # stáhnout znovu i všechny detaily
    python -m app refresh bazos kupkolo   # jen vybrané zdroje
"""
import asyncio
import os
import sys


def main() -> None:
    args = sys.argv[1:]
    if args and args[0] == "refresh":
        from . import refresh
        full = "--full" in args
        sources = [a for a in args[1:] if not a.startswith("-")] or None
        import logging
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
        state = asyncio.run(refresh.run_all(sources, full))
        for name, st in state["sources"].items():
            print(f"{st['label']:22} {st['status']:8} položek {st['listed']:4}  detailů {st['details_done']:4}"
                  f"  nových {st['new']:4}  zlevněno {st['price_drops']:3}  {st['error'] or ''}")
        return
    import uvicorn
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    print(f"Agregátor kol běží na http://localhost:{port}")
    uvicorn.run("app.main:app", host=host, port=port, log_level="warning")


main()
