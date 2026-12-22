"""A quotation for service or inspection work, made before there is any request.

It stands on its own: lines typed by staff, priced and taxed when saved, sent
to the customer by email or link, viewed and saved as a PDF there, where the
customer can accept it or ask for changes. It creates nothing else and is paid
for nowhere; the work it quotes is booked as usual.
"""
from datetime import datetime

from sqlalchemy import JSON, Boolean, Column, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, false
from sqlalchemy.orm import relationship

from app.db.base import Base

# The kind of work quoted, and its number's prefix: QT-SVC-000001, QT-INSP-000001.
QUOTATION_PREFIXES = {"service": "QT-SVC-", "inspection": "QT-INSP-"}


class CustomerQuotation(Base):
    __tablename__ = "customer_quotations"

    id = Column(Integer, primary_key=True, index=True)
    kind = Column(String(16), nullable=False, index=True)
    quotation_number = Column(String(32), nullable=False, unique=True, index=True)
    facility_id = Column(Integer, ForeignKey("facilities.id", ondelete="SET NULL"), nullable=True, index=True)
    customer_name = Column(String(200), nullable=False)
    customer_email = Column(String(320), nullable=True)
    customer_phone = Column(String(40), nullable=True)
    customer_address = Column(Text, nullable=True)
    notes = Column(Text, nullable=True)
    valid_until = Column(Date, nullable=True)
    # [{item_type: part|labor|other, description, quantity, unit_price, total}], to the cent.
    line_items = Column(JSON, nullable=False, default=list)
    subtotal = Column(Numeric(10, 2), nullable=False, default=0)
    tax_rate = Column(Numeric(5, 2), nullable=False, default=0)
    # Staff took the tax off this quotation, whatever the facility.
    no_tax = Column(Boolean, nullable=False, default=False, server_default=false())
    tax_amount = Column(Numeric(10, 2), nullable=False, default=0)
    total_amount = Column(Numeric(10, 2), nullable=False, default=0)
    created_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    # The customer's link: found by its hash only, as an invoice's is.
    public_link_nonce = Column(String(64), nullable=True)
    public_link_hash = Column(String(64), nullable=True, unique=True, index=True)
    public_link_expires_at = Column(DateTime, nullable=True)
    public_link_sent_at = Column(DateTime, nullable=True)
    public_link_email = Column(String(320), nullable=True)
    # The customer's answer through the link: "accepted" or "changes_requested",
    # who gave it and when. Cleared when staff change what the customer sees.
    response_status = Column(String(24), nullable=True)
    response_name = Column(String(200), nullable=True)
    response_email = Column(String(320), nullable=True)
    response_message = Column(Text, nullable=True)
    responded_at = Column(DateTime, nullable=True)

    facility = relationship("Facility")
    created_by = relationship("User", foreign_keys=[created_by_id])
