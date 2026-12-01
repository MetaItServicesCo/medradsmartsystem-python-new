"""A lead: a person or business that may become a customer.

The Leads module stands on its own: a lead links to no facility, request or
invoice, only to the user who added it.
"""
from datetime import datetime

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.orm import relationship

from app.db.base import Base

# Where a lead came from, and where it stands. Stored as these keys; the
# screen shows them as labels (frontend/src/pages/Leads/leadOptions.ts).
LEAD_SOURCES: tuple[str, ...] = (
    "website", "referral", "phone_call", "email", "social_media",
    "trade_show", "walk_in", "advertisement", "other",
)
LEAD_STATUSES: tuple[str, ...] = ("new", "contacted", "qualified", "proposal_sent", "won", "lost")
# Why a lead was lost: one of these, so the reasons can be compared.
LEAD_LOST_REASONS: tuple[str, ...] = ("price", "competitor", "no_budget", "no_response", "not_a_fit", "timing", "other")
# What a won lead was won for: one or more of the modules the work goes to.
# Recorded only; nothing is created in those modules.
LEAD_WON_MODULES: tuple[str, ...] = ("service", "inspection", "sales", "rental")
LEAD_NUMBER_PREFIX = "LEAD-"


def lead_number(lead_id: int) -> str:
    """A lead's number, from its id: given once, never reused, LEAD-000012."""
    return f"{LEAD_NUMBER_PREFIX}{lead_id:06d}"


class Lead(Base):
    __tablename__ = "leads"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(200), nullable=False)
    company = Column(String(200), nullable=True)
    email = Column(String(320), nullable=True)
    phone = Column(String(40), nullable=True)
    source = Column(String(40), nullable=False, index=True)
    # The website a lead came from; kept only while the source is "website".
    source_url = Column(String(500), nullable=True)
    status = Column(String(24), nullable=False, default="new", server_default="new", index=True)
    notes = Column(Text, nullable=True)
    # The outcome, kept only while the lead is won or lost (cleared when it reopens):
    # won: what they asked for, what was won and its value; lost: why, and a note.
    won_enquiry = Column(Text, nullable=True)
    won_item = Column(Text, nullable=True)
    won_value = Column(Numeric(12, 2), nullable=True)
    # The modules it was won for (LEAD_WON_MODULES keys, in that order).
    won_modules = Column(JSON, nullable=True)
    lost_reason = Column(String(40), nullable=True)
    lost_note = Column(Text, nullable=True)
    # When the lead was last marked won or lost.
    closed_at = Column(DateTime, nullable=True)
    created_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    created_by = relationship("User", foreign_keys=[created_by_id])


Index("ix_leads_status_created", Lead.status, Lead.created_at.desc())
