"""Jednoduché, vysvětlitelné skóre výbavy a poměru cena/výbava."""
from __future__ import annotations

from .normalize import Specs

# Body za výbavu – zobrazují se i v UI, aby bylo jasné, z čeho skóre vzniklo.
RULES = [
    ("Hydraulické kotoučové brzdy", 3.0),
    ("Mechanické kotoučové brzdy", 1.0),
    ("Vzduchová vidlice", 2.0),
    ("Zdvih vidlice ≥ 100 mm", 0.5),
    ("Převodník 1× (jednodušší řazení)", 1.0),
    ("10 a více pastorků vzadu", 1.0),
    ("Skupina Deore/SLX/XT nebo SRAM NX/GX a výš", 1.0),
    ("Hmotnost pod 13 kg", 1.5),
    ("Hmotnost 13–14,5 kg", 0.5),
    ("Celoodpružené", 1.0),
]

_GOOD_GROUPS = {"Shimano Deore", "Shimano SLX", "Shimano XT", "Shimano XTR", "SRAM NX", "SRAM GX", "SRAM X0", "SRAM XX"}


def equipment_score(s: Specs) -> tuple[float, list[str]]:
    pts, why = 0.0, []

    def add(label: str, val: float) -> None:
        nonlocal pts
        pts += val
        why.append(f"+{val:g} {label}")

    if s.brakes == "hydraulic":
        add(RULES[0][0], RULES[0][1])
    elif s.brakes == "mechanical":
        add(RULES[1][0], RULES[1][1])
    if s.fork_type == "air":
        add(RULES[2][0], RULES[2][1])
    if s.fork_travel and s.fork_travel >= 100:
        add(RULES[3][0], RULES[3][1])
    if s.chainrings == 1:
        add(RULES[4][0], RULES[4][1])
    if s.cogs and s.cogs >= 10:
        add(RULES[5][0], RULES[5][1])
    if s.groupset in _GOOD_GROUPS:
        add(RULES[6][0], RULES[6][1])
    if s.weight:
        if s.weight < 13:
            add(RULES[7][0], RULES[7][1])
        elif s.weight <= 14.5:
            add(RULES[8][0], RULES[8][1])
    if s.suspension == "full":
        add(RULES[9][0], RULES[9][1])
    return round(pts, 1), why


def value_index(score: float, price: float | None) -> float | None:
    """Body výbavy na každých 10 000 Kč ceny (vyšší = lepší poměr)."""
    if not price or price <= 0:
        return None
    return round(score / (price / 10000), 2)
