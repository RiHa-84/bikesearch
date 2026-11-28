"""Společné datové struktury, které vracejí všechny adaptéry."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Variant:
    size_raw: str                 # jak to uvádí obchod: "XS", '17"', "16,5 - (42 cm)"
    in_stock: bool | None = None  # None = neznámo
    price: float | None = None
    availability: str = ""        # původní text dostupnosti ("Skladem 1 ks", "Na dotaz")
    rider_min: int | None = None  # výška jezdce dle výrobce/obchodu (cm), pokud ji uvádí
    rider_max: int | None = None


@dataclass
class Item:
    source: str
    url: str
    name: str
    price: float | None = None
    price_orig: float | None = None      # původní cena před slevou
    in_stock: bool | None = None
    availability: str = ""
    brand: str = ""
    image: str = ""
    category: str = ""
    ean: str = ""
    is_bazar: bool = False
    location: str = ""                   # jen bazar
    description: str = ""
    posted: str = ""                     # jen bazar – datum inzerátu
    params: dict[str, str] = field(default_factory=dict)   # surové parametry obchodu
    variants: list[Variant] = field(default_factory=list)
    detail_loaded: bool = False
