# Návod k použití

[English](GUIDE.md) · [Zpět na README](../README.cs.md)

## Korekce po válcích

Řídicí jednotka korekce poskytuje až po spuštění testu tlačítkem na kartě *Válce*. Test nemění uložená data a ukončí se
tlačítkem nebo zavřením aplikace.

## Zdraví motoru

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

## Podvozek

Karta *Podvozek* zobrazuje živá data jednotky DSC a snímače natočení volantu. Podporovány jsou verze `DSC57`
a `LWS5_1B`. Při otevřené kartě se z motoru čtou jen otáčky. Záznam spuštěný na této kartě obsahuje hodnoty podvozku.

## Topení

Karta *Topení* zobrazuje živá data jednotky klimatizace ve verzi `IHKA39_5` a jen čte. Skutečná teplota výměníku má při topení
a zahřátém motoru sledovat požadovanou. Chyby jednotky pocházejí z posledního čtení celého vozu. Hodnoty zatím nebyly porovnány
se skutečným stavem.

## Rozbor jízdy

Karta *Rozbor jízdy* vyhodnotí zvolený záznam a s vozem nekomunikuje. Výsledek je vodítko, kde hledat, ne potvrzená závada.

1. Záznam spustit na kartě *Topení*. Obsahuje i podávací tlak a plyn, pro oba rozbory tak stačí jeden.
2. Na zahřátém motoru několikrát jet alespoň 10 sekund nad 2 200 ot/min, mezi tím klidněji. Ventilátor a nastavenou teplotu neměnit.
3. Pro podávací tlak má záznam obsahovat i volnoběh, jízdu bez plynu a plný plyn nad 2 500 ot/min.

Pokud jsou data neúplná nebo si odporují, aplikace uvede, že příčinu nelze určit.

## Mazání chyb

Mazání je dostupné po načtení celého vozu. Zahrnuje označené jednotky, bez označení všechny podporované jednotky s uloženou
chybou. Podmínkou je zapnuté zapalování a vypnutý motor. Původní stav se ukládá do `logs/cleared/`.

## Test komponent

Karta *Test* obsahuje součásti, které nelze vyzkoušet běžným ovladačem, vyhřívání zadního skla, tři čerpadla ostřikovačů,
odemknutí zadních dveří a jejich okna u Touringu a vnější světla. Světla se rozsvěcují po jednom a aplikace zobrazuje název
právě rozsvíceného, přepínač světel musí být vypnutý. Podmínkou je zapnuté zapalování a vypnutý motor. Každý test se po krátké
době sám ukončí, lze jej také zastavit. Výsledek se označí tlačítkem
*Funguje* nebo *Nefunguje*. Pokud jednotka nepotvrdí konec testu, aplikace vyzve k vypnutí a zapnutí zapalování.

## Porovnání čtení

Na kartě *Chyby* lze porovnat dvě uložená čtení celého vozu, například před jízdou a po ní. Jednotky, které se v některém
z nich nepodařilo přečíst, se uvádějí zvlášť.

## Diagnostický protokol

Tlačítko *Protokol* na kartě *Chyby* vytvoří přehled posledního čtení celého vozu a otevře ho v nové záložce prohlížeče.
Protokol obsahuje souhrn, chyby podle jednotek s verzemi jednotek, výsledek mazání, pokud čtení následovalo po mazání,
a změny oproti dřívějšímu čtení. Dřívějším čtením je čtení zvolené v porovnání, jinak čtení předchozí. Výsledky testu
komponent ze stejného dne se přidávají také. Protokol se ukládá do `logs/reports/` a do PDF se převede tiskem z prohlížeče.

## Uložené soubory

| Složka | Obsah |
|---|---|
| `logs/recordings/` | živá data ve formátu CSV, ukládají se po stisku tlačítka *Nahrávat* |
| `logs/scans/` | čtení celého vozu |
| `logs/cleared/` | stav jednotek před mazáním chyb a výsledek mazání |
| `logs/tests/` | výsledky testu komponent |
| `logs/reports/` | diagnostické protokoly |
| `logs/comm/` | průběh komunikace při čtení a mazání chyb a při testu komponent |

Data ze simulátoru se ukládají odděleně do `logs/recordings/simulator/`.

## Řešení potíží

Při neúspěšném spojení rozhraní zobrazí pravděpodobnou příčinu: odpojený kabel, obsazený port, chybějící oprávnění, chybějící
spojení s vozem nebo vypnuté zapalování. Průběh komunikace za posledních několik minut lze stáhnout na kartě *Záznamy*.

## Příkazová řádka

| Příkaz | Popis |
|---|---|
| `uv run e39diag ports` | seznam sériových portů |
| `uv run e39diag probe` | ověření komunikace s řídicí jednotkou motoru |
| `uv run e39diag live --csv` | živá data se záznamem do CSV |
| `uv run e39diag faults` | chybové kódy motoru |
| `uv run e39diag faults --all` | chybové kódy celého vozu |

Jazyk výstupu příkazů `live` a `faults` určuje přepínač `--lang cs` nebo `--lang en`.

## Simulátor

Příkaz `uv run e39diag app --sim` nepotřebuje kabel. Přepínač `--fault flow`, `--fault control` nebo `--fault flaps` simuluje jízdu
se závadou topení pro vyzkoušení rozboru jízdy.
