"""Diagnostic report made from saved scans."""

import json
from datetime import datetime

from fastapi.testclient import TestClient

from e39diag import report
from e39diag.web import create_app
from test_app import APP, make_session


def text(cs, en=None):
    return {"cs": cs, "en": en or cs, "de": cs}


def fault(code, label, present=False, count=1, notes=(), conditions=()):
    return {"code": code, "label": label, "present": present, "count": count,
            "notes": list(notes), "conditions": list(conditions)}


def unit(addr, name, state="ok", variant="", faults=(), error=""):
    return {"addr": addr, "name": {"cs": name, "en": name}, "state": state, "variant": variant,
            "faults": list(faults), "error": error}


BEFORE = {"time": "2026-12-20T14:23:13", "modules": [
    unit("12", "Motor", variant="DDE40KW0", faults=[fault("3505", text("Snímač plnicího tlaku"))]),
    unit("D0", "Světla", variant="LCM_III", faults=[fault("28", text("Snímač oleje"))]),
]}
AFTER = {"time": "2026-12-20T17:28:55", "modules": [
    unit("12", "Motor", variant="DDE40KW0", faults=[
        fault("3505", text("Snímač plnicího tlaku"), present=True, count=3,
              notes=[text("Signál mimo rozsah")],
              conditions=[[{"label": text("Otáčky"), "value": 812.5, "unit": {"cs": "ot/min", "en": "rpm"}}]]),
        fault("0404", {"cs": "<Ventil> & spol.", "en": "Valve", "de": "Ventil"})]),
    unit("D0", "Světla", variant="LCM_III"),
    unit("56", "ABS / DSC", state="failed", error="no reply from module"),
    unit("AC", "Vzduchové pérování", state="silent"),
]}


def test_report_lists_faults_units_and_changes():
    page = report.build(AFTER, "2026-12-20_17-28-55", "cs", previous=BEFORE, created=datetime(2026, 12, 22, 9, 0))
    assert page.startswith("<!DOCTYPE html>") and "<script" not in page
    assert "20. 12. 2026 17:28:55" in page and "22. 12. 2026 09:00:00" in page
    assert "Snímač plnicího tlaku" in page and "Signál mimo rozsah" in page
    assert "Otáčky 812,5 ot/min" in page and "3×" in page and "aktivní" in page
    assert "&lt;Ventil&gt; &amp; spol." in page and "<Ventil>" not in page
    assert "jednotka neodpověděla" in page and "Vzduchové pérování" in page
    assert "Změny oproti čtení 20. 12. 2026 14:23:13" in page
    assert "Snímač oleje: <span class=\"gone\">zmizela</span>" in page
    assert "1× → 3×" in page
    assert "Simulátor" not in page


def test_report_in_english_without_a_previous_scan():
    page = report.build(AFTER, "x", "en", simulated=True)
    assert 'lang="en"' in page and "Diagnostic report" in page and "no reply from module" in page
    assert "Changes since" not in page and "Simulator" in page


def test_clearing_and_component_test_are_included():
    cleared = AFTER | {"cleared": [
        {"addr": "D0", "name": {"cs": "Světla", "en": "Lights"}, "before": 1, "error": ""},
        {"addr": "56", "name": {"cs": "ABS / DSC", "en": "ABS / DSC"}, "before": 0,
         "error": "could not be read, so it was not cleared"}]}
    tests = {"results": {"rear": {"label": {"cs": "Vyhřívání zadního skla", "en": "Rear window heating"},
                                  "works": False, "time": "2026-12-20T17:35:00"}}}
    page = report.build(cleared, "x", "cs", tests=tests)
    assert "Výsledek mazání" in page and "chyb před mazáním 1, po mazání 0" in page
    assert "nesmazáno (jednotku nelze načíst, proto nebyla mazána)" in page
    assert "Vyhřívání zadního skla" in page and "nefunguje" in page


def save(folder, name, data):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def test_report_is_saved_and_served(tmp_path):
    session = make_session(tmp_path)
    with TestClient(create_app(session)) as c:
        assert c.post("/api/report", json={}).status_code == 403
        assert c.post("/api/report", headers=APP, json={}).status_code == 404  # nothing read yet
        save(session.scans, "2026-12-20_14-23-13", BEFORE)
        save(session.scans, "2026-12-20_17-28-55", AFTER)
        save(session.tests, "2026-12-19_10-00-00", {"results": {"old": {
            "label": text("Starý test"), "works": True, "time": "2026-12-19T10:00:00"}}})

        name = c.post("/api/report", headers=APP, json={"lang": "cs"}).json()["name"]
        assert name == "2026-12-20_17-28-55_cs.html"
        assert (session.reports / name).exists()
        page = c.get(f"/api/reports/{name}").text
        assert "Změny oproti čtení 20. 12. 2026 14:23:13" in page
        assert "Starý test" not in page  # from another day
        assert "Simulátor" in page

        assert c.post("/api/report", headers=APP, json={"against": "nope"}).status_code == 404
        assert c.get("/api/reports/..%2fscans%2fx.html").status_code == 404
