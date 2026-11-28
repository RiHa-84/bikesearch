"""Testy adaptérů přidaných ve druhé verzi (JSON-LD, wpj.cz, karty výpisů) nad ořezanými vzorky."""
from pathlib import Path

import pytest

from app.models import Item
from app.normalize import detect_bike_type, extract_specs, norm_size
from app.scrapers import jsonld, shops_html
from app.scrapers.shoptet import parse_detail as shoptet_detail

FX = Path(__file__).parent / "fixtures"


def read(name: str) -> str:
    return (FX / name).read_text(encoding="utf-8")


def listing(cls, fixture, kind="mtb"):
    return cls.parse_listing(cls.__new__(cls), read(fixture), kind)


def test_jsonld_productgroup_bikelife():
    it = jsonld.parse_jsonld_detail(read("bikelife_detail.html"), Item(source="bikelife", url="x", name="x"))
    assert it.brand == "4EVER" and it.price == 19990 and it.in_stock is True
    assert [(v.size_raw, v.in_stock) for v in it.variants] == [('17"', True), ('19"', True), ('21"', False)]
    assert len(it.params) > 10


def test_wpj_itemlist_and_rel_next():
    items = jsonld.parse_itemlist(read("wpj_kolokram_list.html"), "kolokram", "mtb", "https://www.kolokram.cz/")
    assert len(items) == 24 and items[0].category == "mtb"
    assert jsonld.rel_next(read("wpj_kolokram_list.html")) == "/horska-kola/?f=24"


def test_wpj_variant_size_from_name_and_rider_height_table():
    it = jsonld.parse_jsonld_detail(read("wpj_kolokram_detail.html"), Item(source="k", url="x", name="x"))
    sizes = {v.size_raw: (v.in_stock, v.rider_min, v.rider_max) for v in it.variants}
    assert sizes["M"] == (True, 165, 175) and sizes["XL"] == (True, 182, 193)
    assert it.price == 31490 and it.price_orig == 53990


def test_wpj_variant_size_from_html_blocks():
    it = jsonld.parse_jsonld_detail(read("wpj_cyklobest_detail.html"), Item(source="c", url="x", name="x"))
    assert {v.size_raw: v.in_stock for v in it.variants} == {"XS": False, "S": False, "M": True, "L": False, "XL": False}


def test_productgroup_with_single_variant_object():
    html = ('<script type="application/ld+json">{"@type":"ProductGroup","name":"KTM Scarp",'
            '"hasVariant":{"@type":"Product","name":"KTM Scarp XL/53","size":"XL",'
            '"offers":{"@type":"Offer","price":129999,"availability":"https://schema.org/InStock"}}}</script>')
    it = jsonld.parse_jsonld_detail(html, Item(source="c", url="x", name="x"))
    assert [(v.size_raw, v.in_stock) for v in it.variants] == [("XL", True)] and it.price == 129999


@pytest.mark.parametrize("variant,group,expected", [
    ("KTM Ultra 1964 Pro 29 Black L", "KTM Ultra 1964 Pro 29 Black", "L"),
    ('AMULET 29" Shift 7.1 2026 19/L - kosmetická vada', 'AMULET 29" Shift 7.1 2026 - kosmetická vada', "L"),
    ('Cube Reaction S - 16"', "Cube Reaction", "S"),
    ("Bianchi Impulso Verde", "Bianchi Impulso Verde", None),
])
def test_size_from_variant_name(variant, group, expected):
    assert jsonld.size_from_variant_name(variant, group) == expected


def test_kursport_cards():
    items = listing(shops_html.KurSport, "kursport_list.html")
    it = items[0]
    assert it.name == "TREK Procaliber 9.7 AXS Gen 3"
    # stabilní adresa = první z odkazů na velikosti (odkaz karty míří na náhodnou velikost)
    assert it.url == "https://www.kursport.cz/trek-procaliber-9-7-axs-gen-3-2025-carbon-red-smoke-m"
    assert (it.price, it.price_orig, it.in_stock) == (85990, 103990, True)
    assert [v.size_raw for v in it.variants] == ["M", "ML", "XL"]


def test_elementstore_cards_size_stock():
    it = listing(shops_html.Elementstore, "elementstore_list.html")[0]
    assert it.price == 31990 and it.price_orig == 52490
    assert [(v.size_raw, v.in_stock) for v in it.variants] == [("M/L (29“ kolo)", True)]
    assert norm_size(it.variants[0].size_raw) == "M/L"


def test_sterbabike_cards_and_detail_sizes():
    it = listing(shops_html.SterbaBike, "sterba_list.html")[0]
    assert it.name == "AUTHOR Spirit 2026" and it.price == 17990 and it.price_orig == 27990 and it.in_stock
    sizes = {v.size_raw: v.in_stock for v in shops_html.sterba_sizes(read("sterba_detail.html"))}
    assert sizes == {"XS": True, "S": True, "M": True, "L": False, "XL": True}


def test_axit_cards():
    it = listing(shops_html.Axit, "axit_list.html")[0]
    assert it.url == "https://www.axit.cz/k205032_superior_xc_819/"
    assert it.price == 12239 and it.price_orig == 13990


def test_harfasport_cards_price_is_last():
    it = listing(shops_html.Harfasport, "harfasport_list.html")[0]
    assert it.price == 84990 and [v.size_raw for v in it.variants] == ["XS", "S", "M", "L"]


def test_prestashop_sizes_katmar():
    it = jsonld.parse_jsonld_detail(read("katmar_detail.html"), Item(source="k", url="x", name="x"))
    assert it.price == 34999 and [v.size_raw for v in it.variants] == ["M", "L"]


def test_div_parameter_rows_onemove():
    it = jsonld.parse_jsonld_detail(read("onemove_detail.html"), Item(source="o", url="x", name="PELLS Razzer Evo 2"))
    assert it.params["Vidlice"] == "Rockshox Judy Silver 100 mm" and it.price_orig == 39990
    s = extract_specs(it)
    assert s.fork_travel == 100 and s.material == "alu"


def test_shoptet_sizes_from_parameter_with_heights():
    it = shoptet_detail(read("shoptet_bikeway_detail.html"),
                        Item(source="bikeway", url="x", name="Rockhopper", price=17490, in_stock=True))
    assert [(v.size_raw, v.rider_min, v.rider_max) for v in it.variants] == [
        ("S", 153, 165), ("M", 163, 178), ("L", 175, 185), ("XL", 183, 195)]


@pytest.mark.parametrize("name,category,expected", [
    ("Scott Speedster Gravel 30", "", "gravel"),
    ("Kellys Phanatic 10", "cross", "cross"),
    ("Kellys Carson 50 treková", "cross", "trek"),
    ("Superior XC 819", "mtb", "mtb"),
    ("Trek Marlin 7", "/horska-kola/", "mtb"),      # značka Trek není trekové kolo
    ("Author Kinetic", "/krosova-kola/", "cross"),
])
def test_bike_type(name, category, expected):
    assert detect_bike_type(Item(source="x", url="", name=name, category=category)) == expected


@pytest.mark.parametrize("raw,kind,expected", [
    ("52", "gravel", "M"), ("49 cm", "gravel", "S"), ("56", "gravel", "L"),
    ('19"', "mtb", "L"), ('19"', "trek", "M"), ('17"', "cross", "S"),
])
def test_norm_size_by_type(raw, kind, expected):
    assert norm_size(raw, kind) == expected


def test_gravel_is_rigid_and_700c():
    s = extract_specs(Item(source="x", url="", name="Superior X-Road 9.0 700c", category="gravel",
                           params={"Vidlice": "Carbon, thru axle"}))
    assert s.bike_type == "gravel" and s.suspension == "rigid" and s.wheel == "28"
