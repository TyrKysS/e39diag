# Plán vývoje

Dokument popisuje technické řešení, dokončené etapy a plánované iterace. Přehled funkcí a návod k použití obsahuje [README](README.md).

## Cíl

Diagnostický nástroj pro BMW E39 530d s motorem M57, nezávislý na programu INPA a systému Windows. Rozsah tvoří čtení živých dat,
čtení a mazání chybových kódů, test vybraných komponent a servisní kalibrace, například snímače natočení volantu.
Kódování a programování jednotek součástí projektu nejsou.

Aplikace vzniká především pro potřeby autora a zveřejní se jako úzce zaměřený nástroj pro E39 530d. Její předností má být
ověření na skutečném voze a vyhodnocení naměřených hodnot, nikoli počet podporovaných vozů.

## Architektura

```
┌──────────────────────────────────────────────┐
│ Webové rozhraní (JavaScript)                 │
├──────────────────────────────────────────────┤
│ API a správa spojení (FastAPI)               │  web.py, session.py
├───────────────────────┬──────────────────────┤
│ Řídicí jednotka motoru│ Ostatní jednotky     │  dde.py | modules.py, decode.py
├───────────────────────┼──────────────────────┤
│ KWP2000*              │ DS2                  │  kwp.py | ds2.py
├───────────────────────┴──────────────────────┤
│ Sériová linka            │ Simulátor vozu    │  transport.py | sim.py
└──────────────────────────────────────────────┘
```

Aplikace běží přímo v operačním systému. Kontejnerizace byla zamítnuta, protože Docker Desktop v macOS nepředává do kontejneru
zařízení USB.

## Technická zjištění

### Komunikace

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

### Definice jednotek

- Význam odpovědí všech jednotek určuje `decode.py`: verze jednotky, uložené chyby a živá data podvozku a topení.
- Veličiny motoru, čísla chyb a texty jsou v `e39diag/data/`. Texty jsou napsané vlastními slovy.
- Podporovány jsou verze jednotek referenčního vozu. Jiná verze se označí za nepodporovanou, význam se neodhaduje.
- Interpret programů BMW (`tools/best2.py`) slouží jen srovnávacímu nástroji. Soubory BMW nejsou součástí repozitáře, pro vývoj
  se ukládají do `data/private/`.

### Bezpečnostní opatření

- Každý dotaz při čtení ostatních jednotek se kontroluje proti seznamu povolených čtecích služeb.
- Mazání používá pevný seznam příkazů, ověřený proti EDIABAS v simulačním režimu.
- Před mazáním se jednotky načtou a jejich stav uloží. Jednotka, kterou nelze načíst, se nemaže.
- Verze jednotky motoru se určuje z odpovědi na `1A 80`. Podporován je hardware 53 s diagnostickým indexem 03 až 05 a 10 až 16,
  který EDIABAS přiřazuje variantě `DDE40KW0`. Pro jiné jednotky jsou živá data i mazání zablokovány.
- Mazání je povoleno pouze pro verze jednotek, u kterých byl příkaz ověřen.
- Mazání při běžícím motoru aplikace odmítne. Chyby airbagu se nemažou a přihlášení k airbagu se neodesílá.

## Dokončené iterace

| Iterace | Obsah | Ověření |
|---|---|---|
| 0 | Komunikace s řídicí jednotkou motoru, simulátor | na voze, Windows |
| 1 | Import definic ze souborů SGBD, české a anglické překlady | automatické testy |
| 2 | Čtení chybových kódů motoru | na voze, shoda s INPA |
| 3 | Živá data a záznam do CSV | na voze |
| 4 | Webové rozhraní, korekce po válcích | na voze |
| 5 | Čtení chyb celého vozu | na voze, 10 jednotek |
| 6 | Mazání chyb ve zvolených jednotkách | na voze, 7 jednotek, shoda příkazů s EDIABAS |
| 8 | Kontrola verzí jednotek, příčiny ztráty spojení, záznam komunikace | automatické testy, pravidlo pro motor shodné s EDIABAS |
| 12 | Porovnání dvou čtení chyb, diagnostický protokol | na výpisech z vozu |
| 17 | Zdraví motoru | na voze při jízdě, macOS; tlak v railu při startu nezachycen |
| 19 | Průběh ohřevu motoru, kontrola termostatu | na voze při jízdě se studeným startem, macOS |

## Plánované iterace

### Doporučené pořadí

Čísla iterací zůstávají stálá, pořadí prací určuje tato tabulka.

| Pořadí | Práce | Vůz |
|---|---|---|
| 1 | Nezávislost na souborech BMW (iterace 10): ověření na voze a sloučení do `main` | ano, stojící |
| 2 | Příprava na zveřejnění (iterace 13), hotovo | není potřeba |
| při nejbližší jízdě | Topení živě (iterace 18), hotovo v simulátoru: záznam závady nad 2200 ot/min | ano, za jízdy |
| při nejbližší jízdě | Displej klimatizace a přední světla (iterace 9), čtení chyb před jízdou a po ní (iterace 7) | ano, včetně jízdy |
| 3 | Upozornění za jízdy a odhad zahřátí oleje (iterace 20) | ano, včetně jízdy |
| 4 | Rychlost živých dat (iterace 11) | ano, stojící |
| 5 | Podvozek: srovnání s INPA, záznam INPA při kalibraci, průvodce kalibrací (iterace 15) | ano, stojící, záznam ve Windows s INPA |
| bez termínu | Přepnutí repozitáře na veřejný, první vydání, článek (iterace 13) | není potřeba |
| bez termínu | macOS a Linux (iterace 14) | ano, stojící |

Aplikace je určena pro Windows, macOS a Linux a každá iterace má fungovat ve všech třech systémech. Vývoj a měření mohou
probíhat v kterémkoli z nich. Windows s INPA vyžaduje jen iterace 15.

### Iterace 7: Zkušební jízda a měření na voze

Lze provést v kterémkoli podporovaném systému. Srovnání živých dat s INPA vyžaduje Windows a přesunulo se do iterace 15.

Hotovo:

- Mazání chyb po jednotlivých jednotkách s kontrolním čtením, 20. 12. 2026, 7 jednotek, ve Windows.
- Automatické ukládání průběhu komunikace do `logs/comm/` při čtení a mazání chyb.
- Záznam za jízdy, 26. 12. 2026, macOS: 61 minut, 10 558 řádků (asi 2,9 za sekundu), nejdelší mezera 1,8 s. Výsledky jsou
  u iterací 17 a 19.

Postup, vůz se studeným motorem:

1. Zapnout zapalování, na kartě *Chyby* načíst celý vůz.
2. Otevřít kartu *Zdraví motoru* a stisknout *Nahrávat*. Asi po 10 sekundách nastartovat.
3. Jet alespoň 30 minut, z toho nejméně 5 minut po ustálení teploty. Aplikaci obsluhuje spolujezdec, víko počítače zůstává otevřené.
4. Na zahřátém motoru zařadit úsek s plným plynem alespoň 5 sekund a úsek s ustáleným středním zatížením, podle provozu a předpisů.
5. Zastavit, při volnoběhu spustit na kartě *Válce* test a počkat alespoň 30 sekund. Test ukončit a zastavit záznam.
6. Vypnout motor, zapnout zapalování, znovu načíst celý vůz a obě čtení porovnat.
7. Na kartě *Zdraví motoru* zvolit záznam a výsledky porovnat s hodnotami na kartě *Záznamy*.

Zbývá:

- Čtení chyb celého vozu před jízdou a po ní a jejich porovnání (kroky 1 a 6).
- Zjistit příčinu poškozených dotazů: při čtení celého vozu bývá chybný první bajt dotazu nebo chybí odpověď. Opakování dotazu
  závadu překrývá, příčina není známa. Podkladem jsou soubory v `logs/comm/`.

**Kritérium dokončení:** záznam za jízdy je úplný, čtení před jízdou a po ní se podaří a výsledky iterací 17 a 19 jsou
zdokumentovány.

### Iterace 9: Test komponent

Rozsah tvoří součásti, které nelze vyzkoušet běžným ovladačem, vyhřívání zadního skla, čerpadla ostřikovačů
a odemknutí zadních dveří a jejich okna u Touringu a vnější světla. Stěrače, zamykání, zrcátka a ventilátor do testu nepatří.

Hotovo, ověřeno v simulátoru:

- Sdružený přístroj (`KOMBI39C`): vlastní test včetně kontrolek, ručičky rychloměru, otáčkoměru, palivoměru, teploměru a spotřeby, gong.
- Klimatizace (`IHKA39_5`): displej, šest klapek, vyhřívání zadního skla.
- Karosérie (`ZKE3`): čerpadla ostřikovačů čelního a zadního skla, světlometů a intenzivního čištění, každé na 2 sekundy.
- Karosérie (`ZKE3`), jen Touring: odemknutí zadních dveří (`0C 00 3F`, výstup `RERHK`) a jejich okna (`0C 00 3E`, `RERHS`)
  impulzem 0,5 s. Příkazy byly 26. 12. 2026 zjištěny během úlohy `STEUERN_DIGITAL_GM3` ve vlastním interpretu bez vozu.
- Světla (`LCM_III`): 25 vnějších světel postupně po jednom, samostatně vpředu, vzadu nebo všechna. Aplikace zobrazuje název právě
  rozsvíceného. Příkaz `0C` s 12 bajty nastavuje všechny výstupy najednou, předchozí světlo proto zhasne samo. Příkazy byly
  26. 12. 2026 zjištěny během úlohy `STATUS_VORGEBEN` ve vlastním interpretu bez vozu.
- Ruční označení výsledku u každé položky a uložení protokolu do `logs/tests/`.
- Příkazy ostatních položek se shodují s příkazy, které odesílá EDIABAS v simulačním režimu.

Zbývá:

- Displej klimatizace. Uživatel 26. 12. 2026 zkušební obrazce nezaznamenal, jednotka přitom všechny příkazy potvrdila. Úloha BMW
  předepisuje udržení diagnostiky (`9E`) před prvním obrazcem, doplněno a na voze zatím neověřeno.
- Samostatný test předních světel. Na voze nereagoval a do vozu se neodeslal žádný příkaz, příčina není známa. Chyba před začátkem
  testu se nyní zobrazí přímo u položky a uloží do `logs/comm/`.
- Vyhřívání zadního skla.

Ověřeno na voze 26. 12. 2026 (macOS): přístrojový štít, klapky klimatizace, odemknutí zadních dveří i jejich okna, zadní světla
a všechna vnější světla. Třetí brzdové světlo se testem nerozsvítí, ačkoli při brzdění funguje. Jednotky potvrdily konec každého
testu. Výsledek *Nefunguje* u ostřikovačů čelního a zadního skla je mechanická závada vozu, ne aplikace.

Bezpečnostní pravidla:

- Povoleny jsou pouze příkazy z pevného seznamu pro konkrétní verzi jednotky, verze se ověřuje před každým testem.
- Test lze spustit jen při stojícím motoru. Spuštění se neodkládá: pokud aplikace právě čte vůz, test odmítne.
- Každá položka se po krátké době vypne. Konec testu, zastavení i chyba vracejí řízení jednotce (`9F`).
- Výstup okna zadních dveří slouží u jiných vozů k povolení startéru (`ANLE`). Před odemknutím dveří i okna se proto čte
  kódování (`08 00`) a test se spustí jen u E39 s funkcí zadních dveří Touringu. Povel k odemknutí se neopakuje.
- Startér, imobilizér, airbag, brzdový systém a boční okna jsou z testu vyloučeny.

**Kritérium dokončení:** zvolené komponenty reagují na voze a po ukončení testu se jednotky vrátí do běžného provozu.

### Iterace 10: Nezávislost na souborech BMW

Cíl: aplikace i simulátor fungují ihned po stažení, bez souborů SGBD a bez složky `data/private/`. Práce probíhá ve větvi
`without-bmw-files`, do `main` se sloučí až po ověření na voze.

Hotovo 26. 12. 2026 kromě ověření na voze. Kde aplikace soubory BMW potřebovala:

| Část | Původní zdroj | Náhrada |
|---|---|---|
| Živá data motoru, 160 veličin | `dde.json`, `translations.txt` | vlastní soubor: adresa, přepočet, jednotka, vlastní název |
| Chyby motoru, 61 kódů a 110 příčin | `dde.json`, `translations.txt` | vlastní texty, vlastní čtení uložených podmínek |
| Rozpoznání verze jednotky | skupinové soubory `.grp` | vlastní pravidla podle identifikace jednotky |
| Chyby ostatních jednotek, přibližně 560 kódů | úloha `FS_LESEN` každé jednotky, `module_texts.txt` | vlastní dekodér a texty pro každou jednotku |
| Podvozek a topení, 8 úloh | úlohy `STATUS_*` | vlastní přepočet bajtů, rozložení je známé |

Mazání chyb a test komponent posílají vlastní pevné dotazy, soubory potřebují jen k rozpoznání verze jednotky.

Pravidla:

- Podporují se verze jednotek referenčního vozu: `DDE40KW0`, `DSC57`, `MRS4`, `KOMBI39C`, `LCM_III`, `EWS3`, `ZKE3`, `IHKA39_5`,
  `LWS5_1B` a `MFL2`. Jiná verze se označí za nepodporovanou a chyby se z ní nečtou, protože rozložení jejích záznamů není známé.
  Mazání, test komponent a živá data zůstávají u jiné verze zakázané.
- Do repozitáře se neuloží soubory BMW, německé texty ani jejich doslovné překlady. Popisy v češtině a angličtině se napíší znovu
  vlastními slovy. Adresy, čísla chyb a přepočty se uvádějí jako technické údaje.
- Stejný postup používá Klemme15: vlastní texty a žádná data BMW v repozitáři.
- Seznam povolených dotazů na lince se nerozšíří. Přihlášení k airbagu se nadále neposílá, nově ho odmítne i kontrola dotazů.

Kroky, po každém projdou všechny testy:

1. **Srovnávací nástroj.** Porovná vlastní dekodér s dosavadním interpretem nad stejnými odpověďmi: skutečnými z vozu
   a vytvořenými pro každý kód chyby. Spouští se jen na počítači se soubory BMW.
   Hotovo 26. 12. 2026: `tools/compare_bmw.py`, přibližně 76 000 odpovědí pro chyby, verze jednotek a živá data podvozku
   a topení. Po dokončení kroků 2 až 6 se výsledky ve všech částech shodují.
2. **Živá data motoru.** Vlastní soubor veličin v `e39diag/data/`.
   Hotovo 26. 12. 2026: `engine_values.csv`, 158 veličin s novými názvy. Adresy, přepočty a jednotky se shodují se souborem BMW.
   Názvy veličin karty *Zdraví motoru* se nesmí měnit, podle nich se čtou starší záznamy jízd.
3. **Podvozek a topení.** Vlastní přepočet osmi odpovědí. Hotovo 26. 12. 2026.
4. **Rozpoznání verze jednotek.** Hotovo 26. 12. 2026.
5. **Chyby motoru** včetně uložených podmínek. Hotovo 26. 12. 2026: 61 kódů a 97 příčin. Příčiny odpovídají přímo variantě
   `DDE40KW0`, dříve se v seznamu chyb používaly z příbuzného souboru `D40M57A1`.
6. **Chyby ostatních jednotek**, po jedné: nejprve `DSC57`, `MRS4`, `IHKA39_5` a `LCM_III`, poté ostatní.
   Hotovo 26. 12. 2026: 542 kódů osmi jednotek, `MFL2` paměť chyb nemá.
7. **Simulátor** bez dalších souborů. Testy, které se bez souborů BMW přeskakovaly, běží všude.
   Hotovo 26. 12. 2026, přeskakují se jen čtyři testy samotného srovnání s programy BMW.
8. **Úklid.** Z aplikace zmizel import a interpret SGBD (`sgbd.py`, `best2.py`, příkaz `extract`). Interpret zůstal ve složce
   `tools/` jako součást srovnávacího nástroje pro vývoj. Hotovo 26. 12. 2026.
9. **Ověření na voze:** čtení celého vozu, živá data motoru, podvozku a topení ve srovnání s verzí v `main`. Zbývá, poté sloučení do `main`.

Zjištěno 26. 12. 2026 z programů BMW, jak jednotky posílají více uložených chyb najednou:

- `KOMBI39C` nejvýše pět chyb v jedné odpovědi.
- `MRS4` po jedné, od poslední k první. `IHKA39_5` po dvou, dotaz obsahuje pořadí první z nich. `LCM_III` ve čtyřech blocích.
- `ZKE3` bez úvodního počtu, ten se zjišťuje předem samostatným dotazem. Ostatní jednotky DS2 posílají počet a všechny chyby.

**Kritérium dokončení:** po stažení repozitáře lze bez dalších souborů spustit simulátor i připojit vůz a výsledky se shodují
s dosavadní verzí.

### Iterace 11: Rychlost živých dat

- Zkrácení pauzy mezi bajty dotazu. Podle záznamu z 20. 12. 2026 trvá odeslání dotazu na 7 veličin asi 115 ms, zatímco samotný
  přenos 21 bajtů při 9600 Bd zabere asi 24 ms. Nejkratší spolehlivá pauza se určí měřením na voze.
- Zkrácení pauzy mezi dotazy.
- Ověření režimů 10 400 Bd a 115 200 Bd.
- Volitelná skupina veličin s vyšší prioritou čtení.

**Kritérium dokončení:** obnovovací frekvence hlavních veličin alespoň 5 Hz bez výpadků.

### Iterace 12: Rozšíření diagnostiky

Hotovo:

- Porovnání dvou výpisů chyb: nové, zmizelé a trvající závady, změna četnosti. Ověřeno na výpisech z vozu.
- Diagnostický protokol ve formátu HTML: souhrn, chyby podle jednotek, výsledek mazání, změny oproti dřívějšímu čtení
  a test komponent ze stejného dne. Ověřeno na výpisech z vozu a v simulátoru.

Porovnání dvou záznamů bylo z plánu vyřazeno, záznamy lze projít ručně na kartě *Záznamy*. Živá data klimatizace řeší iterace 18.

**Kritérium dokončení:** porovnání čtení a protokol fungují na výpisech z vozu.

### Iterace 13: Zveřejnění

Příprava navazuje na iteraci 10 ve stejné větvi. Přepnutí repozitáře na veřejný je samostatné rozhodnutí bez termínu.

Příprava, hotovo 26. 12. 2026:

1. Licence GPL-3.0: soubor `LICENSE`, údaj v `pyproject.toml` a README. Stejnou má EdiabasLib, který byl referencí pro interpret
   SGBD, i Klemme15.
2. Anglické README jako hlavní, české v `README.cs.md`. Instalace bez kroku s importem, přehled toho, co je a není ověřeno na voze.
3. Nové obrázky ze simulátoru v angličtině, včetně karet *Zdraví motoru*, *Podvozek*, *Topení* a *Test*.
4. Automatické testy na GitHubu pro Windows, macOS a Linux.
5. Kontrola souborů a historie gitu. Dne 26. 12. 2026 v nich nebyly nalezeny soubory BMW ani osobní údaje.

Po zveřejnění:

- První označené vydání pro Windows.
- Článek na Medium o hledání závady na voze, nejlépe po zjištění příčiny. Odkaz na fóra o E39.
- Kontakt s autory projektu Klemme15, kterým zkušenosti s E39 chybí.

Podobné projekty, rešerše z 26. 12. 2026:

| Projekt | Zaměření | Rozdíl proti e39diag |
|---|---|---|
| [EdiabasLib a Deep OBD](https://github.com/uholeschak/ediabaslib) | knihovna a aplikace pro Android, mnoho vozů BMW | stránky s hodnotami sestavuje uživatel |
| [Klemme15](https://github.com/Expos-AI/Klemme15) | starší BMW, Windows, macOS a Linux, i bez souborů BMW | na E39 podle autorů zatím nevyzkoušen |
| [garagediag](https://github.com/tooming/garagediag) | E39 a E87, webový panel | podpora motoru M57 nenalezena |
| [BmwDs2Scan](https://github.com/tibortoth8807/BmwDs2Scan) | starší BMW, i v prohlížeči | bez souborů BMW jen surová data chyb |

**Kritérium dokončení přípravy:** licence, anglické README, aktuální obrázky a úspěšné testy ve všech třech systémech.

### Iterace 14: macOS a Linux

Bez termínu, ostatní iterace na ní nezávisí.

Stav k 26. 12. 2026: na Macu s procesorem Apple Silicon ověřeno ve starší verzi aplikace spuštění souborem
`E39 Diag.command`, spojení s vozem, čtení chyb všech jednotek a živá data při vypnutém motoru. 26. 12. 2026 ověřena
aktuální verze včetně testu komponent bez klimatizace. Karta Podvozek po opravě ověřena
při vypnutém motoru. Téhož dne ověřena živá data s běžícím motorem a záznam při jízdě. Zbývá mazání chyb a Linux.

- Komunikace s vozem, záznam a mazání chyb v systému macOS na procesoru Apple Silicon.
- Spouštěcí soubor `E39 Diag.command`, případně samostatná aplikace pro macOS.
- Ověření v systému Linux.

**Kritérium dokončení:** čtení, záznam i mazání chyb fungují na voze v macOS.

### Iterace 15: Podvozek a kalibrace snímače natočení volantu

Motivace: po opravě nefunkční kontroly trakce bylo nutné kalibrovat snímač natočení volantu, což aplikace zatím neumí.
Vedle polohy plynového pedálu chybí i úhel natočení volantu a další data podvozku. Rozsah se zjistí ve Windows z INPA
a souborů SGBD jednotky DSC referenčního vozu.

Zjištěno 22. 12. 2026 ze souborů INPA a SGBD, bez vozu:

- DSC je jednotka `0x56` (`DSC57`), snímač natočení volantu samostatná jednotka `0x57` (`LWS5_1B`). INPA pro E39
  používá skripty `ABSASC5` a `lws5`, kalibraci obsluhuje samostatný skript `LWS_ABGL` (verze 1.13, pro DSC57 a LWS5).
- Živá data DSC čte služba DS2 `0B`: `0B 00` otáčky kol, `0B 01` analogové hodnoty (úhel natočení volantu, stáčivá
  rychlost, příčné zrychlení, tlak brzd, napětí), `0B 02` spínače a ventily, `0B 03` údaje ze sběrnice CAN.
- Snímač natočení volantu: `0B 01` napětí a proud snímače, `0B 00` digitální stav, `1B 00` až `1B 02` stav jednotky.
  Kalibraci čte `40` a zapisuje `42`, úloha `ABGLEICH_VORGEBEN` zapisuje zadané hodnoty.
- Úlohy DSC `TEST_*` nahrávají do jednotky kód (`31`) a z aplikace se nepoužijí.
- Postup `LWS_ABGL` pro DSC57 zahrnuje i přihlášení k DSC (`90`) a kroky pro snímače příčného zrychlení a tlaku.
  Přesné pořadí příkazů je nutné zjistit záznamem komunikace INPA.

Průzkum ve Windows:

- Která jednotka a soubor SGBD obsluhuje DSC a snímač natočení volantu v referenčním voze, jaká je jejich verze.
- Které veličiny INPA pro DSC zobrazuje, například úhel natočení volantu, otáčky kol, stáčivá rychlost, příčné zrychlení
  a tlak v brzdovém systému.
- Jaké úlohy SGBD a příkazy používá INPA ke kalibraci snímače, jaké jsou podmínky provedení a jak se ověří výsledek.
- Záznam komunikace INPA s jednotkou při čtení živých dat a kalibraci jako reference pro simulátor.

Hotovo, ověřeno na voze při vypnutém motoru:

- Karta *Podvozek*: úhel natočení volantu z DSC i ze snímače, otáčky kol, stáčivá rychlost, příčné zrychlení, tlak brzd,
  napětí, spínače a stav čerpadla a relé ventilů. Hodnoty přepočítává `decode.py`.
- Na lince jsou povoleny jen dotazy `0B 00` až `0B 02` pro DSC a `1B 01` pro snímač. Čtou se jen verze `DSC57`
  a `LWS5_1B`, verze se ověří jednou za spojení. Kratší odpověď, než je potřeba, se odmítne.
- Při otevřené kartě se z motoru čtou jen otáčky, úloha DSC s úhlem natočení se čte dvakrát častěji než ostatní.
- Simulátor odpovídá se stejným rozložením bajtů jako vůz.

Zjištěno na voze 26. 12. 2026 (Mac, vypnutý motor): úhel z DSC a ze snímače se shodoval (4,2°), spínače brzd reagovaly.
Karta ale hlásila výpadky. Druhý test na voze po opravě z téhož dne, asi 4 minuty:
všech 578 dotazů na DSC a snímač bylo zodpovězeno, žádný odmítnut. Spínače brzd, ruční brzda
i tlačítko DSC reagovaly, směr otáčení volantu na displeji odpovídal skutečnosti. Příčiny výpadků a opravy:

- Snímač nepřijal dotaz odeslaný do 5 ms po odpovědi motoru (19 z 19). Před dotazem se nyní čeká alespoň 30 ms.
- Snímač čtení odmítal (`B0`) přibližně od 6 s po identifikaci. Ta se nyní posílá před každým čtením jako v úlohách BMW.
- DSC po 200 s bez dotazů neodpovídala. Po přestávce se nyní znovu identifikuje, ověřeno po 15 s.
- Motor zmeškal dotaz odeslaný hned po odpovědi DSC s otáčkami kol (18 z 18). Pauza 30 ms po čtení podvozku
  nepomohla (na voze zmeškáno 90 z 96). Dotaz se úspěšně opakuje, čtení se tím jen zpomalí asi o 0,4 s. Zbývá najít delší pauzu.
- Závada se hlásí až po dvou neúspěšných čteních za sebou a staré hodnoty se přestanou zobrazovat.
- Spínač brzdového pedálu hlásí 1 při uvolněném pedálu, aplikace jeho stav obrací.

Srovnání živých dat motoru s INPA při volnoběhu a zvýšených otáčkách se provede při stejném připojení k INPA,
přesunuto z iterace 7.

Zbývá ověřit na voze: návrat na kartu po několika minutách, chod s běžícím motorem, shodu hodnot s INPA
a obnovovací frekvenci.

Rozsah:

- Živá data DSC: úhel natočení volantu a další veličiny zjištěné průzkumem, včetně grafů.
- Kalibrace snímače natočení volantu s průvodcem: kontrola podmínek, postup krok za krokem, kontrolní čtení úhlu a chyb DSC.
- Doplnění simulátoru o jednotku DSC.

Bezpečnostní pravidla:

- Kalibrace používá pouze příkazy z pevného seznamu, ověřené proti EDIABAS pro konkrétní verzi jednotky.
- Podmínky provedení: stojící vozidlo, vypnutý motor nebo podmínky předepsané jednotkou, kola a volant v přímém směru,
  potvrzení uživatelem. Před kalibrací se uloží chyby DSC.
- Žádné jiné zápisy do jednotky DSC, žádné ovládání ventilů ani čerpadla brzdového systému.

**Kritérium dokončení:** úhel natočení volantu odpovídá INPA, po kalibraci ukazuje přímý směr přibližně 0° a kontrolka
DSC nesvítí.

### Iterace 17: Zdraví motoru

Karta porovná naměřené hodnoty s mezemi a u každé uvede, zda je v pořádku, mimo meze, nebo zatím nezměřena:

| Hodnota | Mez | Podmínka měření |
|---|---|---|
| Korekce vstřiku po válcích | −2 až +2 | volnoběh, zahřátý motor, spuštěný test válců |
| Podávací tlak paliva | 3,5 až 4,5 bar | běžící motor |
| Tlak v railu při startu | alespoň 250 bar | startování |
| Tlak v railu při volnoběhu | alespoň 250 bar | volnoběh |
| Tlak v railu při plném zatížení | přibližně 1350 bar | jízda, plný plyn |
| Odchylka plnicího tlaku od požadavku | nejvýše 100 mbar | jízda, zatížení |

- Meze pocházejí z návodu *M57 Fehlersuche* 3.09 (U. Sendrowski), nikoli od BMW. Karta je označí jako orientační.
- Hodnoty se posuzují jen při splnění podmínky měření. Hodnoty z jízdy se vyhodnotí ze záznamu, ne sledováním za jízdy.
- Všechny veličiny aplikace již umí číst, nové dotazy nejsou potřeba.

Hotovo, ověřeno v simulátoru 26. 12. 2026:

- Karta *Zdraví motoru*: vyhodnocení posledních 5 minut živých dat nebo zvoleného záznamu (`health.py`). Při otevřené kartě
  se čtou jen potřebné veličiny a záznam spuštěný na kartě je obsahuje všechny.
- Nezměřená hodnota uvádí důvod: nesplněná podmínka, chybějící veličiny, příliš krátký start.
- Prahy podmínek jsou vlastní volba, nikoli údaj z návodu: volnoběh 600 až 950 ot/min bez plynu a stojící vůz, zahřátý motor
  od 70 °C, plný plyn od 95 % s požadavkem alespoň 1300 bar, plnicí tlak od 1700 ot/min a 40 % plynu při požadavku ustáleném
  po dobu 1,5 s. Údaj „přibližně 1350 bar“ se posuzuje jako 1250 až 1450 bar.
- Posuzuje se medián. U válců rozhoduje válec s největší odchylkou, u plnicího tlaku nejhorší ustálený úsek, u startu nejvyšší
  tlak při otáčení startérem. Nízký tlak se za závadu označí, až když startování trvá alespoň 2 s.

Ověřeno na voze 26. 12. 2026 (macOS), záznam jízdy, korekce z živých dat po jízdě:

| Hodnota | Výsledek | Stav |
|---|---|---|
| Korekce vstřiku po válcích | největší odchylka −0,51 mm³ | v pořádku |
| Podávací tlak paliva | medián 2,97 bar | mimo meze |
| Tlak v railu při startu | nezachycen | nezměřeno |
| Tlak v railu při volnoběhu | 348 bar | v pořádku |
| Tlak v railu při plném zatížení | 1341 bar | v pořádku |
| Odchylka plnicího tlaku od požadavku | −108 mbar | mimo meze |

- Výsledky odpovídají průběhům v záznamu. Pedál při plném sešlápnutí hlásí 100 %, prahy podmínek jízdě vyhovují.
- Plný tlak v railu (1341 bar) jednotka požaduje přibližně od 3470 ot/min, vyšší otáčky než 4000 nejsou potřeba.
- Start je na 3 čtení za sekundu příliš rychlý: zachyceno jediné čtení při otáčení startérem (225 bar při 288 ot/min).
  Zlepšení závisí na iteraci 11.
- Odchylku plnicího tlaku určil úsek po přeřazení, kdy tlak nejprve překročil požadavek asi o 300 mbar. V ostatních
  delších úsecích s plným plynem byla −12 až +2 mbar.
- Podávací tlak klesá z 3,35 bar při volnoběhu na 2,2 bar při plném plynu nad 3400 ot/min, tlak v railu přitom požadavek
  sleduje. Příčina na voze není známa, údaj snímače se ověří manometrem.

**Kritérium dokončení:** karta vyhodnotí volnoběh i záznam z jízdy a výsledek odpovídá ručně odečteným hodnotám.

### Iterace 18: Topení živě

Motivace: při čtení 22. 12. 2026 měl vůz aktivní chybu přídavného topení (`32`) v jednotce klimatizace. Klimatizace referenčního
vozu není funkční, kompresor a chlazení se proto neověřují.

- Živá data `IHKA39_5` (adresa `5B`), dotazy zjištěny ze souboru SGBD bez vozu:
  - `0B 01` teploty (vnitřní, venkovní, výparník, výměníky tepla, chladicí voda), ventilátor, tlakový snímač a snímač AUC ve voltech,
  - `0B 02` požadované teploty a výpočet regulace,
  - `0B 04` ventily topení, přídavné čerpadlo, kompresor, přídavný ventilátor, vyhřívání skla a trysek,
  - `0B 06` poloha klapek.
- Na lince jsou povoleny pouze tyto čtyři dotazy. Použijí se pravidla ověřená na kartě *Podvozek*: pauzy a hlášení závad.
  Úlohy BMW identifikaci neposílají, aplikace ji pošle po spojení a po přestávce delší než 5 s.
- Iterace jen čte, žádnou součást neovládá.

Hotovo, ověřeno v simulátoru 26. 12. 2026:

- Karta *Topení*: teploty výměníků s požadavkem, interiér, chladicí kapalina, napětí, výstup regulace, ventily, přídavné čerpadlo,
  vyhřívání, poloha klapek a grafy. Kompresor, výparník a tlakový snímač se nezobrazují.
- Chyby jednotky z posledního čtení celého vozu na téže kartě. Při čtení 22. 12. 2026 jednotka u přídavného topení uvedla
  zkrat na kostru a u snímače AUC přerušený vodič.
- Délka odpovědi se kontroluje podle bajtů, které úlohy čtou, krátká odpověď se odmítne.

Zbývá ověřit na voze:

- Zda jednotka na dotazy odpovídá i bez opakované identifikace a zda čtení nenarušuje spojení s motorem.
- Shodu teplot, nastavení a polohy klapek se skutečností, na studeném i zahřátém motoru.
- Zda vodní ventil pod napětím topení otevírá, nebo zavírá.
- Závada referenčního vozu: nad přibližně 2200 ot/min přestane do kabiny proudit teplý vzduch, po poklesu otáček se teplo vrátí.
  Záznam z karty *Topení* obsahuje i otáčky a rychlost vozu. Sleduje se, zda při závadě klesá teplota výměníků a zda se mění
  požadavek, ventily, čerpadlo nebo klapky.

**Kritérium dokončení:** hodnoty na voze odpovídají skutečnosti (teploty, chod ventilátoru, pohyb klapek).

### Iterace 19: Průběh ohřevu motoru

- Graf teploty chladicí kapaliny od startu, spolu s otáčkami motoru, rychlostí vozu a venkovní teplotou, pokud je dostupná.
- Vyhodnocení ustálené teploty. Podle fór má být u zahřátého motoru přibližně 87 až 92 °C, mez se upřesní měřením.
- Trvale nižší teplota za jízdy se označí jako možná závada termostatu.
- Vyhodnocení ze záznamu, protože ohřev trvá déle než pětiminutová historie grafů.

Hotovo, ověřeno v simulátoru a na smyšlených záznamech 26. 12. 2026:

- Karta *Zdraví motoru* u zvoleného záznamu zobrazí grafy teploty chladicí kapaliny, otáček motoru, rychlosti a venkovní
  teploty od startu a dobu ohřevu. Doba se uvádí jen při startu zachyceném v záznamu s teplotou nejvýše 40 °C.
- Sedmá kontrola posuzuje ustálenou teplotu. Za závadu považuje medián pod 85 °C, vyšší teplota se neposuzuje.
- Podmínky jsou vlastní volba: alespoň 5 minut po ustálení a vůz v pohybu alespoň třetinu této doby. Pokud teplota na konci
  ještě stoupá, výsledek se neuvádí.

Ověřeno na voze 26. 12. 2026 (macOS): z 2,4 °C se teplota ustálila za 20,7 minuty při venkovní teplotě 3 až 5 °C, poté se
držela mezi 87 a 93 °C s mediánem 91 °C. Jednotka venkovní teplotu (`camT_UMG`) posílá. Mez 85 °C zůstává.

**Kritérium dokončení:** záznam jízdy se studeným startem ukáže dobu ohřevu a ustálenou teplotu.

### Iterace 20: Upozornění za jízdy

- Zvukové upozornění při přehřátí motoru a při velkém poklesu podávacího tlaku paliva, aby nebylo nutné sledovat displej.
- Meze se určí ze záznamů jízd. Podávací tlak s otáčkami klesá i běžně, proto se posuzuje podle otáček.
- Orientační ukazatel zahřátí oleje podle doby jízdy od ustálení teploty chladicí kapaliny. Teplotu oleje jednotka motoru
  neposílá, ukazatel se proto označí jako odhad.
- Doplnění simulátoru.

**Kritérium dokončení:** upozornění zazní v simulátoru při překročení mezí a při běžné jízdě na voze se neozve.

## Rizika

| Riziko | Opatření |
|---|---|
| Orientační meze označí zdravý motor za vadný nebo naopak | uvedení zdroje a podmínky měření, žádné závěry bez splněné podmínky |
| Odlišné časování sériové linky v macOS a Linuxu | ověření v iteraci 14, nastavitelné pauzy |
| Jiné verze jednotek v ostatních vozech | kontrola verzí před čtením živých dat a mazáním |
| Práva k souborům a textům BMW | aplikace používá jen vlastní texty a dekódování, soubory BMW zůstávají mimo repozitář |
| Nechtěný pohyb nebo trvalé sepnutí komponenty při testu | pevný seznam příkazů, časové omezení, ukončení diagnostiky |
| Nestabilita při vyšší přenosové rychlosti | zachování režimu 9600 Bd jako výchozího |
| Chybná kalibrace snímače natočení volantu ovlivní funkci DSC | pevný seznam příkazů, kontrola podmínek, kontrolní čtení |
| Střídání dotazů na motor a jednotky DS2 na jedné lince naruší komunikaci | ověření na voze, čtení podvozku jen při otevřené kartě |
