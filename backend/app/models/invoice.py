from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Integer,
    String,
    Text,
    DateTime,
    ForeignKey,
    Enum as SQLEnum,
    Numeric,
    Date,
    Index,
    UniqueConstraint,
    JSON,
)
from sqlalchemy.orm import relationship
from datetime import datetime
import enum
from app.db.base import Base
from app.utils.payment_data_security import EncryptedPaymentReference

class InvoiceStatus(str, enum.Enum):
    PENDING = "pending"
    PARTIALLY_PAID = "partially_paid"
    PAID = "paid"
    OVERDUE = "overdue"
    CANCELLED = "cancelled"

class InvoiceType(str, enum.Enum):
    SERVICE = "service"
    INSPECTION = "inspection"
    SALES = "sales"
    RENTAL = "rental"

class Invoice(Base):
    __tablename__ = "invoices"
    __table_args__ = (
        Index("ix_invoices_type_created", "invoice_type", "created_at"),
        Index("ix_invoices_facility_type_created", "facility_id", "invoice_type", "created_at"),
        Index("ix_invoices_type_approval_created", "invoice_type", "billing_approval_status", "created_at"),
        Index("ix_invoices_type_status_created", "invoice_type", "status", "created_at"),
        Index("ix_invoices_type_issue", "invoice_type", "issue_date"),
        UniqueConstraint("rental_id", "rental_period_number", name="uq_invoice_rental_period"),
    )
    
    id = Column(Integer, primary_key=True, index=True)
    invoice_number = Column(String, unique=True, nullable=False, index=True)
    invoice_type = Column(SQLEnum(InvoiceType), nullable=False)
    customer_name = Column(String, nullable=False)
    customer_email = Column(String, nullable=False)
    customer_phone = Column(String, nullable=True)
    customer_address = Column(Text, nullable=True)
    facility_id = Column(Integer, ForeignKey("facilities.id"), nullable=True)
    service_request_id = Column(Integer, ForeignKey("service_requests.id"), nullable=True)
    inspection_id = Column(Integer, ForeignKey("inspections.id"), nullable=True)
    inspection_batch_id = Column(Integer, ForeignKey("inspection_batches.id"), nullable=True, index=True)
    rental_id = Column(Integer, ForeignKey("rentals.id"), nullable=True)
    # Immutable rental-cycle identity. This makes recurring generation
    # idempotent even when schedulers overlap or retry after a process failure.
    rental_period_number = Column(Integer, nullable=True)
    rental_period_start = Column(Date, nullable=True)
    rental_period_end = Column(Date, nullable=True)
    payment_attempt_count = Column(Integer, nullable=False, default=0)
    last_payment_attempt_at = Column(DateTime, nullable=True)
    next_payment_retry_at = Column(DateTime, nullable=True, index=True)
    sales_quotation_id = Column(Integer, ForeignKey("sales_quotations.id"), nullable=True)
    subtotal = Column(Numeric(10, 2), nullable=False)
    tax_amount = Column(Numeric(10, 2), default=0)
    discount_amount = Column(Numeric(10, 2), default=0)
    total_amount = Column(Numeric(10, 2), nullable=False)
    amount_paid = Column(Numeric(10, 2), default=0)
    refunded_amount = Column(Numeric(10, 2), default=0, nullable=False)
    # The card processing fee added when the invoice was paid by card. Part of
    # total_amount and amount_paid, so the invoice reconciles; never counted as
    # payment toward what the invoice itself charges for.
    card_fee_amount = Column(Numeric(10, 2), default=0, nullable=False, server_default="0")
    refund_status = Column(String, default="none", nullable=False)
    balance_due = Column(Numeric(10, 2), nullable=False)
    status = Column(SQLEnum(InvoiceStatus), default=InvoiceStatus.PENDING)
    issue_date = Column(Date, nullable=False)
    due_date = Column(Date, nullable=False)
    payment_terms = Column(String, nullable=True)
    payment_method = Column(String, nullable=True)
    notes = Column(Text, nullable=True)
    # What the Notes box on the customer's copy and link says; separate from notes,
    # which hold the invoice's description and Billing's edits. Null on a sales
    # invoice: its quotation's notes are shown until Billing writes its own.
    document_notes = Column(Text, nullable=True)
    billing_approval_status = Column(String, nullable=False, default="pending", index=True)
    approved_for_billing_by_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    approved_for_billing_at = Column(DateTime, nullable=True)
    approved_total_amount = Column(Numeric(10, 2), nullable=True)
    approval_invalidated_at = Column(DateTime, nullable=True)
    # Service invoices: the diagnosis and work done as issued, and the link the
    # customer views and pays it through. The token itself is never stored; only
    # its hash, and the nonce it is derived from so the same link can be shown again.
    service_work_entries = Column(JSON, nullable=True)
    public_link_nonce = Column(String(64), nullable=True)
    public_link_hash = Column(String(64), nullable=True, unique=True, index=True)
    public_link_expires_at = Column(DateTime, nullable=True)
    public_link_sent_at = Column(DateTime, nullable=True)
    public_link_email = Column(String(320), nullable=True)
    # The bulk invoice it is paid through, if any (see app.models.bulk_invoice).
    bulk_invoice_id = Column(Integer, ForeignKey("bulk_invoices.id", ondelete="SET NULL"), nullable=True, index=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    facility = relationship("Facility")
    service_request = relationship("ServiceRequest")
    inspection = relationship("Inspection")
    inspection_batch = relationship("InspectionBatch")
    rental = relationship("Rental", foreign_keys=[rental_id])
    sales_quotation = relationship("SalesQuotation", foreign_keys=[sales_quotation_id])
    approved_for_billing_by = relationship("User", foreign_keys=[approved_for_billing_by_id])
    transactions = relationship("InvoiceTransaction", back_populates="invoice", cascade="all, delete-orphan", order_by="InvoiceTransaction.created_at.desc()")
    receipt_deliveries = relationship("PaymentReceiptDelivery", back_populates="invoice", cascade="all, delete-orphan")
    payment_proofs = relationship("PaymentProof", back_populates="invoice", cascade="all, delete-orphan")
    bulk_invoice = relationship("BulkInvoice", back_populates="invoices")


class InvoiceTransaction(Base):
    __tablename__ = "invoice_transactions"

    id = Column(Integer, primary_key=True, index=True)
    invoice_id = Column(Integer, ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False, index=True)
    facility_id = Column(Integer, ForeignKey("facilities.id"), nullable=True, index=True)
    transaction_type = Column(String, nullable=False, index=True)
    amount = Column(Numeric(10, 2), default=0)
    payment_method = Column(String, nullable=True)
    # PCI-safe presentation metadata only. Full card numbers, CVVs, and
    # provider source tokens must never be stored on an invoice transaction.
    card_brand = Column(String(40), nullable=True)
    card_last4 = Column(String(4), nullable=True)
    reference_number = Column(String, nullable=True, index=True)
    description = Column(Text, nullable=True)
    created_by_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)

    invoice = relationship("Invoice", back_populates="transactions")
    facility = relationship("Facility")
    created_by = relationship("User")


class PaymentReceiptDelivery(Base):
    """Durable delivery state for a payment receipt.

    A payment is committed independently from SMTP delivery. The unique payment
    reference prevents normal request retries, Square webhooks, and the recurring
    worker from queueing the same receipt more than once.
    """
    __tablename__ = "payment_receipt_deliveries"
    __table_args__ = (
        UniqueConstraint("invoice_id", "payment_reference", name="uq_receipt_invoice_payment"),
        Index("ix_receipt_delivery_due", "status", "next_attempt_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    invoice_id = Column(Integer, ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False, index=True)
    payment_reference = Column(String(255), nullable=False)
    recipients = Column(JSON, nullable=False, default=list)
    amount = Column(Numeric(10, 2), nullable=False)
    payment_method = Column(String(64), nullable=True)
    card_brand = Column(String(40), nullable=True)
    card_last4 = Column(String(4), nullable=True)
    status = Column(String(24), nullable=False, default="pending", index=True)
    attempt_count = Column(Integer, nullable=False, default=0)
    next_attempt_at = Column(DateTime, nullable=True, index=True)
    last_error = Column(Text, nullable=True)
    sent_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    invoice = relationship("Invoice", back_populates="receipt_deliveries")


class PaymentProof(Base):
    """Private proof and review state for a payment a customer reports.

    A proof targets either an invoice or a service quotation. OCR output is
    advisory only; money moves only after an internal approver accepts it.
    A card payment a customer reports is a proof with no document (a "card
    claim"): it carries the card brand and last four instead, and is never
    sent to OCR.
    """

    __tablename__ = "payment_proofs"
    __table_args__ = (
        CheckConstraint(
            "(invoice_id IS NOT NULL AND service_quotation_id IS NULL AND bulk_invoice_id IS NULL) OR "
            "(invoice_id IS NULL AND service_quotation_id IS NOT NULL AND bulk_invoice_id IS NULL) OR "
            "(invoice_id IS NULL AND service_quotation_id IS NULL AND bulk_invoice_id IS NOT NULL)",
            name="ck_payment_proof_single_target",
        ),
        Index("ix_payment_proofs_review_queue", "status", "created_at"),
        Index("ix_payment_proofs_extraction_queue", "extraction_status", "extraction_next_attempt_at"),
        Index("ix_payment_proofs_invoice_created", "invoice_id", "created_at"),
        Index("ix_payment_proofs_quotation_created", "service_quotation_id", "created_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    invoice_id = Column(Integer, ForeignKey("invoices.id", ondelete="CASCADE"), nullable=True, index=True)
    # A payment reported for a whole bulk invoice.
    bulk_invoice_id = Column(Integer, ForeignKey("bulk_invoices.id", ondelete="CASCADE"), nullable=True, index=True)
    service_quotation_id = Column(
        Integer,
        ForeignKey("service_request_quotations.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    # Who sent it, signed in. Empty only for a proof sent through an invoice
    # link, which records the payer's own name and email below instead.
    submitted_by_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True, index=True)
    submitted_via = Column(String(20), nullable=True)  # "payment_link"; empty when signed in
    payer_name = Column(String(200), nullable=True)
    payer_email = Column(String(320), nullable=True)
    payer_reference = Column(String(100), nullable=True)  # cheque or transaction number the payer gave
    payment_method = Column(String(40), nullable=False, index=True)
    claimed_amount = Column(Numeric(10, 2), nullable=False)
    notes = Column(Text, nullable=True)
    original_filename = Column(String(255), nullable=True)
    stored_filename = Column(String(255), nullable=True, unique=True)
    storage_backend = Column(String(16), nullable=False, default="local", index=True)
    mime_type = Column(String(100), nullable=True)
    file_size = Column(Integer, nullable=True)
    sha256 = Column(String(64), nullable=True, index=True)
    card_brand = Column(String(40), nullable=True)
    card_last4 = Column(String(4), nullable=True)
    status = Column(String(32), nullable=False, default="pending_verification", index=True)
    extraction_status = Column(String(24), nullable=False, default="queued", index=True)
    extraction_attempt_count = Column(Integer, nullable=False, default=0)
    extraction_next_attempt_at = Column(DateTime, nullable=True, index=True)
    extraction_started_at = Column(DateTime, nullable=True)
    extraction_completed_at = Column(DateTime, nullable=True)
    extraction_last_error = Column(Text, nullable=True)
    ocr_provider = Column(String(40), nullable=True)
    ocr_text = Column(EncryptedPaymentReference, nullable=True)
    extracted_data_encrypted = Column(EncryptedPaymentReference, nullable=True)
    extracted_data = Column(JSON, nullable=False, default=dict)
    extraction_confidence = Column(Numeric(5, 4), nullable=True)
    mismatch_flags = Column(JSON, nullable=False, default=list)
    requires_manual_review = Column(Boolean, nullable=False, default=True)
    reviewed_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    review_notes = Column(Text, nullable=True)
    invoice_transaction_id = Column(
        Integer,
        ForeignKey("invoice_transactions.id", ondelete="SET NULL"),
        nullable=True,
    )
    quotation_payment_id = Column(
        Integer,
        ForeignKey("quotation_payments.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    invoice = relationship("Invoice", back_populates="payment_proofs")
    bulk_invoice = relationship("BulkInvoice")
    service_quotation = relationship("ServiceRequestQuotation", back_populates="payment_proofs")
    submitted_by = relationship("User", foreign_keys=[submitted_by_id])
    reviewed_by = relationship("User", foreign_keys=[reviewed_by_id])
    invoice_transaction = relationship("InvoiceTransaction", foreign_keys=[invoice_transaction_id])
    quotation_payment = relationship(
        "QuotationPayment",
        foreign_keys=[quotation_payment_id],
        back_populates="payment_proofs",
    )


class InvoiceRevision(Base):
    """The invoice as it stood, paid, before an Admin changed it.

    One row per edit of an invoice that had a payment. `snapshot` is the invoice
    exactly as its screens showed it, so the paid version can be viewed and
    printed again; the money columns are kept beside it for lists and audits.
    """
    __tablename__ = "invoice_revisions"
    __table_args__ = (
        UniqueConstraint("invoice_id", "revision_number", name="uq_invoice_revisions_invoice_number"),
    )

    id = Column(Integer, primary_key=True, index=True)
    invoice_id = Column(Integer, ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False, index=True)
    revision_number = Column(Integer, nullable=False)
    reason = Column(Text, nullable=False)
    status = Column(String(40), nullable=False)
    total_amount = Column(Numeric(10, 2), nullable=False)
    amount_paid = Column(Numeric(10, 2), nullable=False)
    refunded_amount = Column(Numeric(10, 2), nullable=False)
    card_fee_amount = Column(Numeric(10, 2), nullable=False)
    snapshot = Column(JSON, nullable=False)
    created_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    invoice = relationship("Invoice")
    created_by = relationship("User")
