from contextlib import asynccontextmanager
from secrets import compare_digest
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app import config
from app.database import Base, database, engine
from app.models import Lead, SyncLog
from app.schemas import SalesforceLead
from app.services.pipeline import failure, log, process, write_lock
from app.services.salesforce_client import crm


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)
    yield
    engine.dispose()


app = FastAPI(title="Salesforce AI Lead Scoring & Outreach", lifespan=lifespan)
DB = Annotated[Session, Depends(database)]


@app.get("/")
def dashboard():
    return FileResponse(config.ROOT / "app/index.html")


@app.get("/health")
def health(db: DB):
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        raise HTTPException(503, "Database unavailable")
    return {"service": "ok", "database": "ok"}


@app.post("/api/leads/sync")
def sync(db: DB):
    with write_lock:
        try:
            rows = crm.fetch_leads()
            log(db, "fetch")
        except Exception as exc:
            failure(db, "fetch", None, exc)
            raise HTTPException(502, "Lead fetch failed")
        results = [process(db, row) for row in rows]
        return {
            "processed": len(rows),
            "failed": sum("error" in r for r in results),
            "results": results,
        }


@app.post("/webhooks/salesforce/lead")
def webhook(
    payload: SalesforceLead, db: DB, x_webhook_secret: str | None = Header(None)
):
    if config.WEBHOOK_SECRET and not compare_digest(
        (x_webhook_secret or "").encode(), config.WEBHOOK_SECRET.encode()
    ):
        failure(db, "authenticate", None, PermissionError())
        raise HTTPException(401, "Invalid webhook secret")
    with write_lock:
        result = process(db, payload.model_dump(exclude_unset=True), True)
        if "error" in result:
            raise HTTPException(502, result)
        return result


def summary(lead: Lead) -> dict:
    score = lead.scores[0] if lead.scores else None
    return dict(
        id=lead.id,
        name=" ".join(filter(None, [lead.first_name, lead.last_name])),
        company=lead.company.name,
        title=lead.title,
        score=score.score_0_100 if score else None,
        priority_tier=score.priority_tier if score else None,
        draft=lead.drafts[0] if lead.drafts else None,
    )


@app.get("/api/leads")
def leads(db: DB, tier: Literal["Hot", "Warm", "Cold"] | None = None):
    rows = [summary(lead) for lead in db.scalars(select(Lead).order_by(Lead.id))]
    return [r for r in rows if not tier or r["priority_tier"] == tier]


@app.get("/api/leads/{lead_id}")
def detail(lead_id: int, db: DB):
    lead = db.get(Lead, lead_id)
    if not lead:
        raise HTTPException(404, "Lead not found")
    return {
        **{c.name: getattr(lead, c.name) for c in Lead.__table__.columns},
        "company": lead.company,
        "scores": lead.scores,
        "drafts": lead.drafts,
        "logs": lead.logs,
    }


@app.get("/api/sync-logs")
def logs(db: DB, limit: int = Query(100, ge=1, le=500)):
    return list(db.scalars(select(SyncLog).order_by(SyncLog.id.desc()).limit(limit)))
