# e39diag

[English](README.md)

Diagnostický nástroj pro **BMW E39 530d** s motorem M57. Přes kabel K+DCAN čte živá data a chybové kódy celého vozu a zobrazuje je
ve webovém rozhraní, v češtině a angličtině. Nepotřebuje žádný program ani soubor BMW.

**Vyvíjeno a testováno na BMW E39 530d Touring, 142 kW, manuální převodovka.**

![Živá data motoru](docs/engine.png)

## Ve zkratce

| | |
|---|---|
| Vůz | BMW E39 530d, motor M57, řídicí jednotka DDE 4.0 ([podporované verze](#známá-omezení)) |
| Systém | Windows, macOS, Linux |
| Co je potřeba | kabel K+DCAN s čipem FTDI a přepínačem pinů 7 a 8, program [uv](https://docs.astral.sh/uv/) |
| Bez vozu | vestavěný simulátor |
| Jazyky | angličtina, čeština se přepíná tlačítkem vpravo nahoře |
| Data | zůstávají v počítači, nikam se neodesílají |
| Cena | zdarma, otevřený kód ([GPL-3.0](LICENSE)) |
| Stav | funguje na uvedeném voze, na jiných nebyl vyzkoušen ([podrobnosti](#co-je-ověřeno)) |

## Obsah

[Funkce](#funkce) · [Instalace](#instalace) · [Rychlý start](#rychlý-start) · [Co je ověřeno](#co-je-ověřeno) ·
[Známá omezení](#známá-omezení) · [Nahlášení problému](#nahlášení-problému) · [Vývoj](#vývoj) · [Licence](#licence-a-upozornění)

Další: [návod k použití](docs/NAVOD.md) · [technické poznámky](docs/TECHNIKA.md)

## Funkce

- **Živá data:** přibližně 160 měřených veličin, grafy skutečných a požadovaných hodnot plnicího tlaku, tlaku v railu
  a hmotnosti nasávaného vzduchu.
- **Korekce vstřikovaného množství** pro jednotlivé válce.
- **Zdraví motoru:** porovnání tlaků a korekcí vstřiku s orientačními mezemi, z živých dat i ze záznamu jízdy,
  průběh ohřevu motoru a kontrola termostatu.
- **Živá data podvozku:** úhel natočení volantu z DSC i ze snímače, otáčky kol, stáčivá rychlost, příčné zrychlení, tlak brzd
  a stav spínačů.
- **Topení:** teploty výměníků a interiéru, vodní ventily, přídavné čerpadlo, poloha klapek a chyby jednotky klimatizace.
- **Rozbor jízdy:** ze záznamu vyhodnotí topení a podávací tlak paliva a napoví, kde hledat příčinu.
- **Čtení chyb celého vozu:** 22 adres řídicích jednotek včetně motoru, ABS/DSC, airbagu, klimatizace a karosářské elektroniky.
  Součástí výpisu je stav závady, četnost a uložené provozní podmínky, pokud je jednotka poskytuje.
- **Mazání chyb** ve zvolených jednotkách s potvrzením, zálohou původního stavu a kontrolním čtením.
- **Test komponent:** přístroje, gong, displej a klapky klimatizace, vyhřívání zadního skla, ostřikovače,
  otevření zadních dveří a jejich okna u Touringu, vnější světla postupně po jednom.
- **Porovnání dvou čtení** celého vozu: nové, zmizelé a trvající závady.
- **Diagnostický protokol:** přehled čtení vozu ve formátu HTML k tisku nebo uložení do PDF.
- **Záznam dat** do formátu CSV a jejich prohlížení v aplikaci.
- **Simulátor vozu** pro vývoj a testování.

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

Aplikace dekóduje odpovědi vlastním kódem. Jeho výsledky se shodují s programy BMW nad přibližně 76 000 odpověďmi. Na voze byl tento
kód vyzkoušen při vypnutém motoru. S běžícím motorem byla živá data ověřena s dřívější verzí, která odpovědi dekódovala pomocí
souborů BMW.

| Oblast | Stav |
|---|---|
| Chyby motoru | ověřeno, kódy odpovídají INPA |
| Chyby celého vozu | ověřeno, odpovědělo 10 jednotek |
| Mazání chyb | ověřeno v 7 jednotkách |
| Živá data motoru a záznam | ověřeno i za jízdy, s INPA neporovnáno |
| Korekce po válcích | ověřeno |
| Zdraví motoru a průběh ohřevu | ověřeno kromě tlaku v railu při startu |
| Podvozek | ověřeno při vypnutém motoru |
| Topení | hodnoty nebyly porovnány se skutečným stavem |
| Rozbor jízdy | podávací tlak ověřen na záznamu jízdy, topení jen v simulátoru |
| Test komponent | ověřeno; displej klimatizace nereaguje, vyhřívání zadního skla nevyzkoušeno |
| Windows 11, macOS | ověřeno |
| Linux | na voze neověřeno, jen automatické testy |

## Známá omezení

- Živá data jsou podporována pouze pro řídicí jednotku DDE 4.0 motoru M57 (varianta `DDE40KW0`). Jinou jednotku aplikace rozpozná
  a živá data ani mazání nepovolí.
- Živá data podvozku jsou podporována pouze pro verze jednotek z testovaného vozu (`DSC57`, `LWS5_1B`), topení pro `IHKA39_5`.
- Mazání chyb je povoleno pouze pro ověřené verze jednotek, tedy verze z testovaného vozu.
- Mazání chyb airbagu není podporováno.
- Obnovovací frekvence živých dat je přibližně 3 Hz. Nárůst tlaku v railu při rychlém startu proto nemusí být zachycen.
- Při čtení celého vozu se některé dotazy na lince poškodí. Aplikace je opakuje, příčina zatím není známa.
- Chyby se čtou z verzí jednotek testovaného vozu: `DDE40KW0`, `DSC57`, `MRS4`, `KOMBI39C`, `LCM_III`, `EWS3`, `ZKE3`, `IHKA39_5`,
  `LWS5_1B` a `MFL2`. Jinou verzi aplikace označí za nepodporovanou.
- Test komponent je povolen pouze pro verze jednotek z testovaného vozu (`KOMBI39C`, `IHKA39_5`, `ZKE3`, `LCM_III`).
- Test displeje klimatizace na voze nereaguje, i když jednotka příkazy potvrzuje.
- Kódování a programování jednotek není podporováno.

## Nahlášení problému

Na GitHubu založit [issue](https://github.com/TyrKysS/e39diag/issues/new/choose) a vyplnit krátký formulář, česky nebo anglicky.
Vítané jsou i výsledky z jiného E39 530d, také když vše funguje. Projekt vzniká ve volném čase, odpověď proto může chvíli trvat.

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

## Licence a upozornění

Projekt je šířen pod licencí [GPL-3.0](LICENSE).

Software je poskytován bez záruky. Mazání chyb mění obsah paměti řídicích jednotek. Aplikaci nesmí za jízdy obsluhovat řidič.

Projekt není spojen se společností BMW AG. BMW, INPA a EDIABAS jsou označení příslušných vlastníků.
