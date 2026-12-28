# e39diag

[English](README.md)

Diagnostický nástroj pro **BMW E39 530d** s motorem M57. Přes kabel K+DCAN čte živá data a chybové kódy celého vozu a zobrazuje je
ve webovém rozhraní, v češtině a angličtině.

**Vyvíjeno a testováno na BMW E39 530d Touring, 142 kW, manuální převodovka.**

![Živá data motoru](docs/engine.png)

## Ve zkratce

| | |
|---|---|
| Vůz | BMW E39 530d, motor M57, řídicí jednotka DDE 4.0 ([podporované verze](#známá-omezení)) |
| Systém | Windows, macOS, Linux |
| Co je potřeba | kabel K+DCAN s čipem FTDI a přepínačem pinů 7 a 8, program [uv](https://docs.astral.sh/uv/) |
| Bez vozu | vestavěný simulátor |
| Jazyky | angličtina a čeština, podle jazyka počítače nebo tlačítkem |
| Data | zůstávají v počítači, nikam se neodesílají |
| Cena | zdarma, otevřený kód ([GPL-3.0](LICENSE)) |
| Stav | funguje na uvedeném voze, na jiných nebyl vyzkoušen ([podrobnosti](#co-je-ověřeno)) |

## Obsah

[Funkce](#funkce) · [Instalace](#instalace) · [Rychlý start](#rychlý-start) · [Co je ověřeno](#co-je-ověřeno) ·
[Známá omezení](#známá-omezení) · [Nahlášení problému](#nahlášení-problému) · [Vývoj](#vývoj) · [Licence](#licence-a-upozornění)

Další: [návod k použití](docs/NAVOD.md) · [technické poznámky](docs/TECHNIKA.md)

## Funkce

- **Živá data:** přibližně 160 hodnot motoru, grafy skutečného a požadovaného plnicího tlaku, tlaku v railu a hmotnosti vzduchu.
- **Korekce vstřiku** pro jednotlivé válce.
- **Zdraví motoru:** porovnání tlaků a korekcí s orientačními mezemi, z živých dat nebo ze záznamu jízdy, průběh ohřevu motoru
  a kontrola termostatu.
- **Podvozek:** úhel natočení volantu z DSC i ze snímače, otáčky kol, stáčivá rychlost, příčné zrychlení, tlak brzd a spínače.
- **Topení:** teploty výměníků a interiéru, vodní ventily, přídavné čerpadlo, poloha klapek.
- **Rozbor jízdy:** ze záznamu vyhodnotí topení a podávací tlak paliva a napoví, kde hledat příčinu.
- **Chyby celého vozu:** motor, ABS/DSC, airbag, přístrojový štít, světla, imobilizér, karosérie, klimatizace, snímač natočení
  volantu a tlačítka na volantu, včetně stavu, četnosti a uložených podmínek, pokud je jednotka poskytuje.
- **Mazání chyb** ve zvolených jednotkách s potvrzením, zálohou původního stavu a kontrolním čtením.
- **Test komponent:** přístroje, gong, displej a klapky klimatizace, vyhřívání zadního skla, ostřikovače, zadní dveře a jejich okno
  u Touringu, vnější světla po jednom.
- **Porovnání dvou čtení** vozu a **protokol** ve formátu HTML k tisku nebo uložení do PDF.
- **Záznam** do CSV s prohlížením v aplikaci.
- **Simulátor** vozu, vše lze vyzkoušet bez kabelu.

| Chybové kódy | Topení |
|---|---|
| ![Chybové kódy](docs/faults.png) | ![Topení](docs/heating.png) |
| **Podvozek** | **Zdraví motoru** |
| ![Podvozek](docs/chassis.png) | ![Zdraví motoru](docs/health.png) |
| **Korekce vstřiku** | **Test komponent** |
| ![Korekce vstřiku po válcích](docs/cylinders.png) | ![Test komponent](docs/components.png) |

Všechny obrázky pocházejí ze simulátoru, hodnoty jsou smyšlené.

## Instalace

| Systém | Instalace uv |
|---|---|
| Windows | `winget install astral-sh.uv` |
| macOS | `brew install uv` |
| Linux | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |

```bash
git clone https://github.com/TyrKysS/e39diag.git
cd e39diag
uv run e39diag app --sim    # vyzkoušení se simulátorem
```

Windows vyžaduje ovladač FTDI, v macOS a Linuxu je součástí systému. V Linuxu musí mít uživatel přístup k sériovému portu,
v distribucích Debian a Ubuntu členstvím ve skupině `dialout`.

## Rychlý start

1. Přepínač kabelu nastavit na propojené piny 7 a 8 a kabel připojit k vozu a počítači.
2. Zapnout zapalování a ukončit ostatní programy, které kabel používají.
3. Spustit aplikaci příkazem `uv run e39diag app`. V macOS ji spustí také soubor `E39 Diag.command`.

Stránka se otevře na adrese `http://127.0.0.1:8039`. Při neúspěšném spojení zobrazí pravděpodobnou příčinu.
Jednotlivé karty, uložené soubory a příkazovou řádku popisuje [návod k použití](docs/NAVOD.md).

## Co je ověřeno

| Oblast | Stav |
|---|---|
| Chyby motoru | ověřeno, kódy odpovídají INPA |
| Chyby celého vozu | ověřeno, odpovědělo 10 jednotek |
| Mazání chyb | ověřeno v 7 jednotkách |
| Živá data motoru a záznam | ověřeno i za jízdy |
| Korekce po válcích | ověřeno |
| Zdraví motoru a průběh ohřevu | ověřeno kromě tlaku v railu při startu |
| Podvozek | ověřeno při vypnutém motoru |
| Topení | hodnoty nebyly porovnány se skutečným stavem |
| Rozbor jízdy | podávací tlak ověřen na záznamu jízdy, topení jen v simulátoru |
| Test komponent | ověřeno; displej klimatizace nereaguje, vyhřívání zadního skla nevyzkoušeno |
| Windows 11, macOS | ověřeno |
| Linux | na voze neověřeno, jen automatické testy |

## Známá omezení

- Podporované verze: motor `DDE40KW0`, `DSC57`, airbag `MRS4`, přístrojový štít `KOMBI39C`, světla `LCM_III`, `EWS3`, karosérie `ZKE3`,
  klimatizace `IHKA39_5`, snímač natočení volantu `LWS5_1B`, tlačítka na volantu `MFL2`. Ostatní jednotky aplikace označí
  za nepodporované.
- Chyby airbagu lze číst, ale ne mazat.
- Živá data se obnovují přibližně třikrát za sekundu.
- Při čtení celého vozu se některé dotazy na lince poškodí. Aplikace je opakuje, příčina zatím není známa.
- Test displeje klimatizace na voze nereaguje, i když jednotka příkazy potvrzuje.
- Kódování a programování jednotek není podporováno.

## Nahlášení problému

Na GitHubu založit [issue](https://github.com/TyrKysS/e39diag/issues/new/choose) a vyplnit krátký formulář, česky nebo anglicky.
Vítané jsou i výsledky z jiného E39 530d, také když vše funguje. Projekt vzniká ve volném čase, odpověď proto může chvíli trvat.

## Vývoj

Python s knihovnami FastAPI a pyserial, JavaScript bez frameworku.

```bash
uv run pytest
```

| Modul | Účel |
|---|---|
| `transport.py`, `kwp.py`, `ds2.py` | sériová linka, protokoly KWP2000\* a DS2 |
| `dde.py`, `modules.py` | řídicí jednotka motoru, ostatní jednotky |
| `decode.py`, `data/` | význam odpovědí, texty hodnot a chyb |
| `chassis.py`, `components.py` | živá data podvozku a topení, test komponent |
| `health.py`, `drive.py` | zdraví motoru, rozbor jízdy |
| `compare.py`, `report.py` | porovnání dvou čtení, protokol |
| `session.py`, `web.py`, `static/` | spojení, API a webová stránka |
| `language.py`, `awake.py` | jazyk počítače, ochrana proti uspání |
| `sim.py` | simulátor |

Nástroj `tools/compare_bmw.py` porovnává dekódování s programy BMW. Slouží jen k vývoji, potřebuje soubory z instalace EDIABAS
a aplikace ho nepoužívá. Projekt neobsahuje soubory ani texty BMW; chování instrukcí v těchto souborech bylo ověřeno proti projektu
[EdiabasLib](https://github.com/uholeschak/ediabaslib).

## Licence a upozornění

[GPL-3.0](LICENSE). Software je poskytován bez záruky. Mazání chyb mění obsah paměti řídicích jednotek. Aplikaci nesmí za jízdy
obsluhovat řidič.

Projekt není spojen se společností BMW AG. BMW, INPA a EDIABAS patří jejich vlastníkům.
