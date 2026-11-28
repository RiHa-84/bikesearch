"""API nad dočasnou databází naplněnou ze vzorků (bez sítě)."""
import os
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import db
from app.models import Item
from app.refresh import is_irrelevant, to_record
from app.scrapers import bazos, shoptet

FX = Path(__file__).parent / "fixtures"


@pytest.fixture()
def client():
    with tempfile.TemporaryDirectory() as d:
        db.reset_for_tests(os.path.join(d, "t.sqlite"))
        items, _ = shoptet.parse_listing((FX / "shoptet_velosport_list.html").read_text(), "https://www.velosport.cz/", "velosport")
        for it in items:
            if "contrail-30" in it.url:
                it = shoptet.parse_detail((FX / "shoptet_velosport_detail.html").read_text(), it)
            rec, variants = to_record(it)
            db.upsert_product(rec, variants, keep_detail=not it.detail_loaded)
        ads, _ = bazos.parse_listing((FX / "bazos_list.html").read_text(), "https://sport.bazos.cz/")
        for it in ads:
            rec, variants = to_record(it)
            db.upsert_product(rec, variants, keep_detail=False)
        from app.main import app
        yield TestClient(app)
        db.reset_for_tests(os.path.join(d, "unused.sqlite"))


def test_products_endpoint(client):
    d = client.get("/api/products").json()
    assert len(d["items"]) >= 25
    scott = next(p for p in d["items"] if "contrail-30" in p["url"])
    assert scott["specs"]["wheel"] == "29"
    assert scott["discount_pct"] == 20
    assert scott["score"] > 0 and scott["score_why"]
    m = next(v for v in scott["variants"] if v["size"] == "M")
    assert m["in_stock"] is True and m["rider_min"] and m["height_src"] == "orientačně"
    assert any(p["is_bazar"] for p in d["items"])
    assert "bazos" in d["sources"]


def test_price_history_and_drop(client):
    pid = client.get("/api/products").json()["items"][0]["id"]
    row = next(p for p in db.all_products() if p["id"] == pid)
    rec = {**row, "price": row["price"] - 1000, "detail_loaded": False}
    _, change = db.upsert_product(rec, None, keep_detail=True)
    assert change == "drop"
    hist = client.get(f"/api/products/{pid}/history").json()
    assert len(hist) == 2 and hist[-1]["price"] == row["price"] - 1000


def test_favorite(client):
    url = client.get("/api/products").json()["items"][0]["url"]
    assert client.post("/api/favorite", json={"url": url, "starred": True, "note": "volat"}).status_code == 200
    p = next(p for p in client.get("/api/products").json()["items"] if p["url"] == url)
    assert p["starred"] and p["note"] == "volat"
    assert client.post("/api/favorite", json={"url": "https://nic", "starred": True}).status_code == 404


def test_irrelevant_filter():
    assert is_irrelevant(Item(source="x", url="https://x/elektrokolo-abc/", name="Kellys Tygon"))
    assert is_irrelevant(Item(source="x", url="https://x/a/", name='Woom OFF 4 20"'))
    assert not is_irrelevant(Item(source="x", url="https://x/a/", name='Kellys Spider 70 29"'))


def test_index_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "Bikesearch" in r.text


def test_horske_kolo_url_is_not_ebike():
    it = Item(source="kupkolo", url="https://www.kupkolo.cz/29-horske-kolo-ghost-lector_z1/", name='29" Horské kolo GHOST Lector')
    assert not is_irrelevant(it)
    from app.normalize import extract_specs
    assert not extract_specs(it).ebike


def test_missing_product_hidden_only_after_grace_period(client):
    p = client.get("/api/products").json()["items"][0]
    assert db.deactivate_missing(p["source"], set()) == 0          # právě viděné -> zůstává
    db.conn().execute("UPDATE products SET last_seen='2000-01-01T00:00:00+00:00' WHERE url=?", (p["url"],))
    assert db.deactivate_missing(p["source"], set()) >= 1          # dlouho neviděné -> skryje se
