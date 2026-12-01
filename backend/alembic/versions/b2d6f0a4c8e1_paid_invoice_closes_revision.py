"""A paid service invoice is final: clear "needs revision" left on it

Revision ID: b2d6f0a4c8e1
Revises: a1c5e9f3b7d2
Create Date: 2026-12-01

SR-000036 was reopened while its invoice INV-SERVICE-000008 was unpaid, then
the invoice was approved again in Billing and paid by card while the request
was still reopened (approving a reopened request's invoice is now refused).
The request kept invoice_needs_revision = true, so its page offered to update
a paid invoice, and add work and correct hours, though a paid invoice can
never change.

This clears that flag for every request whose live service invoice has had a
payment, and writes why into the request's history. Nothing else changes:
no invoice, amount, status or approval is touched. Running it again finds
nothing to do. The downgrade leaves the data as corrected.
"""
import json
from datetime import datetime
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "b2d6f0a4c8e1"
down_revision: Union[str, Sequence[str], None] = "a1c5e9f3b7d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(sa.text("""
        select s.id, s.history, i.invoice_number
        from service_requests s
        join invoices i on i.service_request_id = s.id
        where s.invoice_needs_revision = true
          and upper(cast(i.invoice_type as varchar)) = 'SERVICE'
          and upper(cast(i.status as varchar)) <> 'CANCELLED'
          and (coalesce(i.amount_paid, 0) > 0 or upper(cast(i.status as varchar)) in ('PAID', 'PARTIALLY_PAID'))
    """)).fetchall()
    now = datetime.utcnow().isoformat()
    for request_id, history, invoice_number in rows:
        if isinstance(history, str):
            history = json.loads(history or "[]")
        entries = list(history or [])
        entries.append({
            "timestamp": now,
            "action": "invoice_revision_closed",
            "user_id": None,
            "user": "System",
            "changes": {
                "invoice_number": invoice_number,
                "reason": "The invoice was paid while the request was reopened. A paid invoice is final, so it is not updated.",
            },
        })
        bind.execute(
            sa.text("update service_requests set invoice_needs_revision = false, history = :history where id = :id"),
            {"history": json.dumps(entries), "id": request_id},
        )
    print(f"Paid invoices: cleared 'needs revision' on {len(rows)} service request(s)")


def downgrade() -> None:
    # The flag described an update that can never happen; it is not restored.
    pass
