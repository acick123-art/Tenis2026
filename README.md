# Tenis2026

Turnajová aplikace pro tenis postavená na Flasku. Umožňuje spravovat hráče,
vytvářet turnaje s pavoukem (single elimination), zapisovat výsledky zápasů
a sledovat celkový žebříček bodů napříč turnaji.

## Funkce

- **Hráči** – evidence hráčů (jméno, email).
- **Turnaje** – vytvoření turnaje ve formátu dvouhra nebo čtyřhra,
  přihlašování hráčů (u čtyřhry ve dvojicích tvořících tým) s nasazením
  (seed).
- **Pavouk** – automatické vygenerování single-elimination pavouku podle
  standardního nasazování (1 vs. poslední, 2 vs. předposlední, ...), včetně
  automatického doplnění volných míst (BYE) pro počty hráčů/týmů, které
  nejsou mocninou dvou, a jejich automatického postupu do dalšího kola.
- **Zápis výsledků** – u každého připraveného zápasu lze zvolit vítěze a
  zapsat skóre; vítěz (hráč nebo tým) automaticky postupuje do dalšího kola.
- **Žebříček** – po dokončení turnaje se hráčům přičtou body podle umístění
  (vítěz 100, finalista 60, semifinalista 35, čtvrtfinalista 20, osmifinalista
  10, dříve vypadnutí 5); u čtyřhry dostávají stejné body oba hráči týmu.
  Celkový žebříček je vidět na stránce Žebříček.

## Instalace a spuštění

### Linux / macOS

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python run.py
```

### Windows (PowerShell)

Na Windows se Python typicky volá přes launcher `py`, ne `python3`.

```powershell
py -m venv venv
venv\Scripts\Activate.ps1
pip install -r requirements.txt
python run.py
```

Pokud aktivace venv selže hláškou o zakázaném spouštění skriptů, povol ho
jednorázově pro aktuálního uživatele a zkus aktivaci znovu:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

Po aktivaci se na začátku řádku objeví `(venv)`. Prostředí příště znovu
aktivuješ stejným příkazem (`venv\Scripts\Activate.ps1` resp.
`source venv/bin/activate`) – není potřeba ho znovu vytvářet.

Aplikace poběží na `http://127.0.0.1:5000`. Data se ukládají do SQLite
databáze v adresáři `instance/`.

## Testy

Po aktivaci venv a instalaci závislostí (viz výše):

```bash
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
