from .bazos import Bazos
from .kolasport import Kolasport
from .shoptet import BikeCentrum, Bikemax, Bikeway, MtbShop, Velosport
from .shops_html import Axit, CykloNemcik, CykloPoint, Elementstore, Harfasport, KurSport, OneMove, SterbaBike
from .shops_jsonld import BikeLife, Katmar
from .wpj import Bikero, Cyklobest, Kolokram, Kupkolo

# Pořadí = pořadí v UI (velké obchody první). Nový obchod: napsat potomka ShoptetScraper / JsonLdScraper
# (případně s CardSpec pro výpis) a přidat ho sem.
SCRAPERS = {cls.name: cls for cls in (
    OneMove, Kupkolo, Bikero, Bikemax, BikeLife, CykloPoint, Kolokram, SterbaBike, Harfasport,
    KurSport, CykloNemcik, Axit, Cyklobest, Elementstore, Bikeway, Katmar,
    Velosport, BikeCentrum, MtbShop, Kolasport,
    Bazos,
)}

# Obchody ze seznamu hlavních českých cykloshopů, které automatické stahování blokují.
BLOCKED = {
    "Koloshop.cz": "ochrana proti robotům („Making sure you're not a bot“)",
    "Ski a Bike Centrum Radotín": "Cloudflare – 403",
    "Krabcycles.cz": "Cloudflare – 403",
    "Cyklospeciality.cz": "server vrací 403",
    "Decathlon, Sportisimo, Alza, Heureka": "Cloudflare / ochrana proti robotům",
    "Sbazar.cz": "robots.txt zakazuje roboty",
}
