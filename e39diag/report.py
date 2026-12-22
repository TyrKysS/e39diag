"""Diagnostic report: one saved scan of the whole car as a page to print or keep.

The page has no outside links, scripts or fonts, so it opens the same years later
and on any computer. Everything in it comes from files the app saved itself.
"""

from __future__ import annotations

import platform
from datetime import datetime
from html import escape
from importlib.metadata import PackageNotFoundError, version

from .compare import compare

TEXT = {
    "cs": {
        "title": "Diagnostický protokol", "car": "BMW E39 530d (motor M57, DDE 4.0)",
        "scanned": "Čtení vozu", "created": "Protokol vytvořen", "app": "Aplikace",
        "sim": "Simulátor: data jsou smyšlená, vůz nebyl připojen.",
        "summary": "Souhrn", "read": "přečtené jednotky", "faults": "uložené chyby", "present": "z toho aktivní",
        "failed": "nepřečtené jednotky", "silent": "bez odpovědi",
        "cleared": "Výsledek mazání", "clearedHint": "Čtení proběhlo po mazání chyb ve vybraných jednotkách.",
        "before": "chyb před mazáním", "after": "po mazání", "notCleared": "nesmazáno",
        "byUnit": "Chyby podle jednotek", "noFaults": "Žádná jednotka nemá uložené chyby.",
        "code": "Kód", "fault": "Závada", "state": "Stav", "seen": "Četnost",
        "now": "aktivní", "stored": "uložená", "when": "Stav u závady",
        "clean": "Jednotky bez chyb", "notRead": "Nepřečtené jednotky", "noReply": "Bez odpovědi, pravděpodobně nejsou ve výbavě",
        "changes": "Změny oproti čtení", "new": "nová", "gone": "zmizela", "stayed": "trvá",
        "noChange": "Beze změny.", "unread": "Nelze porovnat, jednotka nebyla v některém čtení načtena",
        "tests": "Test komponent", "works": "funguje", "broken": "nefunguje",
        "source": "Zdroj: uložené čtení",
    },
    "en": {
        "title": "Diagnostic report", "car": "BMW E39 530d (M57 engine, DDE 4.0)",
        "scanned": "Car read", "created": "Report created", "app": "Application",
        "sim": "Simulator: the data is invented, no car was connected.",
        "summary": "Summary", "read": "units read", "faults": "stored faults", "present": "present now",
        "failed": "units not read", "silent": "no reply",
        "cleared": "Result of clearing", "clearedHint": "Read right after clearing the faults of the chosen units.",
        "before": "faults before clearing", "after": "after clearing", "notCleared": "not cleared",
        "byUnit": "Faults by unit", "noFaults": "No unit has stored faults.",
        "code": "Code", "fault": "Fault", "state": "State", "seen": "Seen",
        "now": "present", "stored": "stored", "when": "Recorded with it",
        "clean": "Units without faults", "notRead": "Units not read", "noReply": "No reply, probably not fitted",
        "changes": "Changes since the reading of", "new": "new", "gone": "gone", "stayed": "still there",
        "noChange": "No change.", "unread": "Cannot be compared, not read at least once",
        "tests": "Component test", "works": "works", "broken": "does not work",
        "source": "Source: saved reading",
    },
}

# Reasons a unit could not be read, as the scan saves them.
ERRORS_CS = {
    "no reply from module": "jednotka neodpověděla",
    "reply is too short": "jednotka poslala neúplnou odpověď",
    "could not be read, so it was not cleared": "jednotku nelze načíst, proto nebyla mazána",
    "this version of the unit cannot be cleared": "mazání není pro tuto verzi jednotky ověřené",
}

STYLE = """
body { margin: 0 auto; max-width: 820px; padding: 24px; color: #191919; background: #fff;
       font: 14px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; }
h1 { font-size: 24px; margin: 0; } h2 { font-size: 17px; margin: 26px 0 8px; border-bottom: 1px solid #c2c2c2; }
h3 { font-size: 15px; margin: 16px 0 4px; } h3 small { font-weight: 400; color: #5f5f5f; }
p { margin: 4px 0; } .soft { color: #5f5f5f; }
.sim { padding: 6px 10px; background: #fbb315; font-weight: 600; }
dl { display: grid; grid-template-columns: max-content 1fr; gap: 2px 16px; margin: 12px 0 0; } dd { margin: 0; }
.sum { display: flex; flex-wrap: wrap; gap: 8px 28px; } .sum b { font-size: 20px; margin-right: 6px; }
table { width: 100%; border-collapse: collapse; table-layout: fixed; }
th:nth-child(1) { width: 56px; } th:nth-child(3) { width: 90px; } th:nth-child(4) { width: 72px; } th, td { text-align: left; vertical-align: top; padding: 5px 6px; }
th { font-weight: 600; border-bottom: 1px solid #c2c2c2; } td { border-bottom: 1px solid #e7e7e7; }
td.code { font-family: ui-monospace, Consolas, monospace; white-space: nowrap; } td.n { white-space: nowrap; }
.now { color: #c93334; font-weight: 600; } .gone { color: #0a8a1d; font-weight: 600; }
ul { margin: 4px 0; padding-left: 20px; } small { color: #5f5f5f; }
footer { margin-top: 28px; font-size: 12px; color: #5f5f5f; }
@media print { body { padding: 0; } h2 { break-after: avoid; } tr, h3 { break-inside: avoid; } }
"""


def app_version() -> str:
    try:
        return version("e39diag")
    except PackageNotFoundError:
        return "?"


def _number(value: float, lang: str) -> str:
    text = f"{value:g}"
    return text.replace(".", ",") if lang == "cs" else text


def _when(iso: str | datetime, lang: str) -> str:
    t = iso if isinstance(iso, datetime) else datetime.fromisoformat(iso)
    return t.strftime("%d. %m. %Y %H:%M:%S" if lang == "cs" else "%Y-%m-%d %H:%M:%S")


def _error(text: str, lang: str) -> str:
    return ERRORS_CS.get(text, text) if lang == "cs" else text


def _fault_rows(faults: list[dict], lang: str, t: dict) -> str:
    rows = []
    for f in faults:
        details = [escape(n[lang]) for n in f.get("notes", []) if n]
        for group in f.get("conditions", [])[:3]:
            parts = (f"{c['label'][lang]} {_number(c['value'], lang)} {c['unit'][lang]}".strip() for c in group)
            details.append(f"{t['when']}: {escape(', '.join(parts))}")
        german = [f["label"]["de"], *(n["de"] for n in f.get("notes", []) if n)] if "de" in f["label"] else []
        if german and german != [f["label"][lang], *(n[lang] for n in f.get("notes", []) if n)]:
            details.append(f'<small lang="de">{escape(" · ".join(german))}</small>')
        state = {True: f'<span class="now">{t["now"]}</span>', False: t["stored"]}.get(f.get("present"), "")
        seen = f"{f['count']}×" if f.get("count") else ""
        body = "".join(f"<br>{d}" for d in details)
        rows.append(f'<tr><td class="code">{escape(f["code"])}</td><td><b>{escape(f["label"][lang])}</b>{body}</td>'
                    f'<td class="n">{state}</td><td class="n">{seen}</td></tr>')
    return (f'<table><tr><th>{t["code"]}</th><th>{t["fault"]}</th><th>{t["state"]}</th><th>{t["seen"]}</th></tr>'
            + "".join(rows) + "</table>")


def _unit_name(m: dict, lang: str) -> str:
    variant = f", {escape(m['variant'])}" if m.get("variant") else ""
    return f"{escape(m['name'][lang])} <small>({escape(m['addr'])}{variant})</small>"


def _changes(old: dict, new: dict, lang: str, t: dict) -> str:
    diff = compare(old, new)
    parts = []
    for u in diff["units"]:
        tagged = ([(f, f'<span class="now">{t["new"]}</span>') for f in u["new"]]
                  + [(f, f'<span class="gone">{t["gone"]}</span>') for f in u["gone"]]
                  + [(f, t["stayed"]) for f in u["stayed"]])
        if not tagged:
            continue
        items = []
        for f, tag in tagged:
            label = f.get("label", {}).get(lang, "")
            count = (f" <small>{f['before']}× → {f['count']}×</small>" if "before" in f and f["before"] != f["count"]
                     else "")
            items.append(f"<li><code>{escape(f['code'])}</code> {escape(label)}: {tag}{count}</li>")
        parts.append(f"<h3>{escape(u['name'][lang])}</h3><ul>{''.join(items)}</ul>")
    unread = [u["name"][lang] for u in diff["units"] if not u["readable"]]
    if unread:
        parts.append(f"<p><b>{t['unread']}:</b> {escape(', '.join(unread))}</p>")
    return "".join(parts) or f"<p>{t['noChange']}</p>"


def build(scan: dict, name: str, lang: str = "cs", previous: dict | None = None, tests: dict | None = None,
          simulated: bool = False, created: datetime | None = None) -> str:
    """The report as a complete HTML page.

    previous is an older saved scan to show the changes against, tests a saved
    component test record. Both are left out when they are None.
    """
    t = TEXT[lang]
    units = scan["modules"]
    ok = [m for m in units if m["state"] == "ok"]
    failed = [m for m in units if m["state"] == "failed"]
    silent = [m for m in units if m["state"] == "silent"]
    bad = [m for m in ok if m["faults"]]
    faults = [f for m in bad for f in m["faults"]]

    out = [f'<!DOCTYPE html><html lang="{lang}"><head><meta charset="utf-8">',
           f"<title>{t['title']} {_when(scan['time'], lang)}</title><style>{STYLE}</style></head><body>",
           f"<h1>{t['title']}</h1><p>{t['car']}</p>"]
    if simulated:
        out.append(f'<p class="sim">{t["sim"]}</p>')
    out.append(f"<dl><dt>{t['scanned']}</dt><dd>{_when(scan['time'], lang)}</dd>"
               f"<dt>{t['created']}</dt><dd>{_when(created or datetime.now(), lang)}</dd>"
               f"<dt>{t['app']}</dt><dd>e39diag {escape(app_version())}, {escape(platform.system())}</dd></dl>")

    out.append(f"<h2>{t['summary']}</h2><p class=\"sum\">"
               f"<span><b>{len(ok)}</b>{t['read']}</span><span><b>{len(faults)}</b>{t['faults']}</span>"
               f"<span><b>{sum(1 for f in faults if f.get('present'))}</b>{t['present']}</span>"
               f"<span><b>{len(failed)}</b>{t['failed']}</span><span><b>{len(silent)}</b>{t['silent']}</span></p>")

    if scan.get("cleared"):
        after = {m["addr"]: m for m in units}
        items = []
        for c in scan["cleared"]:
            m = after.get(c["addr"])
            result = (f"{t['notCleared']} ({escape(_error(c['error'], lang))})" if c["error"]
                      else f"{t['before']} {c['before']}, {t['after']} "
                           + (str(len(m["faults"])) if m and m["state"] == "ok" else "?"))
            items.append(f"<li><b>{escape(c['name'][lang])}</b>: {result}</li>")
        out.append(f"<h2>{t['cleared']}</h2><p class=\"soft\">{t['clearedHint']}</p><ul>{''.join(items)}</ul>")

    out.append(f"<h2>{t['byUnit']}</h2>")
    out.extend(f"<h3>{_unit_name(m, lang)}</h3>{_fault_rows(m['faults'], lang, t)}" for m in bad)
    if not bad:
        out.append(f"<p>{t['noFaults']}</p>")
    clean = [m for m in ok if not m["faults"]]
    if clean:
        out.append(f"<h3>{t['clean']}</h3><p>{', '.join(_unit_name(m, lang) for m in clean)}</p>")
    if failed:
        items = "".join(f"<li>{_unit_name(m, lang)}: {escape(_error(m['error'], lang))}</li>" for m in failed)
        out.append(f"<h3>{t['notRead']}</h3><ul>{items}</ul>")
    if silent:
        out.append(f"<h3>{t['noReply']}</h3><p>{escape(', '.join(m['name'][lang] for m in silent))}</p>")

    if previous is not None:
        out.append(f"<h2>{t['changes']} {_when(previous['time'], lang)}</h2>{_changes(previous, scan, lang, t)}")

    if tests and tests.get("results"):
        broken = f'<span class="now">{t["broken"]}</span>'
        items = "".join(f"<li>{escape(r['label'][lang])}: {t['works'] if r['works'] else broken}"
                        f" <small>{_when(r['time'], lang)}</small></li>" for r in tests["results"].values())
        out.append(f"<h2>{t['tests']}</h2><ul>{items}</ul>")

    out.append(f"<footer>{t['source']} {escape(name)}</footer></body></html>")
    return "\n".join(out)
