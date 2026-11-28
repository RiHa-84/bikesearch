import pytest

from app.models import Item
from app.normalize import extract_specs, group_key, norm_size, sizes_from_text
from app.scoring import equipment_score, value_index


@pytest.mark.parametrize("raw,expected", [
    ("XS", "XS"), ("s", "S"), ("M/L", "M/L"), ("S, Výška jezdce: 160", "S"), ('17"', "M"),
    ('15"', "S"), ('13,5"', "XS"), ("16,5 - (42 cm)", "S"), ("44 cm", "M"), ("19,5 - (49 cm)", "L"),
    ('20,5"', "XL"), ("LG", "L"), ("one size", None), ("", None),
])
def test_norm_size(raw, expected):
    assert norm_size(raw) == expected


@pytest.mark.parametrize("text,expected", [
    ('Superior sport XC, 29" velikost rámu S', ["S"]),
    ('YT Jeffsy 29 CF Pro, rok 2018, velikost L', ["L"]),
    ('Prodám kolo, rám 15", kola 27,5"', ["S"]),
    ('Woom 4 OFF – dětské kolo, velikost 20"', []),
    ('Kellys Spider 29, vel. M/L', ["M/L"]),
    ('hliníkový rám s nízkým nástupem', []),
    ('Specialized Rockhopper, vel. m, top stav', ["M"]),
    ('Kona Lana\'i, Rám: S', ["S"]),
])
def test_sizes_from_bazar_text(text, expected):
    assert sizes_from_text(text) == expected


def test_specs_from_shoptet_params():
    item = Item(source="x", url="", name="Scott Contrail 30 violet pink", params={
        "Materiál rámu": "Dural", "Typ přední vidlice": "Odpružená pružinová", "Průměr kol": '29"',
        "Počet rychlostí": "1x9", "Typ Brzdy": "Kotoučová", "Model brzdy": "Tektro HDM275 Hydr. Disc Brakes",
        "Model přední vidlice": "Suntour XCE28, 100mm travel", "Přehazovačka": "Shimano CUES RD-U4000",
        "Hmotnost": "14.33", "Modelový rok": "2026"})
    s = extract_specs(item)
    assert (s.wheel, s.suspension, s.brakes, s.fork_type, s.fork_travel) == ("29", "hardtail", "hydraulic", "coil", 100)
    assert (s.chainrings, s.cogs, s.material, s.weight, s.year) == (1, 9, "alu", 14.33, 2026)
    assert s.groupset == "Shimano CUES"
    assert not s.ebike and not s.women


def test_specs_full_suspension_and_shock_na():
    hard = extract_specs(Item(source="x", url="", name="Kona Kahuna", params={"Tlumič": "n/a"}))
    full = extract_specs(Item(source="x", url="", name="Kona Hei Hei", params={"Tlumič": "Fox Float"}))
    assert hard.suspension != "full" and full.suspension == "full"


def test_specs_rim_brakes_and_women_and_ebike():
    s = extract_specs(Item(source="x", url="", name="Author Outset 26 dámské",
                           params={"Brzdy – model": "TEKTRO V", "Počet převodů": "21"}))
    assert s.brakes == "rim" and s.women and s.speeds == 21 and s.chainrings == 3
    assert extract_specs(Item(source="x", url="", name="Elektrokolo Kellys Tygon R10")).ebike


def test_weight_ignores_shipping_weight():
    assert extract_specs(Item(source="x", url="", name="Kolo", params={"Hmotnost": "0.5"})).weight is None


def test_group_key_merges_colors_and_years():
    a = Item(source="a", url="", name="Rock Machine Torrent 30-29 Matte Grey/Black 2023", brand="Rock Machine")
    b = Item(source="b", url="", name="Rock Machine Torrent 30-29 gloss black 2024", brand="Rock Machine")
    ka, kb = group_key(a, extract_specs(a)), group_key(b, extract_specs(b))
    assert ka == kb


def test_score():
    s = extract_specs(Item(source="x", url="", name="Kolo 29", params={
        "Brzdy": "hydraulické", "Vidlice": "RockShox Recon Air 100 mm", "Řazení": "1x12 Shimano Deore",
        "Hmotnost": "12,8 kg"}))
    score, why = equipment_score(s)
    assert score >= 9 and len(why) >= 5
    assert value_index(score, 20000) == round(score / 2, 2)


def test_material_from_frame_param_not_other_parts():
    s = extract_specs(Item(source="x", url="", name="Apache Tanka Tate A1",
                           params={"Rám": "Apache Tanka Tate A Al", "Výplet": "ocel", "Sedlovka": "ocel"}))
    assert s.material == "alu"


def test_explicit_hardtail_beats_fork_listed_as_shock():
    s = extract_specs(Item(source="x", url="", name="Scott Contrail 10", params={
        "Typ odpružení": "Přední vidlice (Hardtail)", "Tlumič": "RockShox Judy Silver TK Coil, 100mm zdvih"}))
    assert s.suspension == "hardtail"


def test_622_on_mtb_is_29():
    s = extract_specs(Item(source="x", url="", name="Kellys Spider 80", category="mtb",
                           params={"Pláště": "Maxxis Ikon 29x2.2 (622)"}))
    assert s.wheel == "29"
