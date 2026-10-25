# Tenis2026

Turnajová aplikace pro tenis postavená na Flasku. Nahrazuje původní PHP
aplikaci (skupinová fáze + ruční Excel pavouk) modernější verzí, která umí
skupinovou fázi i vyřazovací pavouk vygenerovat automaticky, má
přihlašování s rolemi a živé skórování zápasů v reálném čase.

## Funkce

- **Role a přihlášení** – `admin`, `editor` a `rozhodci`, hesla hashovaná
  přes Werkzeug (PBKDF2 se solí na uživatele, ne statický klíč jako
  v originále). Veřejné (nepřihlášené) prohlížení turnajů, žebříčku
  a rozpisů zůstává dostupné všem.
- **Rozhodčí u turnaje** – ke každému turnaji admin/editor přiřadí jednoho
  nebo víc účtů s rolí rozhodčí (karta „Rozhodčí“ na stránce turnaje, ve
  všech fázích). Rozhodčí smí skórovat jen zápasy turnajů, ke kterým je
  takhle přiřazený (admin/editor můžou skórovat kdykoliv/kdekoliv) a rozpis
  skupin ani pavouk nejde vygenerovat, dokud není přiřazený aspoň jeden.
- **Dashboard rozhodčího** – po přihlášení rozhodčí místo seznamu turnajů
  přistane rovnou na `/referee/`: velká, snadno klepatelná záložka pro
  každý kurt (napříč všemi přiřazenými turnaji ve skupinové fázi) plus
  zápasy v pavouku, které čekají na výsledek. Dokud zápas nezačal, kurt
  ukazuje jen velké tlačítko „Zahájit zápas“ se jmény hráčů (a kdo je
  další na řadě na tom samém kurtu) – žádné skóre navíc, žádný výsledek
  předchozího zápasu, to už rozhodčí řešit nemusí. U právě probíhajícího
  zápasu je živé skóre a ovládání – +1 bod i −1 bod pro každý tým zvlášť
  (pro opravu překlepnutí bez zásahu do skóre soupeře) a vrátit poslední
  bod. Po dokončení zápasu se nic samo nepřepíná – zůstane vidět „Zápas
  dokončen“ i tlačítko „Vrátit poslední bod“ (kdyby bylo potřeba skóre
  ještě opravit), a rozhodčí sám tlačítkem „Pokračovat na další zápas“
  přejde na další zápas na tom kurtu, až bude připravený. Rozložení
  (i horní lišta) je zjednodušené a uzpůsobené na dotyk pro tablet
  a mobil (iPhone/Android).
- **Hráči a turnaje** – evidence hráčů, turnaje ve formátu dvouhra nebo
  čtyřhra (u čtyřhry se dva hráči zapisují jako tým; stejný hráč nejde
  vybrat na obě pozice a týmu lze zadat vlastní jednoznačný název).
- **Kurty a skupiny** – volitelná skupinová fáze: přiřazení týmů do skupin,
  správa kurtů.
- **Round-robin rozpis skupin** – automatické vygenerování rozpisu (každý s
  každým) pro každou skupinu a rozvržení zápasů na kurty tak, aby žádný
  tým/hráč nebyl naplánován na dva kurty současně. Kurty se drží striktně
  vyrovnané (žádný kurt nezůstává pozadu), a v rámci toho se přednostně
  řeší, aby měl tým mezi svými zápasy alespoň nějakou pauzu (ne hned další
  zápas hned po sobě, klidně na jiném kurtu) – a až pak, aby nehrál pořád
  na jednom kurtu a aby se skupiny na kurtech prolínaly místo bloků
  (nejdřív celá jedna skupina, pak druhá). Není to tvrdá záruka – při málu
  kurtů vůči počtu zápasů se to výjimečně nepovede – ale minimalizuje to,
  jak často se to stane. Na stránce turnaje ve skupinové fázi je rozpis
  vidět jak podle kurtů, tak postupně v pořadí, jak se bude hrát – první
  zápas Kurtu A, pak Kurtu B, Kurtu C atd., pak znovu druhý zápas Kurtu A
  a tak dál pod sebou.
- **Pavouk** – automatické vygenerování single-elimination pavouku podle
  standardního nasazování, včetně BYE pro počty mimo mocninu dvou a jejich
  automatického postupu. Zápasy v pavouku se zapisují stejně jako ve
  skupině – živě bod po bodu (žádné samostatné „zapsat ručně“ bez
  skutečného skóre po setech), stejně pro admina, editora i rozhodčího.
- **Velký a malý pavouk** – při generování pavouku ze skupin lze volitelně
  zadat dvě čísla: kolik týmů z KAŽDÉ skupiny půjde do velkého pavouku a
  kolik dalších do malého. Zbylí postupující (podle pořadí, jak skončili ve
  skupině) se pak rozehrají ve vlastním, nezávislém malém pavouku místo aby
  ze soutěže úplně vypadli. Nezadá-li se malý pavouk (necháno na 0), chová
  se to jako dřív – jeden pavouk pro všechny postupující, s běžným
  bodováním podle toho, v jakém kole kdo vypadl (Champion/Runner-up/
  Semifinalista/...).

  Jakmile má turnaj malý pavouk, oba pavouky se automaticky odehrají tak,
  aby vyšlo přesné pořadí pro úplně každého, ne jen kdo vyhrál – u každého
  kola navíc k běžnému postupu do dalšího kola hrají i poražení mezi sebou
  o umístění (zápas o 3. místo, o 5. místo, o 7. místo atd.), stejně jako u
  klasických turnajů s kompletním pořadím. Velký pavouk s N týmy obsadí
  místa 1. až N., malý pavouk na něj plynule naváže od N+1. místa dál – tzn.
  žádné umístění v malém pavouku nikdy nepředběhne žádné umístění ve velkém.
  Zápasy o umístění se skórují a opravují úplně stejně jako běžné zápasy
  (živě bod po bodu, s možností opravy admina) – oprava jednoho zápasu
  zkaskádovaně zruší i výsledky navazujících zápasů v OBOU směrech (postup
  vítěze i sestup poraženého do zápasu o horší umístění), ne jen postup
  vítěze jako u běžného pavouku. Turnaj je dohraný, až mají výsledek úplně
  všechny zápasy o umístění v obou pavoucích.

  Na veřejném monitoru se takový turnaj zobrazí jako klasické pavoukové
  schéma se spojnicemi mezi zápasy (ne jen seznam kol) - "Velké finále"
  nahoře (postup až do finále, s vedlejšími krabičkami o 3., 5., 7. místo
  atd. tam, kde v pavouku vznikají), "Malé finále" stejným způsobem níž.
  Admin stránka turnaje si drží svůj current přehled po kolech (se
  skórovacími tlačítky) - schéma se spojnicemi je jen pro veřejný monitor.
  Po vygenerování pavouku admin stránka turnaje nezmizí ani přehled
  skupinové fáze (pořadí + oba rozpisy zápasů) - zůstává vidět pod
  pavoukem, jen bez tlačítek na skórování/opravu (výsledky skupin jsou po
  vygenerování pavouku zamčené).

  Zápasy pavouka (velkého i malého) automaticky dostanou i kurt, na
  stejný způsob jako rozpis skupin - protože se ale (na rozdíl od skupin)
  neví dopředu, kdo bude hrát druhé a další kolo, dokud se neodehraje to
  předchozí, rozdělují se kurty jen podle zatížení (rovnoměrně), ne podle
  konkrétních týmů. Výjimka: finále (o 1.–2. místo) je vždy na prvním
  kurtu podle abecedy a zápas o 3. místo vždy na druhém, bez ohledu na
  vytížení - ty dva kurty pak fungují jako "hlavní/vedlejší kurt" celého
  turnaje.
- **Živé skórování** – bod po bodu s konfigurovatelnými pravidly na úrovni
  turnaje (na kolik bodů, rozdíl, tiebreak, počet setů), s okamžitým
  přenosem přes WebSockety (Flask-SocketIO) všem, kdo se na zápas dívají,
  a možností vrátit poslední bod (i napříč hranicí setu nebo postupu
  v pavouku). Rozehraný, ještě nedokončený zápas (v aktuálně hrané sadě)
  ukazuje živé skóre i v pavouku a v rozpisu skupin, ne jen v křížové
  tabulce - v pavouku přímo u řádku každého týmu (červeně), dokud se sada
  nedohraje. Všude, kde se zobrazuje soupeř (pavouk, tabulky, rozpis,
  skórovací stránka), se u čtyřhry s vlastním názvem týmu ukazuje jen ten
  název (ne "Název týmu (Hráč 1 / Hráč 2)") - jména hráčů zůstávají vidět
  jen na stránce se seznamem přihlášek, kde se admin/editor stará o
  přiřazení hráčů k týmům.
- **Oprava výsledku (jen admin)** – u už dohraného zápasu (skupina i
  pavouk) admin může tlačítkem „Opravit výsledek“ zrušit zapsaný výsledek
  úplně (pro spor nebo omyl rozhodčího) a zápas se dá znovu odehrát od
  začátku. U skupiny se tabulka pořadí přepočítá automaticky (počítá se
  vždy živě), ale jen dokud z té skupinové fáze ještě nebyl vygenerován
  pavouk – pak už je oprava starého skupinového výsledku zamčená, protože
  by se tím zpětně neproměnilo složení pavouku. U pavouku platí totéž
  pro postup dál: pokud vítěz zápasu, co se opravuje, už postoupil
  a odehrál další kolo, oprava to celé zkaskádovaně vrátí – smaže
  i výsledky navazujících zápasů (jen v té jedné větvi pavouku, ostatní
  zápasy zůstanou beze změny) a případně i připsané body do žebříčku,
  pokud už byl turnaj dokončený.
- **Žebříček** – po dokončení turnaje se hráčům přičtou body podle umístění;
  u čtyřhry dostávají stejné body oba hráči týmu.
- **Veřejný monitor** – bez horní lišty, škáluje pro portrátové obrazovky
  (1080×1920 a odpovídající 4K/8K), aktualizuje se živě přes WebSockety.
  V „Nastavení monitoru“ (dostupné ze stránky turnaje pro adminy/editory)
  lze zvlášť zapnout/vypnout tabulku pořadí, klasickou křížovou tabulku
  (kdo s kým a jak hrál), pavouk (jakmile je vygenerovaný) a výsledky
  turnaje (jakmile je turnaj dohraný), a pro každou z nich nastavit, jak
  dlouho se má zobrazovat. Když je zapnuté víc než jedno z nich, monitor
  mezi nimi automaticky střídá po nastavené době; když zůstane zapnuté
  jen jedno, zůstává zobrazené natrvalo bez překlápění. Pořadí řádků i
  sloupců v křížové tabulce je pevné podle
  toho, jak týmy do skupiny poprvé přibyly, a dál se s výsledky nepřehazuje
  – přehazuje se jen hodnota ve sloupci „Pořadí“. Díky tomu zůstává vždycky
  jasné, který řádek/sloupec patří kterému týmu, i když se pořadí ve
  skupině mění.

## Instalace a spuštění

### Linux / macOS

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
flask --app run.py db upgrade
python run.py
```

### Windows (PowerShell)

Na Windows se Python typicky volá přes launcher `py`, ne `python3`.

```powershell
py -m venv venv
venv\Scripts\Activate.ps1
pip install -r requirements.txt
flask --app run.py db upgrade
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

Aplikace poběží na `http://127.0.0.1:5000` a zároveň naslouchá na všech
síťových rozhraních (`0.0.0.0`), takže je dostupná i z jiných zařízení ve
stejné síti (telefon/tablet rozhodčího) – ne jen z počítače, na kterém
běží. Data se ukládají do SQLite databáze v adresáři `instance/`. `run.py`
spouští appku přes `socketio.run()`, což je potřeba pro fungování živého
skórování.

### Připojení z jiného zařízení (telefon/tablet rozhodčího) po síti

1. Zjisti lokální IP adresu počítače, na kterém appka běží:
   `ipconfig` (Windows, hledej „IPv4 Address“ u aktivní sítě) nebo
   `ip addr` / `ifconfig` (Linux/macOS). Bude to něco jako `192.168.1.42`.
2. Na druhém zařízení (musí být na stejné Wi-Fi/síti) otevři
   `http://192.168.1.42:5000` (s tou svojí IP adresou).
3. Pokud se nic nenačte a jsi na Windows, skoro jistě to blokuje Windows
   Defender Firewall – appka poslouchá správně, ale příchozí spojení se k
   ní vůbec nedostane. Řešení:
   - Při úplně prvním spuštění `run.py` (i z PyCharmu) by se mělo objevit
     okno „Windows Defender Firewall has blocked some features“ – zaškrtni
     **Private networks** (ne Public) a potvrď.
   - Pokud se okno neobjevilo nebo jsi ho omylem zavřel, přidej pravidlo
     ručně – spusť PowerShell **jako administrátor** a zadej:
     ```powershell
     New-NetFirewallRule -DisplayName "Tenis2026 (port 5000)" -Direction Inbound -Protocol TCP -LocalPort 5000 -Action Allow -Profile Private
     ```
   - Firewall často blokuje podle konkrétního programu (`python.exe` resp.
     interpretu z `venv`), ne jen podle portu – pokud pravidlo na port
     nepomůže, zkontroluj v „Windows Defender Firewall with Advanced
     Security“ → Inbound Rules, jestli tam `python.exe`/PyCharm nemá
     vytvořené pravidlo s **Block**, a přepni ho na Allow (nebo pravidlo
     smaž, ať se při příštím spuštění zeptá znovu).
   - Firewall na routeru/AP obvykle nevadí, pokud jsou obě zařízení ve
     stejné podsíti (běžná domácí/hotelová Wi-Fi); týká se to jen
     Windows Firewall na počítači, kde appka běží.
4. Port (5000) i host (0.0.0.0) jde přepsat proměnnými prostředí `PORT` a
   `HOST`, kdyby byl port 5000 na tom počítači obsazený něčím jiným.

### Databázové migrace

Schéma databáze se spravuje přes Flask-Migrate (Alembic) — appka si
tabulky sama nevytváří, takže **`flask db upgrade` je potřeba spustit i
při prvním nastavení** (viz výše).

Pokud jsi appku už dřív spouštěl a narazil jsi na chybu typu
`no such column: ...` – tvoje databáze byla založená ještě před zavedením
migrací. Jednorázově smaž `instance/tenis2026.db` (je to jen lokální
vývojová databáze) a spusť `flask --app run.py db upgrade` znovu; od teď
už další změny modelu projdou přes migraci a data v databázi zůstanou.

Po každé změně v `app/models.py`:

```bash
flask --app run.py db migrate -m "popis změny"
flask --app run.py db upgrade
```

Vygenerovaný migrační skript v `migrations/versions/` stojí za to
před commitnutím zkontrolovat (Alembic autogenerování občas potřebuje
ruční douladění, např. u přejmenování sloupce).

### Vytvoření prvního administrátora

```bash
flask --app run.py create-admin --username admin
```

Program se zeptá na heslo (zadá se dvakrát pro kontrolu). Přihlásit se pak
lze přes tlačítko „Přihlásit“ v hlavičce stránky.

### Správa účtů

Po přihlášení jako administrátor se v hlavičce stránky objeví odkaz „Účty“
(`/users`), kde lze:

- založit nový účet (rozhodčí, editor, admin),
- upravit jméno, přihlašovací jméno nebo roli existujícího účtu,
- nastavit nové heslo (pole necháš prázdné, pokud ho měnit nechceš),
- smazat účet.

Další `create-admin` příkaz v terminálu už tedy není potřeba – slouží jen
k založení úplně prvního účtu, než existuje kdokoliv, kdo by se mohl
přihlásit a založit další účty přes rozhraní. Administrátor si nemůže
přes rozhraní odebrat vlastní admin roli ani smazat vlastní účet (aby se
omylem nezamkl mimo appku).

Živá obrazovka skórování používá klienta socket.io načítaného z CDN
(`cdn.socket.io`) – pro její použití je potřeba připojení k internetu na
zařízení rozhodčího.

### Nasazení mimo lokální vývoj

Výchozí nastavení je bezpečné pro lokální vývoj, ale pro ostrý provoz je
potřeba nastavit:

- **`SECRET_KEY`** – env proměnná s náhodným řetězcem (appka jinak běží
  s vývojovým klíčem a při startu to napíše do logu jako varování).
- **`SESSION_COOKIE_SECURE=1`** – jakmile appka běží za HTTPS, aby se
  session cookie posílala jen šifrovaně.
- Přihlašovací formulář si po 5 neúspěšných pokusech ze stejné IP adresy
  na 15 minut zamkne (jednoduchá ochrana proti zkoušení hesel nazdařbůh –
  originál neměl žádnou).

## Testy

Po aktivaci venv a instalaci závislostí (viz výše):

```bash
pytest
```

## Struktura projektu

```
app/
  models.py            SQLAlchemy modely (User, Player, Tournament, Group,
                        Court, TournamentEntry, Match, MatchSet, Point, ...)
  bracket.py            logika generování pavouku, postupu a bodování
  round_robin.py         round-robin rozpis skupin + rozvržení na kurty
  scoring_engine.py       živé skórování bod po bodu (MatchSet/Point)
  access_control.py       roles_required dekorátor
  sockets.py               WebSocket (Flask-SocketIO) event handlery
  routes/                   Flask blueprinty (auth, hráči, turnaje, žebříček, skórování)
  templates/                 Jinja2 šablony
  static/style.css            styl
tests/                          pytest testy
```
