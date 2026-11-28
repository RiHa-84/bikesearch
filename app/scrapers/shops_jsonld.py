"""Obchody obsluhované obecným JSON-LD adaptérem (detail = schema.org Product/ProductGroup)."""
from .jsonld import JsonLdScraper


class BikeLife(JsonLdScraper):
    name = "bikelife"
    label = "Bike-life"
    base_url = "https://www.bike-life.cz/"
    link_rx = r"^(?:https://www\.bike-life\.cz)?/[a-z0-9-]+/d\d+$"
    page_url = None  # stránkuje přes rel="next"
    categories = [("/horska-kola-29", "mtb"), ("/horska-kola-panska-27-5", "mtb"), ("/horska-kola-damska-27-5", "mtb"),
                  ("/celoodpruzena-kola", "mtb"), ("/krosova-kola-panska", "cross"), ("/krosova-kola-damska", "cross"),
                  ("/krosova-trekingova-kola", "cross"), ("/cyklokrosova-kola", "gravel")]


class Katmar(JsonLdScraper):
    name = "katmar"
    label = "Katmar Bike Center"
    base_url = "https://www.katmar.cz/"
    url_filter = r"/cs/(?:horske-kola|gravel|celoodpruzena|mullet|enduro|trail|fat)[^/]*/"
    categories = [("/cs/716-horske-kola-29", "mtb"), ("/cs/717-horske-kola-27-5", "mtb"),
                  ("/cs/718-mullet-horske-kola", "mtb"), ("/cs/719-horske-kola-26", "mtb"),
                  ("/cs/527-gravel-kola", "gravel")]
