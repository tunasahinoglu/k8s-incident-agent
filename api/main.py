import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import BackgroundTasks, Body, FastAPI, Form, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from agent import db, events, metrics
from agent.config import get_settings
from agent.graph import init_checkpointer
from agent.logs import setup_logging
from agent.runner import resume_after_approval, run_investigation
from agent.schemas import EXECUTABLE_ACTIONS, Alert, ApprovalDecision
from eval.compare import load_reports

setup_logging()
logger = logging.getLogger(__name__)
BASE_DIR = Path(__file__).parent
TERMINAL_STATUSES = {"resolved", "rejected", "failed"}
EXECUTABLE_ACTION_NAMES = {action.value for action in EXECUTABLE_ACTIONS}


@asynccontextmanager
async def lifespan(app: FastAPI):
    get_settings()  # fail at startup, not on the first alert, if the config is wrong
    db.init_schema()
    init_checkpointer()
    yield


app = FastAPI(title="k8s-incident-agent", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=BASE_DIR / "templates")


def format_seconds(value: float | None) -> str:
    if value is None:
        return "-"
    return f"{value:.0f}s" if value < 120 else f"{value / 60:.1f}m"


templates.env.filters["seconds"] = format_seconds
templates.env.filters["json_inline"] = lambda value: json.dumps(value)


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok"}


@app.get("/metrics")
def prometheus_metrics() -> Response:
    payload, media_type = metrics.render_metrics()
    return Response(content=payload, media_type=media_type)


@app.post("/webhook/alertmanager")
def alertmanager_webhook(background_tasks: BackgroundTasks, payload: dict = Body(...)) -> dict:
    settings = get_settings()
    created, duplicates, resolved = [], 0, 0
    for raw_alert in payload.get("alerts", []):
        alert = Alert.from_alertmanager(raw_alert)
        # Also drops alerts without a namespace, such as the Watchdog heartbeat.
        if alert.namespace != settings.target_namespace:
            continue
        if raw_alert.get("status") == "resolved":
            resolved += db.resolve_open_incidents(alert.fingerprint)
            continue
        incident_id = db.create_incident(alert, settings)
        if incident_id is None:
            duplicates += 1
            continue
        logger.info("incident %d created for %s", incident_id, alert.fingerprint)
        metrics.record_incident_status("investigating")
        background_tasks.add_task(run_investigation, incident_id)
        created.append(incident_id)
    return {"created": created, "duplicates": duplicates, "resolved": resolved}


@app.get("/")
def home() -> RedirectResponse:
    return RedirectResponse("/incidents")


@app.get("/incidents", response_class=HTMLResponse)
def incidents_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request, "incidents.html", {"incidents": db.list_incidents()})


@app.get("/eval", response_class=HTMLResponse)
def eval_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request, "eval.html", {"reports": load_reports()})


@app.get("/incidents/{incident_id}", response_class=HTMLResponse)
def incident_page(request: Request, incident_id: int) -> HTMLResponse:
    return templates.TemplateResponse(request, "incident.html", incident_context(incident_id))


@app.get("/incidents/{incident_id}/body", response_class=HTMLResponse)
def incident_body(request: Request, incident_id: int) -> HTMLResponse:
    """Partial HTML fragment fetched via HTMX whenever an SSE update arrives."""
    return templates.TemplateResponse(request, "_incident_body.html", incident_context(incident_id))


@app.get("/incidents/{incident_id}/events")
async def incident_events(incident_id: int) -> StreamingResponse:
    """Live Server-Sent Events stream for one incident."""
    incident = db.get_incident(incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="incident not found")

    async def stream() -> AsyncIterator[str]:
        if incident["status"] in TERMINAL_STATUSES:
            yield "event: done\ndata: terminal\n\n"
            return
        async for event_name in events.subscribe(incident_id):
            if event_name == "heartbeat":
                yield ": keepalive\n\n"
                continue
            yield f"event: update\ndata: {event_name}\n\n"
            current = db.get_incident(incident_id)
            if current and current["status"] in TERMINAL_STATUSES:
                yield "event: done\ndata: terminal\n\n"
                return

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# Auth seam: add a FastAPI dependency (for example Depends(require_operator)) to the two
# routes below when moving beyond a local single-user lab.


@app.post("/incidents/{incident_id}/approve")
def approve_incident(
    incident_id: int,
    background_tasks: BackgroundTasks,
    action_index: int = Form(0),
    comment: str = Form(""),
) -> RedirectResponse:
    incident = db.get_incident(incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="incident not found")
    if incident["status"] != "awaiting_approval":
        raise HTTPException(
            status_code=409, detail=f"incident is {incident['status']}, not awaiting approval"
        )

    decision = ApprovalDecision(decision="approve", action_index=action_index, comment=comment.strip())
    # Record immediately so a second click cannot double-submit while the background task resumes.
    db.save_approval(incident_id, decision)
    events.publish(incident_id, "approval:approve")
    background_tasks.add_task(resume_after_approval, incident_id, decision)
    return RedirectResponse(f"/incidents/{incident_id}", status_code=303)


@app.post("/incidents/{incident_id}/reject")
def reject_incident(
    incident_id: int,
    background_tasks: BackgroundTasks,
    comment: str = Form(""),
) -> RedirectResponse:
    incident = db.get_incident(incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="incident not found")
    if incident["status"] != "awaiting_approval":
        raise HTTPException(
            status_code=409, detail=f"incident is {incident['status']}, not awaiting approval"
        )

    decision = ApprovalDecision(decision="reject", action_index=0, comment=comment.strip())
    db.save_approval(incident_id, decision)
    events.publish(incident_id, "approval:reject")
    background_tasks.add_task(resume_after_approval, incident_id, decision)
    return RedirectResponse(f"/incidents/{incident_id}", status_code=303)


def incident_context(incident_id: int) -> dict:
    incident = db.get_incident(incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="incident not found")
    return {
        "incident": incident,
        "tool_calls": db.list_tool_calls(incident_id),
        "executable_actions": EXECUTABLE_ACTION_NAMES,
        "terminal_statuses": TERMINAL_STATUSES,
    }
