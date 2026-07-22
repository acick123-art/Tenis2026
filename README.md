# Tenis2026

Turnajová aplikace pro tenis postavená na Flasku. Umožňuje spravovat hráče,
vytvářet turnaje s pavoukem (single elimination), zapisovat výsledky zápasů
a sledovat celkový žebříček bodů napříč turnaji.

## Funkce

- **Hráči** – evidence hráčů (jméno, email).
- **Turnaje** – vytvoření turnaje, přihlašování hráčů s nasazením (seed).
- **Pavouk** – automatické vygenerování single-elimination pavouku podle
  standardního nasazování (1 vs. poslední, 2 vs. předposlední, ...), včetně
  automatického doplnění volných míst (BYE) pro počty hráčů, které nejsou
  mocninou dvou, a jejich automatického postupu do dalšího kola.
- **Zápis výsledků** – u každého připraveného zápasu lze zvolit vítěze a
  zapsat skóre; vítěz automaticky postupuje do dalšího kola.
- **Žebříček** – po dokončení turnaje se hráčům přičtou body podle umístění
  (vítěz 100, finalista 60, semifinalista 35, čtvrtfinalista 20, osmifinalista
  10, dříve vypadnutí 5) a celkový žebříček je vidět na stránce Žebříček.

## Instalace a spuštění

```bash
pip install -r requirements.txt
python run.py
```

Aplikace poběží na `http://127.0.0.1:5000`. Data se ukládají do SQLite
databáze v adresáři `instance/`.

## Testy

```bash
pip install -r requirements.txt
pytest
```

## Struktura projektu

```
app/
  models.py          SQLAlchemy modely (Player, Tournament, Match, ...)
  bracket.py          logika generování pavouku, postupu a bodování
  routes/              Flask blueprinty (hráči, turnaje, žebříček)
  templates/            Jinja2 šablony
  static/style.css      styl
tests/                   pytest testy (bracket logika + HTTP flow)
```
