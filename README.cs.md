# e39diag

[English](README.md)

Multiplatformní diagnostický nástroj pro **BMW E39 530d** s motorem M57. Komunikuje s řídicími jednotkami přes kabel K+DCAN
a ve webovém rozhraní zobrazuje živá data motoru a podvozku a chybové kódy celého vozu v češtině a angličtině.

![Živá data motoru](docs/engine.png)

## O projektu

Nástroj INPA je vázaný na systém Windows a data z řídicích jednotek zobrazuje převážně v němčině. e39diag poskytuje základní
diagnostické funkce bez těchto omezení: vlastní implementaci komunikačních protokolů, vlastní dekódování odpovědí a vlastní popisy
chyb i měřených veličin. Nepotřebuje žádný program ani soubor BMW.

Projekt je určen majitelům BMW E39 530d s motorem M57 a řídicí jednotkou DDE 4.0. Referenčním vozem je E39 530d Touring,
rok výroby 2002, 142 kW, manuální převodovka.

## Funkce

- **Živá data:** přibližně 160 měřených veličin, grafy skutečných a požadovaných hodnot plnicího tlaku, tlaku v railu
  a hmotnosti nasávaného vzduchu.
- **Korekce vstřikovaného množství** pro jednotlivé válce.
- **Zdraví motoru:** porovnání tlaků a korekcí vstřiku s orientačními mezemi, z živých dat i ze záznamu jízdy,
  průběh ohřevu motoru a kontrola termostatu.
- **Živá data podvozku:** úhel natočení volantu z DSC i ze snímače, otáčky kol, stáčivá rychlost, příčné zrychlení, tlak brzd
  a stav spínačů.
- **Topení:** teploty výměníků a interiéru, vodní ventily, přídavné čerpadlo, poloha klapek a chyby jednotky klimatizace.
  Na voze zatím neotestováno.
- **Rozbor jízdy:** ze záznamu hledá příčinu topení, které ve vyšších otáčkách přestane hřát, a nízkého podávacího tlaku paliva.
- **Čtení chyb celého vozu:** 22 adres řídicích jednotek včetně motoru, ABS/DSC, airbagu, klimatizace a karosářské elektroniky.
  Součástí výpisu je stav závady, četnost a uložené provozní podmínky, pokud je jednotka poskytuje.
- **Mazání chyb** ve zvolených jednotkách s potvrzením, zálohou původního stavu a kontrolním čtením.
- **Test komponent:** přístroje, gong, displej a klapky klimatizace, vyhřívání zadního skla, ostřikovače,
  otevření zadních dveří a jejich okna u Touringu, vnější světla postupně po jednom.
- **Porovnání dvou čtení** celého vozu: nové, zmizelé a trvající závady.
- **Diagnostický protokol:** přehled čtení vozu ve formátu HTML k tisku nebo uložení do PDF.
- **Záznam dat** do formátu CSV a jejich prohlížení v aplikaci.
- **Simulátor vozu** pro vývoj a testování.

| Chybové kódy | Korekce po válcích |
|---|---|
| ![Chybové kódy](docs/faults.png) | ![Korekce po válcích](docs/cylinders.png) |

## Požadavky

- kabel K+DCAN s převodníkem FTDI a přepínačem pinů 7 a 8
- [uv](https://docs.astral.sh/uv/)

## Instalace

**1. Instalace uv**

| Systém | Příkaz |
|---|---|
| Windows | `winget install astral-sh.uv` |
| macOS | `brew install uv` |
| Linux | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |

**2. Stažení projektu**

```bash
git clone https://github.com/TyrKysS/e39diag.git
cd e39diag
```

**3. Nastavení systému**

- **Windows:** vyžaduje ovladač FTDI.
- **macOS:** ovladač je součástí systému.
- **Linux:** ovladač je součástí jádra. Uživatel musí mít přístup k sériovému portu, v distribucích Debian a Ubuntu členstvím
  ve skupině `dialout`.

## Použití

1. Nastavit přepínač kabelu do polohy s propojenými piny 7 a 8 a kabel připojit k vozu a počítači.
2. Zapnout zapalování a ukončit ostatní programy, které kabel používají.
3. Spustit aplikaci:

```bash
uv run e39diag app          # připojení k vozu
uv run e39diag app --sim    # simulátor
uv run e39diag app --sim --fault flow   # topení ve vysokých otáčkách selže; také control, flaps
```

Rozhraní je dostupné na adrese `http://127.0.0.1:8039`. V systému macOS lze aplikaci spustit také souborem `E39 Diag.command`.

### Korekce po válcích

Řídicí jednotka korekce poskytuje až po spuštění testu tlačítkem na kartě *Válce*. Test nemění uložená data a ukončí se
tlačítkem nebo zavřením aplikace.

### Zdraví motoru

Karta *Zdraví motoru* porovná naměřené hodnoty s mezemi a u každé uvede, zda je v pořádku, mimo meze, nebo nezměřena. Meze jsou
orientační, pocházejí z návodu *M57 Fehlersuche* 3.09 (U. Sendrowski), nikoli od BMW. Hodnoty při volnoběhu se vyhodnocují
z živých dat, hodnoty z jízdy ze záznamu:

1. Zapnout zapalování, otevřít kartu *Zdraví motoru* a stisknout *Nahrávat* ještě před startem motoru.
2. Nastartovat. Na zahřátém motoru při volnoběhu spustit test na kartě *Válce*, záznam přitom pokračuje.
3. Při jízdě zařadit úsek s plným plynem. Aplikaci obsluhuje spolujezdec.
4. Zastavit záznam a zvolit ho na kartě jako *Zdroj dat*. Při živých datech zůstávají hodnoty z jízdy nezměřené.

Průběh hodnot při jízdě zobrazuje karta *Motor*. Přepnutí karty záznam nepřeruší.

U záznamu se zobrazí také průběh ohřevu motoru. Pro dobu ohřevu a kontrolu termostatu musí záznam začít před startem studeného
motoru a pokračovat za jízdy alespoň 5 minut po ustálení teploty. Ustálená teplota pod 85 °C se označí jako možná závada
termostatu. Spuštěná aplikace brání uspání počítače při nečinnosti, víko ale musí zůstat otevřené.

### Podvozek

Karta *Podvozek* zobrazuje živá data jednotky DSC a snímače natočení volantu. Podporovány jsou verze `DSC57`
a `LWS5_1B`. Při otevřené kartě se z motoru čtou jen otáčky. Záznam spuštěný na této kartě obsahuje hodnoty podvozku.

### Topení

Karta *Topení* zobrazuje živá data jednotky klimatizace ve verzi `IHKA39_5` a jen čte. Skutečná teplota výměníku má při topení
a zahřátém motoru sledovat požadovanou. Chyby jednotky pocházejí z posledního čtení celého vozu. Karta byla zatím vyzkoušena jen v simulátoru,
na voze otestována není.

### Rozbor jízdy

Karta *Rozbor jízdy* vyhodnotí zvolený záznam a s vozem nekomunikuje. Výsledek je vodítko, kde hledat, ne potvrzená závada.

1. Záznam spustit na kartě *Topení*. Obsahuje i podávací tlak a plyn, pro oba rozbory tak stačí jeden.
2. Na zahřátém motoru několikrát jet alespoň 10 sekund nad 2 200 ot/min, mezi tím klidněji. Ventilátor a nastavenou teplotu neměnit.
3. Pro podávací tlak má záznam obsahovat i volnoběh, jízdu bez plynu a plný plyn nad 2 500 ot/min.

Pokud jsou data neúplná nebo si odporují, aplikace uvede, že příčinu nelze určit.

### Mazání chyb

Mazání je dostupné po načtení celého vozu. Zahrnuje označené jednotky, bez označení všechny podporované jednotky s uloženou
chybou. Podmínkou je zapnuté zapalování a vypnutý motor. Původní stav se ukládá do `logs/cleared/`.

### Test komponent

Karta *Test* obsahuje součásti, které nelze vyzkoušet běžným ovladačem, vyhřívání zadního skla, tři čerpadla ostřikovačů
odemknutí zadních dveří a jejich okna u Touringu a vnější světla. Světla se rozsvěcují po jednom a aplikace zobrazuje název
právě rozsvíceného, přepínač světel musí být vypnutý. Podmínkou je zapnuté zapalování a vypnutý motor. Každý test se po krátké době sám ukončí, lze jej také zastavit. Výsledek se označí tlačítkem
*Funguje* nebo *Nefunguje*. Pokud jednotka nepotvrdí konec testu, aplikace vyzve k vypnutí a zapnutí zapalování.

### Porovnání čtení

Na kartě *Chyby* lze porovnat dvě uložená čtení celého vozu, například před jízdou a po ní. Jednotky, které se v některém
z nich nepodařilo přečíst, se uvádějí zvlášť.

### Diagnostický protokol

Tlačítko *Protokol* na kartě *Chyby* vytvoří přehled posledního čtení celého vozu a otevře ho v nové záložce prohlížeče.
Protokol obsahuje souhrn, chyby podle jednotek s verzemi jednotek, výsledek mazání, pokud čtení následovalo po mazání,
a změny oproti dřívějšímu čtení. Dřívějším čtením je čtení zvolené v porovnání, jinak čtení předchozí. Výsledky testu
komponent ze stejného dne se přidávají také. Protokol se ukládá do `logs/reports/` a do PDF se převede tiskem z prohlížeče.

### Uložené soubory

| Složka | Obsah |
|---|---|
| `logs/recordings/` | živá data ve formátu CSV, ukládají se po stisku tlačítka *Nahrávat* |
| `logs/scans/` | čtení celého vozu |
| `logs/cleared/` | stav jednotek před mazáním chyb a výsledek mazání |
| `logs/tests/` | výsledky testu komponent |
| `logs/reports/` | diagnostické protokoly |
| `logs/comm/` | průběh komunikace při čtení a mazání chyb a při testu komponent |

Data ze simulátoru se ukládají odděleně do `logs/recordings/simulator/`.

### Řešení potíží

Při neúspěšném spojení rozhraní zobrazí pravděpodobnou příčinu: odpojený kabel, obsazený port, chybějící oprávnění, chybějící
spojení s vozem nebo vypnuté zapalování. Průběh komunikace za posledních několik minut lze stáhnout na kartě *Záznamy*.

### Příkazová řádka

| Příkaz | Popis |
|---|---|
| `uv run e39diag ports` | seznam sériových portů |
| `uv run e39diag probe` | ověření komunikace s řídicí jednotkou motoru |
| `uv run e39diag live --csv` | živá data se záznamem do CSV |
| `uv run e39diag faults` | chybové kódy motoru |
| `uv run e39diag faults --all` | chybové kódy celého vozu |

Jazyk výstupu příkazů `live` a `faults` určuje přepínač `--lang cs` nebo `--lang en`.

## Stav testování

Aplikace dekóduje odpovědi vlastním kódem. Jeho výsledky se shodují s programy BMW nad přibližně 76 000 odpověďmi včetně
uložených odpovědí vozu. Na voze byl vyzkoušen 27. 12. 2026 při vypnutém motoru, včetně čtení a mazání chyb a živých dat.
S běžícím motorem byla živá data ověřena jen s předchozí verzí, která odpovědi dekódovala pomocí souborů BMW.

| Oblast | Stav |
|---|---|
| Čtení chyb motoru | ověřeno na voze, kódy odpovídají INPA |
| Čtení chyb celého vozu | ověřeno na voze, 10 komunikujících jednotek |
| Živá data s běžícím motorem | ověřeno na voze |
| Korekce po válcích | ověřeno na voze |
| Živá data podvozku | ověřeno na voze při vypnutém motoru, srovnání s INPA neověřeno |
| Topení | ověřeno v simulátoru, na voze neověřeno |
| Rozbor jízdy | podávací tlak ověřen na záznamu jízdy, topení jen v simulátoru |
| Zdraví motoru a průběh ohřevu | ověřeno na voze při jízdě (macOS), tlak v railu při startu se nepodařilo zachytit |
| Záznam do CSV | ověřeno na voze |
| Mazání chyb | ověřeno na voze, 7 jednotek, příkazy odpovídají EDIABAS |
| Test komponent | ověřeno na voze; displej klimatizace nereaguje, vyhřívání zadního skla neověřeno |
| Srovnání živých dat s INPA | neověřeno |
| Záznam za jízdy | ověřeno na voze, 61 minut bez výpadku delšího než 2 s (macOS) |
| macOS | ověřeno na voze: spojení, čtení chyb všech jednotek, živá data i při jízdě, záznam, mazání chyb, test komponent, karta Podvozek při vypnutém motoru (Apple Silicon) |
| Linux | na voze neověřeno, jen automatické testy |

Testy na voze proběhly v systému Windows 11, základní funkce také v macOS.

## Známá omezení

- Živá data jsou podporována pouze pro řídicí jednotku DDE 4.0 motoru M57 (varianta `DDE40KW0`). Jinou jednotku aplikace rozpozná
  a živá data ani mazání nepovolí.
- Živá data podvozku jsou podporována pouze pro verze jednotek z referenčního vozu (`DSC57`, `LWS5_1B`), topení pro `IHKA39_5`.
- Mazání chyb je povoleno pouze pro ověřené verze jednotek, tedy verze z referenčního vozu.
- Mazání chyb airbagu není podporováno.
- Obnovovací frekvence živých dat je přibližně 3 Hz. Nárůst tlaku v railu při rychlém startu proto nemusí být zachycen.
- Při čtení celého vozu se některé dotazy na lince poškodí. Aplikace je opakuje, příčina zatím není známa.
- Chyby se čtou z verzí jednotek referenčního vozu: `DDE40KW0`, `DSC57`, `MRS4`, `KOMBI39C`, `LCM_III`, `EWS3`, `ZKE3`, `IHKA39_5`,
  `LWS5_1B` a `MFL2`. Jinou verzi aplikace označí za nepodporovanou.
- Test komponent je povolen pouze pro verze jednotek z referenčního vozu (`KOMBI39C`, `IHKA39_5`, `ZKE3`, `LCM_III`).
- Test displeje klimatizace na voze nereaguje, i když jednotka příkazy potvrzuje.
- Kódování a programování jednotek není podporováno.

## Vývoj

Aplikace je napsána v jazyce Python s využitím knihoven FastAPI a pyserial, rozhraní v JavaScriptu bez frameworku.

```bash
uv run pytest
```

| Modul | Účel |
|---|---|
| `transport.py` | sériová komunikace |
| `kwp.py`, `ds2.py` | protokoly KWP2000\* a DS2 |
| `dde.py`, `modules.py` | řídicí jednotka motoru, ostatní řídicí jednotky |
| `decode.py`, `data/` | význam odpovědí, texty veličin a chyb |
| `session.py`, `web.py`, `static/` | správa spojení, API a webové rozhraní |
| `components.py` | test komponent |
| `chassis.py` | živá data DSC, snímače natočení volantu a topení |
| `health.py` | zdraví motoru, vyhodnocení živých dat a záznamů |
| `drive.py` | rozbor jízdy: topení a podávací tlak paliva |
| `compare.py` | porovnání dvou čtení vozu |
| `awake.py` | ochrana proti uspání počítače při běhu aplikace |
| `report.py` | diagnostický protokol |
| `sim.py` | simulátor vozu |

Nástroj `tools/compare_bmw.py` porovnává dekódování s programy BMW. Slouží jen k vývoji a potřebuje soubory z instalace EDIABAS.
Referencí pro chování instrukcí v těchto souborech byl projekt [EdiabasLib](https://github.com/uholeschak/ediabaslib).

Protokoly, časování a bezpečnostní pravidla popisují [technické poznámky](docs/TECHNIKA.md).

## Licence a upozornění

Projekt je šířen pod licencí [GPL-3.0](LICENSE).

Software je poskytován bez záruky. Mazání chyb mění obsah paměti řídicích jednotek. Aplikaci nesmí za jízdy obsluhovat řidič.

Projekt není spojen se společností BMW AG. BMW, INPA a EDIABAS jsou označení příslušných vlastníků.
