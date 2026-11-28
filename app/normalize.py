"""Převod surových dat obchodů na jednotné parametry kola + klíč pro seskupení stejného modelu."""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from dataclasses import asdict, dataclass

from .models import Item


@dataclass
class Specs:
    wheel: str | None = None            # "26" | "27.5" | "29" | "mullet" | "24" | "20"
    suspension: str | None = None       # "hardtail" | "full" | "rigid"
    fork_travel: int | None = None      # mm
    fork_type: str | None = None        # "air" | "coil"
    brakes: str | None = None           # "hydraulic" | "mechanical" | "rim" | "disc" (nevíme jaké)
    chainrings: int | None = None       # 1 / 2 / 3
    speeds: int | None = None           # celkový počet převodů
    cogs: int | None = None             # počet pastorků vzadu
    groupset: str | None = None         # "Shimano Deore" …
    material: str | None = None         # "alu" | "carbon" | "steel"
    weight: float | None = None         # kg
    year: int | None = None
    women: bool = False
    ebike: bool = False
    kids: bool = False
    bike_type: str | None = None        # "mtb" | "cross" | "trek" | "gravel"

    def as_dict(self) -> dict:
        return asdict(self)


_ACCENTS = str.maketrans("áčďéěíňóřšťúůýžäöüÁČĎÉĚÍŇÓŘŠŤÚŮÝŽÄÖÜ“”„″",
                         "acdeeinorstuuyzaouACDEEINORSTUUYZAOU\"\"\"\"")


@lru_cache(maxsize=4096)
def _strip_char(c: str) -> str:
    return "".join(x for x in unicodedata.normalize("NFKD", c) if not unicodedata.combining(x))


def strip_accents(s: str) -> str:
    out = s.translate(_ACCENTS)
    if out.isascii():
        return out
    return "".join(c if c < "\x80" else _strip_char(c) for c in out)


@lru_cache(maxsize=20000)
def _norm_key(k: str) -> str:
    return strip_accents(k.lower())


def _p(params: dict[str, str], *keys: str) -> str:
    """Hodnota prvního parametru, jehož název obsahuje některý z klíčů (bez diakritiky, malými)."""
    norm = [(_norm_key(k), v) for k, v in params.items()]
    for want in keys:
        for nk, v in norm:
            if want in nk:
                return v
    return ""


_INCH = r"(?:\"|”|″|''|“|palc|inch|\s?in\b)"


def parse_wheel(text: str) -> str | None:
    t = text.lower().replace(",", ".")
    if "mullet" in t or "mx" in re.findall(r"\bmx\b", t):
        return "mullet"
    if re.search(r"27\.5|650\s?b|\b27[\.,]5", t):
        return "27.5"
    if re.search(r"\b700\s?c\b|\b622\b", t):
        return "28"
    for w in ("29", "26", "24", "20", "28"):
        if re.search(rf"\b{w}\s*{_INCH}", t) or re.search(rf"(?:^|[\s(-]){w}er\b", t):
            return "29" if w == "28" and "29" in t else w
    for w in ("29", "26", "24"):
        if re.search(rf"(?:^|\s|-){w}(?:\s|$|-)", t):
            return w
    return None


BIKE_TYPES = ("mtb", "cross", "trek", "gravel")


def detect_bike_type(item: Item) -> str | None:
    """Typ kola: primárně z kategorie obchodu (adaptér ji ukládá jako 'mtb'/'cross'/…), jinak z názvu."""
    cat = (item.category or "").lower()
    n = strip_accents(item.name.lower())
    from_name = None
    if re.search(r"gravel|sterkolet|cyklokros|\bcx\b|\bgrvl\b", n):
        from_name = "gravel"
    elif re.search(r"treking|trekking|trekov", n):
        from_name = "trek"
    elif re.search(r"krosov|\bcross\b|crossov", n) and not re.search(r"cross\s?country|\bxc\b", n):
        from_name = "cross"
    elif re.search(r"horsk|\bmtb\b|hardtail|enduro|\btrail\b|celoodpruz", n):
        from_name = "mtb"
    if cat in BIKE_TYPES:
        # kategorie "krosová a treková" -> upřesnit podle názvu; gravel v MTB kategorii nepřebíjí
        if cat == "cross" and from_name == "trek":
            return "trek"
        return cat
    c = strip_accents(cat)
    if re.search(r"gravel|cyklokros|silnic", c):
        return "gravel"
    if re.search(r"treking|trekking|trekov", c):
        return "trek"
    if re.search(r"krosov|cross", c):
        return "cross"
    if re.search(r"horsk|mtb|celoodpruz|hardtail", c):
        return from_name if from_name == "gravel" else "mtb"
    return from_name


def extract_specs(item: Item, category_hint: str = "") -> Specs:
    p = item.params
    name = item.name
    all_params = " | ".join(f"{k}: {v}" for k, v in p.items())
    # Popis z e-shopu často obsahuje obecný SEO text o celé značce ("…i elektrokola, karbonové rámy…"),
    # proto ho bereme jen u bazarových inzerátů, kde jiný zdroj parametrů není.
    desc = item.description[:1500] if item.is_bazar else ""
    blob = f"{name} | {all_params} | {desc}"
    low = strip_accents(blob.lower())
    nlow = strip_accents(name.lower())
    s = Specs()
    s.bike_type = detect_bike_type(item)

    # --- průměr kol
    s.wheel = parse_wheel(_p(p, "prumer kol", "velikost kol", "velikost kola", "kola ", "zapletena", "wheel size", "wheels")) \
        or parse_wheel(name) or parse_wheel(item.category) or parse_wheel(all_params)
    if s.wheel == "28" and s.bike_type == "mtb":
        s.wheel = "29"   # 700c / ETRTO 622 je u horského kola 29"

    # --- e-kolo / dětské / dámské
    s.ebike = bool(re.search(r"elektrokol|\be-kol|\bebike|\be-bike|\be-mtb|\bwh\b|\d{3}\s?wh|bosch|shimano ep|yamaha pw|bafang|\bmotor\b", low)) \
        or bool(re.search(r"\be-|hybride|\bebike", nlow))
    s.kids = bool(re.search(r"detsk|junior|\bkid|\bteen\b", nlow)) or bool(re.search(r"pro koho: (?:detsk|junior)", low))
    gender = strip_accents(_p(p, "urceno pro", "pro koho", "pohlavi").lower())
    s.women = bool(re.search(r"\bdamsk|\bwomen|\bwmn\b|\blady\b|\bliv\b|\bw\b\s*$", nlow)) \
        or (("damsk" in gender or "zen" in gender) and "unisex" not in gender and "pansk" not in gender)

    # --- odpružení
    susp = strip_accents(_p(p, "odpruzeni", "typ kola", "typ odpruzeni").lower())
    fork_param = strip_accents(_p(p, "typ predni vidlice", "typ vidlice", "vidlice", "fork").lower())
    cat = strip_accents((item.category + " " + category_hint).lower())
    shock = strip_accents(_p(p, "zadni tlumic", "tlumic", "rear shock").lower()).strip()
    has_shock = bool(shock) and not re.fullmatch(r"(n/?a|-+|ne|zadny|none|bez.*|x)", shock)
    if re.search(r"hardtail|predni vidlice|predni odpruz", susp) and not re.search(r"celoodpruz", susp + " " + nlow):
        s.suspension = "hardtail"   # výslovný údaj obchodu má přednost (některé obchody píšou vidlici jako "Tlumič")
    elif re.search(r"celoodpruz|full\s?sus|\bfs\b", susp + " " + nlow + " " + cat) or has_shock:
        s.suspension = "full"
    elif re.search(r"pevna vidlice|bez odpruzeni|rigid", susp + " " + fork_param):
        s.suspension = "rigid"
    elif s.bike_type == "gravel" or (s.bike_type in ("cross", "trek") and not re.search(r"odpruz|suntour|rockshox|\bsr\b|\bnex\b|\bnvx\b|\bnrx\b|\bmm\b|zdvih|travel", fork_param + " " + susp)):
        s.suspension = "rigid"
    elif re.search(r"hardtail|predni odpruz|odpruzena vidlice|pevne \(odpruz|odpruzen", susp + " " + fork_param + " " + cat + " " + nlow) \
            or fork_param:
        s.suspension = "hardtail"

    # --- vidlice
    fork_txt = strip_accents(" ".join([_p(p, "vidlice", "fork"), _p(p, "zdvih", "travel"), fork_param]).lower())
    m = re.search(r"zdvih[^|]{0,15}?(\d{2,3})\s*mm", low) or re.search(r"(\d{2,3})\s*mm(?:\s*travel|\s*zdvih)?", fork_txt) \
        or re.search(r"vidlice[^|]{0,60}?(\d{2,3})\s*mm", low)
    if m and 50 <= int(m.group(1)) <= 200:
        s.fork_travel = int(m.group(1))
    if re.search(r"vzduch|\bair\b|solo air|debonair|\brl\b|\brlr\b|recon|reba|judy silver|sid|fox 3[24]|pike|lyrik|zeb", fork_txt):
        s.fork_type = "air"
    elif re.search(r"pruzin|coil|spring|\bxc[mrt]|\bxct\b|\bxcm\b|rst|judy\b|suntour x", fork_txt):
        s.fork_type = "coil"

    # --- brzdy
    br = strip_accents(" ".join(v for k, v in p.items() if re.search(r"brzd|brake", strip_accents(k.lower()))).lower())
    br_all = br + " " + low
    if re.search(r"hydraul|hydr\.|\bhdm|mt\d{3}|deore|\bm\d{3}\b.*disc|level|guide|code|g2\b|db8|mt200|mt201|mt400|mt410|mt420|mt501|mt520|hd-", br) \
            or re.search(r"hydraulick[ae] kotouc", low):
        s.brakes = "hydraulic"
    elif re.search(r"mechanick|mech\.|\bmd-|md280|\bmd\b|\bbb7|cable", br):
        s.brakes = "mechanical"
    elif re.search(r"v-?brake|v-?brzd|tektro v\b|\bv\b|ráfkov|rafkov|cantilever", br) and "kotouc" not in br and "disc" not in br:
        s.brakes = "rim"
    elif re.search(r"kotouc|disc", br):
        s.brakes = "disc"
    elif re.search(r"hydraulick|hydraulic", br_all):
        s.brakes = "hydraulic"

    # --- převody
    gear_txt = strip_accents(" ".join([_p(p, "pocet rychlosti", "pocet prevodu", "rychlost", "prevod", "speeds", "drivetrain"),
                                       _p(p, "radici", "sada", "razeni", "prehazovacka", "rear derailleur", "shifter", "cassette", "groupset")]).lower())
    m = re.search(r"\b([123])\s*[x×]\s*(\d{1,2})\b", gear_txt) or re.search(r"\b([123])\s*[x×]\s*(\d{1,2})\s*(?:s\b|sp|rychl|prevod)", low)
    if m:
        s.chainrings, s.cogs = int(m.group(1)), int(m.group(2))
        s.speeds = s.chainrings * s.cogs
    else:
        m = re.search(r"\b(\d{1,2})\b", gear_txt)
        if m and 5 <= int(m.group(1)) <= 36:
            s.speeds = int(m.group(1))
        else:
            m = re.search(r"(\d{1,2})\s*(?:rychlost|prevod|-?speed)", low)
            if m and 5 <= int(m.group(1)) <= 36:
                s.speeds = int(m.group(1))
        if s.speeds:
            if s.speeds in (12, 11, 10, 9) and re.search(r"\b1x|\b1 x|nx|sx|gx|eagle|cues|linkglide", low):
                s.chainrings, s.cogs = 1, s.speeds
            elif s.speeds in (18, 20, 22, 16):
                s.chainrings, s.cogs = 2, s.speeds // 2
            elif s.speeds in (21, 24, 27, 30):
                s.chainrings, s.cogs = 3, s.speeds // 3
    s.groupset = _groupset(low)

    # --- materiál
    mat = strip_accents((_p(p, "material ramu", "material") + " " + _p(p, "ram", "frame")).lower())
    for src in (mat, nlow, strip_accents(desc.lower())):
        if re.search(r"karbon|carbon|\bcf\b", src):
            s.material = "carbon"
        elif re.search(r"hlinik|dural|\balu|\bal\b|alloy|alumin|6061|6069|7005", src):
            s.material = "alu"
        elif re.search(r"\bocel|steel|cromo|cr-?mo|hi-?ten", src):
            s.material = "steel"
        if s.material:
            break

    # --- hmotnost (Shoptet často uvádí přepravní 0.5 kg -> ignorujeme nesmysly)
    w = _p(p, "hmotnost", "vaha", "weight")
    m = re.search(r"(\d{1,2}(?:[.,]\d{1,3})?)\s*(kg)?", w.replace(" ", "")) if w else None
    if not m:
        m = re.search(r"(?:hmotnost|vaha|weight)[^|\d]{0,20}(\d{1,2}(?:[.,]\d{1,2})?)\s*kg", low)
    if m:
        val = float(m.group(1).replace(",", "."))
        if 7 <= val <= 25:
            s.weight = round(val, 2)

    # --- rok
    y = _p(p, "modelovy rok", "rok", "model year", "year")
    m = re.search(r"20(1[6-9]|2\d)", y) or re.search(r"\b20(1[6-9]|2\d)\b", name)
    if m:
        s.year = int("20" + m.group(1))
    return s


_GROUPS = [
    ("Shimano XTR", r"\bxtr\b"), ("Shimano XT", r"deore xt|\bxt\b|m8100|m8000"), ("Shimano SLX", r"\bslx\b|m7100"),
    ("Shimano Deore", r"deore|m6100|m5100|m4100"), ("Shimano CUES", r"\bcues\b|u[4-8]0\d0"),
    ("Shimano Alivio", r"alivio"), ("Shimano Acera", r"acera"), ("Shimano Altus", r"altus"),
    ("Shimano Tourney", r"tourney|\bty\d{3}"), ("SRAM XX", r"\bxx\b|xx1|xx sl"), ("SRAM X0", r"\bx0\b|x01"),
    ("SRAM GX", r"\bgx\b"), ("SRAM NX", r"\bnx\b"), ("SRAM SX", r"\bsx\b"), ("microSHIFT", r"microshift|advent"),
]


def _groupset(low: str) -> str | None:
    for name, rx in _GROUPS:
        if re.search(rx, low):
            return name
    return None


# ---------------- velikosti rámu ----------------

LETTERS = ["XXS", "XS", "S", "M", "L", "XL", "XXL"]
# Orientační výška jezdce pro MTB (cm) – použije se, když obchod/výrobce neuvádí vlastní tabulku
GENERIC_HEIGHT = {"XXS": (135, 150), "XS": (148, 162), "S": (158, 170), "M": (167, 178),
                  "L": (176, 186), "XL": (184, 195), "XXL": (192, 205)}

_LETTER_ALIASES = {"SM": "S", "MD": "M", "LG": "L", "ML": "M/L", "XSM": "XS", "XXXL": "XXL", "2XL": "XXL", "3XL": "XXL",
                   "SMALL": "S", "MEDIUM": "M", "LARGE": "L"}


def inches_to_letter(inch: float) -> str:
    if inch <= 14.5:
        return "XS"
    if inch <= 16.5:
        return "S"
    if inch <= 18.0:
        return "M"
    if inch <= 20.0:
        return "L"
    if inch <= 22.0:
        return "XL"
    return "XXL"


def road_cm_to_letter(cm: float) -> str:
    """Gravel/silniční rámy se udávají v cm (délka sedlové trubky)."""
    if cm <= 48.5:
        return "XS"
    if cm <= 51.5:
        return "S"
    if cm <= 54.5:
        return "M"
    if cm <= 56.5:
        return "L"
    if cm <= 58.5:
        return "XL"
    return "XXL"


def norm_size(raw: str, bike_type: str | None = None) -> str | None:
    """Velikost rámu -> písmeno. Číselné velikosti se převádějí podle typu kola:
    MTB '17"' -> M, krosové/trekové '17"' -> S (mají větší rámy), gravel '52' / '52 cm' -> M.
    """
    if not raw:
        return None
    t = strip_accents(raw).upper().strip()
    t = re.sub(r"^(VEL(IKOST)?\.?|RAM|FRAME)\s*:?\s*", "", t)
    m = re.match(r"^(XXS|XS|S|M|L|XL|XXL|SM|MD|LG|XSM|2XL|3XL|XXXL|SMALL|MEDIUM|LARGE)\s*[/-]\s*(XXS|XS|S|M|L|XL|XXL)\b", t)
    if m:
        a, b = _LETTER_ALIASES.get(m.group(1), m.group(1)), m.group(2)
        return f"{a}/{b}" if a != b else a
    m = re.match(r"^(XXS|XS|S|M|L|XL|XXL|SM|MD|ML|LG|XSM|2XL|3XL|XXXL|SMALL|MEDIUM|LARGE)\b", t)
    if m:
        return _LETTER_ALIASES.get(m.group(1), m.group(1))
    m = re.search(r"(\d{2}(?:[.,]\d)?)\s*(\"|”|″|''|PALC|INCH)?", t)
    cm = re.search(r"(\d{2}(?:[.,]\d)?)\s*CM", t)
    shift = 1.5 if bike_type in ("cross", "trek") else 0.0
    if m and not (cm and cm.start() == m.start()):
        val = float(m.group(1).replace(",", "."))
        if bike_type == "gravel" and 42 <= val <= 64 and not m.group(2):
            return road_cm_to_letter(val)
        if 12 <= val <= 24:
            return inches_to_letter(val - shift)
    if cm:
        val = float(cm.group(1).replace(",", "."))
        if bike_type == "gravel" and 42 <= val <= 64:
            return road_cm_to_letter(val)
        if 30 <= val <= 64:
            return inches_to_letter(val / 2.54 - shift)
    return None


def size_height_range(size: str | None) -> tuple[int, int] | None:
    if not size:
        return None
    parts = size.split("/")
    rngs = [GENERIC_HEIGHT[p] for p in parts if p in GENERIC_HEIGHT]
    if not rngs:
        return None
    return min(r[0] for r in rngs), max(r[1] for r in rngs)


_SIZE_NUM = r"\d{2}(?:[.,]5)?\s*(?:\"|”|″|''|(?i:palc\w*|cm))?"
_BAZAR_SIZE_RX = re.compile(
    # po "velikost"/"vel." bereme i malá písmena ("vel. m"), po "rám" jen velká – "rám s nízkým…" není velikost S
    r"(?:(?i:velikost(?:\s*r[aá]mu)?|vel\.?|size)\s*[:\-]?\s*"
    r"((?i:XXS|XS|S/M|M/L|XXL|XL|S|M|L)|" + _SIZE_NUM + r")"
    r"|(?i:r[aá]m(?:u)?|frame)\s*[:\-]?\s*(XXS|XS|S/M|M/L|XXL|XL|S|M|L|" + _SIZE_NUM + r"))"
    r"(?![A-Za-zá-ž])",
)


def sizes_from_text(text: str, title: str = "", bike_type: str | None = None) -> list[str]:
    """Velikost rámu z volného textu inzerátu: 'velikost S', 'vel. 15"', 'rám 17,5', 'rám 44 cm'."""
    out = []
    for m in _BAZAR_SIZE_RX.finditer(text):
        raw = m.group(1) or m.group(2)
        num = re.match(r"\d{2}", raw.strip())
        if num and int(num.group(0)) in (12, 14, 20, 24, 26, 27, 28, 29) and "cm" not in raw.lower():
            continue  # to je spíš průměr kol
        n = norm_size(raw, bike_type)
        if n and n not in out:
            out.append(n)
    if not out and title:
        m = re.search(r"(?:^|[\s,(])(XS|S|M|L|XL)(?:\s*$|\s*\)|,)", title)
        if m:
            out.append(m.group(1))
    return out


# ---------------- seskupení stejného modelu ----------------

_COLORS = set("""
black white red blue green grey gray silver orange yellow pink purple violet matte matt mat gloss glossy metallic
metalic dark light navy lime teal mint sand olive gold rose pearl azure azur brown petrol raw neon fluo khaki bronze
titan titanium champagne coral burgundy copper chrome cyan magenta turquoise beige ivory anthracite charcoal stone
storm ocean forest midnight deep shiny satin cerna cerny bila bily cervena cerveny modra modry zelena zeleny seda sedy
stribrna stribrny oranzova zluta ruzova fialova matna matny leskla lesky tmave svetle hneda limetka tyrkysova vinova
grafit graphite slate smoke phantom carbon onyx
""".split())
_NOISE = set("""
horske horsky kolo kola mtb hardtail damske damsky panske pansky detske juniorske unisex bike bicycle trail cross xc
pevne celoodpruzene hydraulic hydraulicke disc vel velikost new novinka akce model sleva ram size
""".split())


def group_key(item: Item, specs: Specs) -> str:
    name = strip_accents(item.name.lower())
    name = name.split(" - ")[0] if " - " in name and len(name.split(" - ")[0]) > 8 else name
    name = re.sub(r"\b20\d\d(?:\s*[-/]\s*\d{2})?\b", " ", name)          # roky
    name = re.sub(r"\b(?:27[.,]5|29|26|24|28|650b)\s*(?:\"|”|″|''|er|palc\w*)?", " ", name)
    name = re.sub(r"\bvel\.?\s*\w+|\b(?:xxs|xs|s|m|l|xl|xxl)\b(?=\s*$)", " ", name)
    name = re.sub(r"[\"'”″“()\[\],/+]", " ", name)
    tokens = [t for t in re.split(r"[\s\-_.]+", name) if t]
    brand = strip_accents((item.brand or "").lower()).strip()
    tokens = [t for t in tokens if t not in _COLORS and t not in _NOISE and t != brand]
    if not brand and tokens:
        brand, tokens = tokens[0], tokens[1:]
    # barvy bývají na konci – po prvním barevném slově už nic
    model = " ".join(tokens[:5])
    return f"{brand}|{model}|{specs.wheel or ''}".strip()
