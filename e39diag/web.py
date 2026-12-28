"""Local web app. Serves only this computer (127.0.0.1) and works offline."""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import drive, health, language
from .chassis import CHANNELS as CHASSIS
from .compare import compare
from .components import COMPONENTS
from .modules import CLEAR_VARIANTS
from .session import CYLINDERS, DEFAULT_CHANNELS, ERRORS, Session

STATIC = Path(__file__).parent / "static"


class Pages(StaticFiles):
    """The browser asks every time whether a file has changed, so an updated app never shows an old page."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


class Channels(BaseModel):
    names: list[str]


class CylinderTest(BaseModel):
    on: bool


class ClearRequest(BaseModel):
    units: list[str]  # addresses as the scan reports them, e.g. "5B"


class ComponentTest(BaseModel):
    key: str


class ComponentResult(BaseModel):
    key: str
    works: bool


class RecordingStart(BaseModel):
    lang: str = "en"


class ReportRequest(BaseModel):
    lang: str = "cs"
    against: str | None = None  # the earlier scan to compare with; the one before the newest when left out


def from_app(x_e39diag: str | None = Header(None)) -> None:
    """Other websites cannot send this header, so they cannot control the app."""
    if x_e39diag != "1":
        raise HTTPException(403, "missing X-E39diag header")


def create_app(session: Session) -> FastAPI:
    closing = asyncio.Event()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        session.start()
        yield
        closing.set()
        await asyncio.to_thread(session.stop)

    app = FastAPI(title="e39diag", lifespan=lifespan)
    app.state.session = session
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])

    @app.get("/api/definitions")
    def definitions():
        return {
            "language": language.detect(),
            "measurements": [{"name": m.name, "label": m.label, "unit": m.unit}
                             for m in session.defs.measurements.values()],
            "defaults": [n for n in DEFAULT_CHANNELS if n in session.defs.measurements],
            "cylinders": CYLINDERS,
            "health": [n for n in health.CHANNELS if n in session.defs.measurements],
            "chassis": [{"name": c.name, "label": c.label, "unit": c.unit, "switch": c.switch} for c in CHASSIS.values()],
            "components": [{"key": c.key, "addr": f"{c.addr:02X}", "label": c.label, "expect": c.expect}
                           for c in COMPONENTS.values()],
            "recordings": str(session.recordings.resolve()),
            "clearable": {f"{a:02X}": v for a, v in CLEAR_VARIANTS.items()},
        }

    @app.get("/api/status")
    def status():
        return session.status()

    @app.get("/api/log")
    def comm_log():
        return PlainTextResponse(session.comm_log(), headers={
            "Content-Disposition": 'attachment; filename="e39diag-log.txt"'})

    @app.get("/api/events")
    async def events():
        async def stream():
            seq = 0
            while not closing.is_set():
                seq, samples = session.samples_since(seq)
                yield f"data: {json.dumps({'status': session.status(), 'samples': samples})}\n\n"
                await asyncio.to_thread(session.wait, 1.0)
        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store"})

    @app.post("/api/channels", dependencies=[Depends(from_app)])
    def channels(body: Channels):
        return {"selected": session.select(body.names)}

    @app.post("/api/faults", dependencies=[Depends(from_app)])
    def faults():
        try:
            return {"faults": [f.describe(session.defs) for f in session.faults()]}
        except (*ERRORS, TimeoutError) as e:
            raise HTTPException(503, str(e) or "the car did not answer in time") from e

    @app.post("/api/cylinder-test", dependencies=[Depends(from_app)])
    def cylinder_test(body: CylinderTest):
        try:
            session.set_cylinder_test(body.on)
        except (*ERRORS, TimeoutError) as e:
            raise HTTPException(503, str(e) or "the car did not answer in time") from e
        return session.status()

    @app.post("/api/scan", dependencies=[Depends(from_app)])
    def scan():
        try:
            return session.scan()
        except (*ERRORS, TimeoutError) as e:
            raise HTTPException(503, str(e) or "the car did not answer in time") from e

    @app.post("/api/clear", dependencies=[Depends(from_app)])
    def clear(body: ClearRequest):
        """Clears only the units named here. An empty list is an error, never "everything"."""
        try:
            return session.clear_faults([int(u, 16) for u in body.units])
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        except (*ERRORS, TimeoutError) as e:
            raise HTTPException(503, str(e) or "the car did not answer in time") from e

    @app.get("/api/scan")
    def last_scan():
        return session.last_scan()

    @app.post("/api/test", dependencies=[Depends(from_app)])
    def start_test(body: ComponentTest):
        if body.key not in COMPONENTS:
            raise HTTPException(404, "no such component")
        try:
            session.start_test(body.key)
        except ERRORS as e:
            raise HTTPException(503, str(e)) from e
        return session.status()

    @app.delete("/api/test", dependencies=[Depends(from_app)])
    def stop_test():
        session.stop_test()
        return session.status()

    @app.post("/api/test/result", dependencies=[Depends(from_app)])
    def test_result(body: ComponentResult):
        if body.key not in COMPONENTS:
            raise HTTPException(404, "no such component")
        session.set_result(body.key, body.works)
        return session.status()

    @app.get("/api/scans")
    def scans():
        return [{"name": name, "time": s["time"], "cleared": bool(s.get("cleared")),
                 "faults": sum(len(m["faults"]) for m in s["modules"])} for name, s in session.saved_scans().items()]

    @app.get("/api/scans/compare")
    def compare_scans(a: str, b: str):
        """The order does not matter, the older one is always taken as the first."""
        saved = session.saved_scans()
        if a not in saved or b not in saved:
            raise HTTPException(404, "no such scan")
        return compare(*(saved[name] for name in sorted((a, b))))

    @app.post("/api/report", dependencies=[Depends(from_app)])
    def save_report(body: ReportRequest):
        try:
            return {"name": session.save_report(body.lang if body.lang in ("en", "cs") else "cs", body.against)}
        except (ValueError, KeyError) as e:
            raise HTTPException(404, "no such scan") from e

    @app.get("/api/reports/{name}")
    def saved_report(name: str):
        known = {f.name: f for f in session.reports.glob("*.html")}
        if name not in known:
            raise HTTPException(404, "no such report")
        return HTMLResponse(known[name].read_text(encoding="utf-8"))

    @app.post("/api/recording", dependencies=[Depends(from_app)])
    def start_recording(body: RecordingStart):
        session.start_recording(body.lang if body.lang in ("en", "cs") else "en")
        return session.status()

    @app.delete("/api/recording", dependencies=[Depends(from_app)])
    def stop_recording():
        return {"file": session.stop_recording()}

    @app.get("/api/recordings")
    def recordings():
        files = sorted(session.recordings.glob("*.csv"), reverse=True)
        return [{"name": f.name, "size": f.stat().st_size} for f in files]

    @app.get("/api/recordings/{name}")
    def recording(name: str):
        known = {f.name: f for f in session.recordings.glob("*.csv")}
        if name not in known:
            raise HTTPException(404, "no such recording")
        return FileResponse(known[name], media_type="text/csv", filename=name)

    @app.get("/api/health")
    def engine_health(recording: str | None = None):
        """The last minutes of live values, or a recording when one is named."""
        if recording is None:
            return {"checks": health.evaluate(health.from_samples(session.samples_since(0)[1]), live=True), "curve": []}
        known = {f.name: f for f in session.recordings.glob("*.csv")}
        if recording not in known:
            raise HTTPException(404, "no such recording")
        rows = health.read_recording(known[recording], session.defs)
        return {"checks": health.evaluate(rows), "curve": health.curve(rows)}

    @app.get("/api/drive")
    def drive_analysis(recording: str):
        """What a recorded drive says about the heating and the fuel feed pressure."""
        known = {f.name: f for f in session.recordings.glob("*.csv")}
        if recording not in known:
            raise HTTPException(404, "no such recording")
        return drive.analyse(drive.read(known[recording], session.defs))

    app.mount("/", Pages(directory=STATIC, html=True))
    return app
