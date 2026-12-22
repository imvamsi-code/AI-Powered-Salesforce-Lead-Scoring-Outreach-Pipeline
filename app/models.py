from datetime import datetime
from typing import Annotated

from sqlalchemy import DateTime, Enum, ForeignKey, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

PK = Annotated[int, mapped_column(primary_key=True)]
Timestamp = Annotated[
    datetime, mapped_column(DateTime(timezone=True), server_default=func.now())
]
LeadKey = Annotated[int, mapped_column(ForeignKey("leads.id"), index=True)]


class Company(Base):
    __tablename__ = "companies"
    id: Mapped[PK]
    name: Mapped[str] = mapped_column(unique=True)
    industry: Mapped[str]
    size: Mapped[int]
    created_at: Mapped[Timestamp]


class Lead(Base):
    __tablename__ = "leads"
    id: Mapped[PK]
    salesforce_lead_id: Mapped[str] = mapped_column(unique=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"))
    company: Mapped[Company] = relationship(lazy="joined")
    first_name: Mapped[str | None]
    last_name: Mapped[str]
    email: Mapped[str | None]
    title: Mapped[str | None]
    lead_source: Mapped[str | None]
    status: Mapped[str | None]
    annual_revenue: Mapped[float]
    website_visits: Mapped[int]
    email_opens: Mapped[int]
    last_synced_at: Mapped[Timestamp]
    created_at: Mapped[Timestamp]
    updated_at: Mapped[Timestamp] = mapped_column(onupdate=func.now())
    scores: Mapped[list["LeadScore"]] = relationship(
        order_by="LeadScore.id.desc()", lazy="selectin"
    )
    drafts: Mapped[list["OutreachDraft"]] = relationship(
        order_by="OutreachDraft.id.desc()", lazy="selectin"
    )
    logs: Mapped[list["SyncLog"]] = relationship(order_by="SyncLog.id.desc()")


class LeadScore(Base):
    __tablename__ = "lead_scores"
    id: Mapped[PK]
    lead_id: Mapped[LeadKey]
    conversion_probability: Mapped[float]
    score_0_100: Mapped[int]
    priority_tier: Mapped[str] = mapped_column(Enum("Hot", "Warm", "Cold", name="tier"))
    model_version: Mapped[str]
    scored_at: Mapped[Timestamp]
    input_snapshot: Mapped[str]
    synced: Mapped[bool] = mapped_column(default=False)


class OutreachDraft(Base):
    __tablename__ = "outreach_drafts"
    id: Mapped[PK]
    lead_id: Mapped[LeadKey]
    score_id: Mapped[int] = mapped_column(ForeignKey("lead_scores.id"), unique=True)
    subject: Mapped[str]
    body: Mapped[str]
    salesforce_task_id: Mapped[str | None]
    generated_by: Mapped[str]
    status: Mapped[str] = mapped_column(
        Enum("Drafted", "Synced", "Failed", name="draft_status")
    )
    created_at: Mapped[Timestamp]


class SyncLog(Base):
    __tablename__ = "sync_logs"
    id: Mapped[PK]
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id"), index=True)
    direction: Mapped[str] = mapped_column(
        Enum("Inbound", "Outbound", name="direction")
    )
    event_type: Mapped[str]
    status: Mapped[str]
    error_message: Mapped[str | None]
    created_at: Mapped[Timestamp]
