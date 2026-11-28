# bikesearch – agregátor nabídky jízdních kol (CZ)

Lokální aplikace, která po stisku **Obnovit nabídku** projde **20 českých cykloshopů a Bazoš** a stáhne
horská, krosová, treková a gravel kola **včetně velikostí rámu a skladu po velikostech**. Parametry
z různých obchodů sjednotí a ukáže je na jedné stránce s filtry, srovnáním, historií cen a prokliky
do obchodů.

Vznikla pro hledání kola pro dítě vyšší než 160 cm, tedy kola pro dospělé v malém rámu XS/S. Výchozí
filtr proto hledá kola, která mají **vhodnou velikost skladem**.

![Ukázka](screenshot.png)

## Spuštění

### Docker

```bash
docker compose up -d --build
```

Pak otevřete <http://localhost:8000>. Data se ukládají do `./data/kola.sqlite`.

### Python (3.11+)

```bash
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m app                                     # http://localhost:8000
```

Při prvním spuštění klikněte na **Obnovit nabídku**. První stažení trvá zhruba 30–40 minut, protože
u každého kola se načítá detail s velikostmi. Obchody se stahují souběžně, každý zvlášť pomalu.
Další obnovení stahují znovu jen změněné položky nebo detaily starší než 12 hodin, takže trvají jen
několik minut. Volba **úplný** stáhne znovu všechno.

Stahovat jde i bez webu:

```bash
python -m app refresh                     # všechny zdroje
python -m app refresh onemove kupkolo     # jen vybrané (názvy viz tabulka níže)
python -m app refresh --full              # i všechny detaily znovu
```

## Co umí

- **Velikost podle výšky** – zadáte výšku jezdce a aplikace u každého kola vyhodnotí velikosti:
  - zelená = vhodná a skladem,
  - světle zelená = vhodná, ale obchod sklad konkrétní velikosti neuvádí,
  - oranžová = vhodná, ale jen na objednávku nebo dotaz.

  Výšku jezdce bere z tabulky výrobce, pokud ji obchod uvádí (Bikemax, Kolokrám, Bikeway, Kolasport).
  Jinak použije orientační tabulku podle typu kola (MTB, krosové/trekové, gravel v cm) a v detailu je
  to označené hvězdičkou.
- **Typ kola** – horská (MTB), krosová, treková a gravel.
- **Filtry** – cena, průměr kol, hardtail nebo celoodpružené, brzdy (hydraulické/mechanické/V),
  vidlice (vzduch/pružina, zdvih), převodníky 1×/2×/3×, materiál, hmotnost, dámská geometrie, značka,
  obchod, jen ve slevě, jen oblíbené a fulltext. Filtry se ukládají do URL, takže sestavu jde uložit
  do záložek nebo poslat.
- **Seskupení stejného modelu** z více obchodů do jedné karty, s nejlevnější nabídkou nahoře.
- **Srovnání** 2–4 kol v tabulce. Rozdílné řádky jsou zvýrazněné a nejlepší hodnota v řádku je zelená.
- **Skóre výbavy a poměr cena/výbava** – jednoduchý bodový součet (hydraulické brzdy +3, vzduchová
  vidlice +2, 1× převod +1, …). Rozpis bodů je vidět v detailu.
- **Historie cen** – každé obnovení zapíše změnu ceny. Aplikace ukazuje štítek „↓ zlevněno“
  a nejnižší cenu za dobu sledování.
- **Oblíbené a poznámky** u kol.
- **Bazar** (Bazoš) – nejnovější inzeráty z rubrik Horská kola, Silniční kola (jen gravel) a Ostatní
  cyklistika (jen krosová/treková). Velikost a parametry se čtou z textu inzerátu.

## Zdroje

| Obchod | `název` | Jak se čte | Sklad po velikostech |
|---|---|---|---|
| Mojekolo / OneMove | `onemove` | karty výpisu + JSON-LD v detailu | ano |
| Kupkolo.cz | `kupkolo` | platforma wpj.cz (JSON-LD + dataLayer) | ano |
| Bikero | `bikero` | wpj.cz (JSON-LD) | ano |
| Bikemax | `bikemax` | Shoptet | ano + výška jezdce |
| Bike-life | `bikelife` | JSON-LD `ProductGroup` | ano |
| Cyklo Point (Merida) | `cyklopoint` | karty výpisu + detail | jen za celé kolo |
| Kolokrám | `kolokram` | wpj.cz (JSON-LD) | ano + výška jezdce |
| ŠtěrbaBike | `sterbabike` | JSON-LD + přepínač velikostí | ano |
| Harfasport | `harfasport` | karty výpisu + JSON-LD | nabízené velikosti |
| KUR sport | `kursport` | karty výpisu + detail | nabízené velikosti |
| CykloNěmčík | `cyklonemcik` | karty výpisu | ne (velikost v názvu) |
| Axit | `axit` | karty výpisu + varianty v detailu | ano |
| Cyklobest | `cyklobest` | wpj.cz (JSON-LD + bloky variant) | ano |
| ElementStore (Trek) | `elementstore` | karty výpisu (velikosti se skladem) | ano |
| Bikeway (Specialized) | `bikeway` | Shoptet | nabízené velikosti + výška jezdce |
| Katmar Bike Center | `katmar` | PrestaShop + JSON-LD | nabízené velikosti |
| Velosport Valenta | `velosport` | Shoptet | ano |
| Bike-centrum | `bikecentrum` | Shoptet | ano |
| MTBshop | `mtbshop` | Shoptet | každá velikost je samostatný produkt |
| Kolasport | `kolasport` | PrestaShop | nabízené velikosti + výška jezdce |
| Bazoš | `bazos` | rubriky bazaru | z textu inzerátu |

**Nedostupné obchody** (blokují automatické stahování, z domácí IP adresy to může být jinak):
- **Koloshop** – ochrana proti robotům.
- **Ski a Bike Centrum Radotín**, **Krabcycles** – Cloudflare 403.
- **Cyklospeciality** – 403.
- **Decathlon, Sportisimo, Alza, Heureka** – Cloudflare.
- **Sbazar** – zakazuje roboty v `robots.txt`.

### Přidání obchodu

1. **Shoptet** (patička „Shoptet“, obrázky z `cdn.myshoptet.com`) – stačí pár řádků v
   `app/scrapers/shoptet.py`:

   ```python
   class MujObchod(ShoptetScraper):
       name = "mujobchod"
       label = "Můj obchod"
       base_url = "https://www.mujobchod.cz/"
       categories = [("/horska-kola/", "mtb"), ("/gravel-kola/", "gravel")]
   ```

2. **Obchod s JSON-LD v detailu** (ve zdrojovém kódu produktu je `"@type": "Product"` nebo
   `"ProductGroup"`) – potomek `JsonLdScraper` v `app/scrapers/shops_jsonld.py`. Výpis se čte
   z JSON-LD `ItemList`, nebo z odkazů podle `link_rx`, nebo z karet podle `CardSpec`.
3. **Ostatní** – potomek `JsonLdScraper` s `CardSpec` (CSS selektory karty: odkaz, cena, původní cena,
   sklad, velikosti), viz `app/scrapers/shops_html.py`.

Nakonec obchod zaregistrujte v `app/scrapers/__init__.py`.

## Slušné chování ke zdrojům

- respektuje `robots.txt` včetně wildcard pravidel,
- posílá jeden požadavek za 0,7–1 s na každý web,
- detail produktu stahuje znovu, jen když se změnila cena nebo dostupnost, nebo když je starší než
  12 hodin (`DETAIL_TTL_HOURS`),
- nestahuje detaily elektrokol a dětských kol 12–20″.

Je to nástroj pro osobní srovnání. Stažená data nepublikujte dál.

## Nastavení (proměnné prostředí)

| Proměnná | Výchozí | Význam |
|---|---|---|
| `PORT` / `HOST` | `8000` / `127.0.0.1` | kde aplikace poslouchá |
| `KOLA_DB` | `data/kola.sqlite` | soubor databáze |
| `DETAIL_TTL_HOURS` | `12` | po kolika hodinách stáhnout detail znovu |
| `MISSING_GRACE_HOURS` | `36` | kolo, které ve výpisu obchodu chybí déle, se skryje (některé obchody mají nestabilní pořadí výpisu) |
| `BAZOS_PAGES` | `25` | kolik stránek rubriky Horská kola na Bazoši projít (ostatní rubriky 40 %) |

## Vývoj

```bash
pytest          # testy parserů nad ořezanými vzorky stránek v tests/fixtures (bez sítě)
```

Když obchod změní web, adaptér začne vracet 0 položek nebo chybu. Je to vidět v panelu průběhu po
obnovení. Oprava: uložit aktuální stránku, ořezat ji na potřebné prvky
(`python tests/trim_fixture.py stranka.html tests/fixtures/obchod.html ".karta-produktu"`), upravit
selektory a pustit testy.

```
app/
  main.py            FastAPI – API a stránka
  refresh.py         orchestrace stahování (souběh, TTL detailů, deaktivace zmizelých)
  db.py              SQLite – produkty, velikosti, historie cen, oblíbené
  normalize.py       parametry → jednotné (typ kola, kola, brzdy, vidlice…), velikosti, seskupení
  scoring.py         skóre výbavy
  scrapers/          adaptéry: shoptet, wpj (wpj.cz), jsonld (obecný), shops_html, kolasport, bazos
  static/            UI (Alpine.js, bez build kroku)
tests/               testy + ořezané vzorky stránek
```
