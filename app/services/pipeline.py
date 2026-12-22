import json
import logging
from datetime import UTC, datetime
from threading import Lock

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import config
from app.models import Company, Lead, LeadScore, OutreachDraft, SyncLog
from app.schemas import SalesforceLead
from app.services.gemini_outreach import generate
from app.services.salesforce_client import crm
from ml.predictor import artifact, predict_lead

# Serialize writes to the demo JSON file and duplicate deliveries in one worker.
write_lock = Lock()


def log(
    db: Session, event: str, lead_id: int | None = None, error: Exception | None = None
) -> None:
    message = type(error).__name__ if error else None
    if isinstance(error, httpx.HTTPStatusError):
        message = f"HTTP {error.response.status_code}"
    db.add(
        SyncLog(
            lead_id=lead_id,
            event_type=event,
            direction="Outbound"
            if event in {"generate", "task", "write_score"}
            else "Inbound",
            status="Failed" if error else "Success",
            error_message=message,
        )
    )
    db.commit()


def failure(db: Session, event: str, lead_id: int | None, error: Exception) -> None:
    db.rollback()
    try:
        log(db, event, lead_id, error)
    except Exception:
        db.rollback()
        logging.error("Cannot persist %s failure", event)


def ingest(db: Session, p: SalesforceLead) -> Lead:
    lead = db.scalar(select(Lead).filter_by(salesforce_lead_id=p.Id))
    if lead is None:
        lead = Lead(salesforce_lead_id=p.Id)
    company = db.scalar(select(Company).filter_by(name=p.Company))
    if company is None:
        company = Company(name=p.Company, industry="Unknown", size=0)
    if p.Industry:
        company.industry = p.Industry
    if p.NumberOfEmployees is not None:
        company.size = p.NumberOfEmployees
    lead.company = company
    for key, attr in {
        "FirstName": "first_name",
        "LastName": "last_name",
        "Email": "email",
        "Title": "title",
        "LeadSource": "lead_source",
        "Status": "status",
        "AnnualRevenue": "annual_revenue",
        "WebsiteVisits__c": "website_visits",
        "EmailOpens__c": "email_opens",
    }.items():
        if key in p.model_fields_set or lead.id is None:
            value = getattr(p, key)
            if key in {"AnnualRevenue", "WebsiteVisits__c", "EmailOpens__c"}:
                value = value or 0
            setattr(lead, attr, value)
    lead.last_synced_at = datetime.now(UTC)
    db.add(lead)
    db.flush()
    return lead


def process(db: Session, row: dict, webhook: bool = False) -> dict:
    event = "validate"
    lead_id = None
    draft = None
    try:
        p = SalesforceLead.model_validate(row)
        event = "upsert"
        if webhook:
            crm.mirror_webhook(p.model_dump(exclude_unset=True))
        lead = ingest(db, p)
        log(db, event, lead.id)
        lead_id = lead.id
        event = "score"
        features = dict(
            industry=lead.company.industry,
            company_size=lead.company.size,
            lead_source=lead.lead_source or "Other",
            annual_revenue=float(lead.annual_revenue),
            website_visits=lead.website_visits,
            email_opens=lead.email_opens,
            title=lead.title or "",
        )
        snapshot = json.dumps(features, sort_keys=True)
        version = artifact()["version"]
        score = db.scalar(
            select(LeadScore)
            .filter_by(lead_id=lead_id)
            .order_by(LeadScore.id.desc())
            .limit(1)
        )
        if (
            not score
            or score.input_snapshot != snapshot
            or score.model_version != version
        ):
            score = LeadScore(
                lead_id=lead_id,
                input_snapshot=snapshot,
                model_version=version,
                **predict_lead(features),
            )
            db.add(score)
            log(db, event, lead_id)
        event = "write_score"
        if not score.synced:
            crm.update_lead_score(p.Id, score.score_0_100, score.priority_tier)
            score.synced = True
            log(db, event, lead_id)
        if score.priority_tier == "Hot":
            event = "generate"
            draft = db.scalar(select(OutreachDraft).filter_by(score_id=score.id))
            if draft is None:
                email = generate(
                    dict(
                        name=lead.first_name or lead.last_name,
                        company=lead.company.name,
                        industry=lead.company.industry,
                        role=lead.title,
                        visits=lead.website_visits,
                        opens=lead.email_opens,
                    )
                )
                draft = OutreachDraft(
                    lead_id=lead_id,
                    score_id=score.id,
                    generated_by="Mock" if config.MOCK_GEMINI else "Gemini",
                    status="Drafted",
                    **email.model_dump(),
                )
                db.add(draft)
                log(db, event, lead_id)
            if not draft.salesforce_task_id:
                event = "task"
                draft.salesforce_task_id = crm.create_outreach_task(
                    p.Id, draft.subject, draft.body
                )
                draft.status = "Synced"
                log(db, event, lead_id)
        return dict(lead_id=lead_id, tier=score.priority_tier, score=score.score_0_100)
    except Exception as exc:
        if event == "task" and draft is not None and db.is_active:
            draft.status = "Failed"
            try:
                db.commit()
            except Exception:
                db.rollback()
        failure(db, event, lead_id, exc)
        return dict(lead_id=lead_id, error=event)
