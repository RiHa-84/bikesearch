"""Testy adaptérů nad uloženými stránkami obchodů (bez sítě)."""
from pathlib import Path

from app.models import Item
from app.scrapers import bazos, kolasport, kupkolo, shoptet

FX = Path(__file__).parent / "fixtures"


def read(name: str) -> str:
    return (FX / name).read_text(encoding="utf-8")


def test_shoptet_listing():
    items, last = shoptet.parse_listing(read("shoptet_velosport_list.html"), "https://www.velosport.cz/", "velosport")
    assert len(items) >= 20
    assert last >= 2
    scott = next(i for i in items if "contrail-30" in i.url)
    assert scott.price == 14552
    assert scott.price_orig == 18190
    assert scott.in_stock is True
    assert scott.url.startswith("https://www.velosport.cz/")


def test_shoptet_detail_variants_and_params():
    item = Item(source="velosport", url="https://www.velosport.cz/scott-contrail-30-violet-pink/", name="Scott Contrail 30")
    item = shoptet.parse_detail(read("shoptet_velosport_detail.html"), item)
    sizes = {v.size_raw: v for v in item.variants}
    assert list(sizes) == ["XS", "S", "M", "L", "XL", "XXL"]
    assert sizes["M"].in_stock is True and sizes["XS"].in_stock is False
    assert sizes["S"].price == 14552
    assert item.brand == "Scott"
    assert item.params["Průměr kol"] == '29"'
    assert "Tektro" in item.params["Model brzdy"]


def test_shoptet_variant_with_rider_height():
    v = shoptet._variant_from_text(
        'Velikost rámu: XL, Výška jezdce: 185 - 200 cm, Průměr kol: 29" - Skladem >5 ks (15 290 Kč)', None)
    assert (v.size_raw, v.rider_min, v.rider_max, v.in_stock, v.price) == ("XL", 185, 200, True, 15290)


def test_shoptet_size_from_name_when_no_select():
    item = Item(source="mtbshop", url="x", name="Kona Kahuna 2022 vel. S", in_stock=True, price=30000)
    item = shoptet.parse_detail(read("shoptet_mtbshop_detail.html"), item)
    assert [v.size_raw for v in item.variants] == ["S"]
    assert "RockShox" in item.params["Vidlice"]


def test_kupkolo():
    items = kupkolo.parse_listing(read("kupkolo_list.html"))
    assert len(items) >= 40
    item = kupkolo.parse_detail(read("kupkolo_detail.html"), items[0])
    assert item.brand == "Ghost"
    assert item.price_orig and item.price_orig > item.price
    assert len(item.variants) == 4
    assert item.variants[0].size_raw.startswith("16,5")
    assert {v.in_stock for v in item.variants} == {True, False}


def test_kolasport():
    items, has_next = kolasport.parse_listing(read("kolasport_list.html"))
    assert len(items) == 24 and has_next
    first = items[0]
    assert first.url == "https://kolasport.cz/406-author-outset-26-2023-24.html"
    assert first.price == 7990 and first.price_orig == 12990
    item = kolasport.parse_detail(read("kolasport_detail.html"), first)
    assert [(v.size_raw, v.rider_min, v.rider_max) for v in item.variants] == [('17"', 155, 172), ('19"', 170, 185)]
    assert item.params["Velikost kol"] == '26"'


def test_bazos():
    items, step = bazos.parse_listing(read("bazos_list.html"), "https://sport.bazos.cz/")
    assert len(items) == 5 and step in (20, 40)
    ad = items[0]
    assert ad.is_bazar and ad.price and ad.location and ad.posted
    assert ad.url.startswith("https://sport.bazos.cz/inzerat/")
