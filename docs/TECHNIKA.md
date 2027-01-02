# Technické poznámky

Zjištění z vozu a pravidla, na kterých aplikace stojí. Přehled funkcí obsahuje [README](../README.cs.md), použití popisuje [návod](NAVOD.md).

## Komunikace

| Oblast | Řídicí jednotka motoru | Ostatní jednotky |
|---|---|---|
| Protokol | KWP2000\* | DS2 |
| Linka | 9600 Bd, 8E1, bez inicializace | 9600 Bd, 8E1 |
| Rámec | `B8 cíl zdroj délka data XOR` | `adresa délka data XOR` |
| Čtení chyb | `18 00 00 00`, detail `17 <kód>` | `04 <blok>` |
| Mazání chyb | `14 00 00` | `05`, světla `05 <blok>` |
| Test komponent | nepoužívá se | `30`, `0C`, `07`, udržení `9E`, konec `9F` |

- Jednotka motoru vyžaduje pauzu mezi bajty dotazu, ověřená hodnota je 5 ms. Mezi dotazy se dodržuje pauza 30 ms.
- Živá data se čtou službou `2C 10` s adresami veličin, nejvýše 7 veličin v jednom dotazu.
- Korekce po válcích jsou dostupné po spuštění testu `31 40 00`, test ukončuje `32 40 00`.
- Jednotka podporuje také KWP2000 rychlostí 10 400 Bd a BMW-FAST rychlostí 115 200 Bd. Tyto režimy se zatím nepoužívají.

## Definice jednotek

- Význam odpovědí všech jednotek určuje `decode.py`: verze jednotky, uložené chyby a živá data podvozku a topení.
- Veličiny motoru, čísla chyb a texty jsou v `e39diag/data/`. Texty jsou napsané vlastními slovy.
- Podporovány jsou verze jednotek testovaného vozu. Jiná verze se označí za nepodporovanou, význam se neodhaduje.
- Interpret programů BMW (`tools/best2.py`) slouží jen srovnávacímu nástroji. Soubory BMW nejsou součástí repozitáře, pro vývoj
  se ukládají do `data/private/`.

## Bezpečnostní opatření

- Každý dotaz při čtení ostatních jednotek se kontroluje proti seznamu povolených čtecích služeb.
- Mazání používá pevný seznam příkazů, ověřený proti EDIABAS v simulačním režimu.
- Před mazáním se jednotky načtou a jejich stav uloží. Jednotka, kterou nelze načíst, se nemaže.
- Verze jednotky motoru se určuje z odpovědi na `1A 80`. Podporován je hardware 53 s diagnostickým indexem 03 až 05 a 10 až 16,
  který EDIABAS přiřazuje variantě `DDE40KW0`. Pro jiné jednotky jsou živá data i mazání zablokovány.
- Mazání je povoleno pouze pro verze jednotek, u kterých byl příkaz ověřen.
- Mazání při běžícím motoru aplikace odmítne. Chyby airbagu se nemažou a přihlášení k airbagu se neodesílá.

## Časování a chování jednotek

- Snímač natočení volantu nepřijal dotaz odeslaný do 5 ms po odpovědi motoru. Před dotazem se čeká alespoň 30 ms.
- Snímač čtení odmítal (`B0`) přibližně od 6 s po identifikaci, ta se proto posílá před každým čtením.
- DSC po 200 s bez dotazů neodpovídala. Po přestávce se znovu identifikuje.
- Motor zmešká dotaz odeslaný hned po odpovědi DSC s otáčkami kol. Dotaz se opakuje, čtení se tím zpomalí asi o 0,4 s.
- Spínač brzdového pedálu hlásí 1 při uvolněném pedálu, aplikace jeho stav obrací.
- Při čtení celého vozu bývá chybný první bajt dotazu nebo chybí odpověď. Opakování to řeší, příčina není známa.
- Odeslání dotazu na 7 veličin trvá asi 115 ms, samotný přenos asi 24 ms. Rozdíl tvoří hlavně pauzy mezi bajty.

## Uložené chyby v odpovědích

- `KOMBI39C` posílá nejvýše pět chyb v jedné odpovědi.
- `MRS4` po jedné, od poslední k první. `IHKA39_5` po dvou, dotaz obsahuje pořadí první z nich. `LCM_III` ve čtyřech blocích.
- `ZKE3` bez úvodního počtu, ten se zjišťuje předem samostatným dotazem. Ostatní jednotky DS2 posílají počet a všechny chyby.

## Živá data podvozku a topení

| Jednotka | Dotaz | Obsah |
|---|---|---|
| `DSC57` (`56`) | `0B 00` | otáčky kol |
| | `0B 01` | úhel volantu, stáčivá rychlost, příčné zrychlení, tlak brzd, napětí |
| | `0B 02` | spínače a ventily |
| `LWS5_1B` (`57`) | `1B 01` | úhel ze snímače |
| `IHKA39_5` (`5B`) | `0B 01` | teploty, ventilátor, snímače |
| | `0B 02` | požadované teploty a výpočet regulace |
| | `0B 04` | ventily topení, čerpadlo, vyhřívání |
| | `0B 06` | poloha klapek |

## Pravidla testu komponent

- Povoleny jsou pouze příkazy z pevného seznamu pro konkrétní verzi jednotky, verze se ověřuje před každým testem.
- Test lze spustit jen při stojícím motoru. Spuštění se neodkládá: pokud aplikace právě čte vůz, test odmítne.
- Každá položka se po krátké době vypne. Konec testu, zastavení i chyba vracejí řízení jednotce (`9F`).
- Výstup okna zadních dveří slouží u jiných vozů k povolení startéru (`ANLE`). Před odemknutím dveří i okna se proto čte
  kódování (`08 00`) a test se spustí jen u E39 s funkcí zadních dveří Touringu. Povel k odemknutí se neopakuje.
- Startér, imobilizér, airbag, brzdový systém a boční okna jsou z testu vyloučeny.

## Vyhodnocení zdraví motoru

- Meze pocházejí z návodu *M57 Fehlersuche* 3.09 (U. Sendrowski), nikoli od BMW.
- Prahy podmínek jsou vlastní volba, nikoli údaj z návodu: volnoběh 600 až 950 ot/min bez plynu a stojící vůz, zahřátý motor
  od 70 °C, plný plyn od 95 % s požadavkem alespoň 1300 bar, plnicí tlak od 1700 ot/min a 40 % plynu při požadavku ustáleném
  po dobu 1,5 s. Údaj „přibližně 1350 bar“ se posuzuje jako 1250 až 1450 bar.
- Posuzuje se medián. U válců rozhoduje válec s největší odchylkou, u plnicího tlaku nejhorší ustálený úsek, u startu nejvyšší
  tlak při otáčení startérem. Nízký tlak se za závadu označí, až když startování trvá alespoň 2 s.
- Ustálená teplota chladicí kapaliny pod 85 °C se označí jako možná závada termostatu. Posuzuje se medián za alespoň 5 minut
  po ustálení, z toho alespoň třetinu času v pohybu.
- Názvy veličin karty *Zdraví motoru* se nesmí měnit, podle nich se čtou starší záznamy jízd.

## Rozbor jízdy

- Všechny meze jsou vlastní volba a jsou na začátku částí v `drive.py`. Část o topení byla vyzkoušena v simulátoru a na jednom záznamu jízdy.
- Topení se posuzuje v úsecích nad 2 200 ot/min delších než 10 s, protože každá hodnota topení se čte asi jednou za 2,5 s.
  Výsledek vyžaduje alespoň dva shodné úseky.
- Za ztrátu tepla se považuje pokles výměníku alespoň o 8 °C, který se po poklesu otáček alespoň z poloviny vrátí.
- Napětí vodní ventil zavírá, bez napětí je otevřený. Při plném požadavku jsou oba bez napětí.
- Když výměník vychladne sám, jednotka ventil otevře. Příčinou je proto jen ventil, který se zavřel nebo zůstal zavřený.
- Výstup regulace sleduje požadovanou teplotu výměníku, ne skutečnou. Když výměník vychladne, stoupnout nemusí.
- Teplota chladicí kapaliny z klimatizace se porovnává s teplotou z motoru. Rozdíl nad 15 °C znamená, že datům nelze věřit.
