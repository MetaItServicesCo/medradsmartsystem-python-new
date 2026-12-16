"""Other charges on Sales quotation lines and rental items.

A. The charge itself: a name ("Others" unless renamed), an amount, taxed or
   not; a rental charge also says which invoice bills it.
B. Sales: a product line's charges add to its total; the taxable ones are
   taxed like Shipping & Packing, and a trade-in never reduces that tax.
   They reach the invoice and print only with a value.
C. Rentals: each charge is billed on the invoice it names -- the first, a
   numbered one, every one, or the last -- and a one-time charge is never
   billed twice. Agreements without other charges bill exactly as before.

    DATABASE_URL=sqlite:// venv312/Scripts/python.exe tests/test_other_charges.py
    (OTHER_CHARGES_TEST_DB=postgresql://... runs it on Postgres.)
"""
from __future__ import annotations

import logging
import os
import pathlib
import sys
from datetime import date, timedelta
from decimal import Decimal as D
from types import SimpleNamespace

os.environ.setdefault("DATABASE_URL", "sqlite://")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
logging.disable(logging.CRITICAL)

import sqlalchemy as sa  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from pydantic import ValidationError  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import app.models  # noqa: E402,F401
from app.api.v1.endpoints import rentals  # noqa: E402
from app.api.v1.endpoints.sales import SalesQuotationItemIn, _apply_items, _line_response, _quotation_pricing  # noqa: E402
from app.core.deps import get_current_user  # noqa: E402
from app.db.base import Base, get_db  # noqa: E402
from app.models.inventory import InventoryPart  # noqa: E402
from app.models.invoice import Invoice  # noqa: E402
from app.models.rental import Rental, RentalItemStatus  # noqa: E402
from app.models.sales import SalesQuotation, SalesQuotationLineItem  # noqa: E402
from app.models.user import User, UserRole, UserType  # noqa: E402
from app.utils import read_cache, rental_billing  # noqa: E402
from app.utils.invoice_editing import editable_line_items  # noqa: E402
from app.utils.other_charges import (  # noqa: E402
    OtherChargeIn,
    RentalOtherChargeIn,
    other_charge_cells,
    store_other_charges,
)
from app.utils.rental_billing import (  # noqa: E402
    _initial_invoice_amounts,
    _recurring_invoice_amounts,
    projected_billing_schedule,
    rental_line_is_taxable,
    rental_tax_for_lines,
    run_rental_recurring_billing,
)

failures: list[str] = []


def ok(label: str, condition: bool, detail: object = "") -> None:
    print("{}  {}{}".format("PASS" if condition else "FAIL", label, f"  {str(detail)[:300]}" if not condition and detail != "" else ""))
    if not condition:
        failures.append(label)


def refused(build) -> str:
    try:
        build()
    except (ValidationError, ValueError) as error:
        return str(error)
    return ""


print("A. The charge")
c = OtherChargeIn(label="   ", amount="25")
ok("a blank name is Others", c.label == "Others" and c.amount == D("25.00"))
ok("a name is tidied", OtherChargeIn(label="  Rush   fee ").label == "Rush fee")
ok("a name over 60 characters is refused", "60 characters" in refused(lambda: OtherChargeIn(label="x" * 61)))
ok("a negative amount is refused", "negative" in refused(lambda: OtherChargeIn(amount="-1")))
ok("an amount that is not a number is refused", "number" in refused(lambda: OtherChargeIn(amount="lots")))
ok("an amount too large is refused", "too large" in refused(lambda: OtherChargeIn(amount="100000000")))
ok("an amount is kept to the cent", OtherChargeIn(amount="12.345").amount == D("12.35"))
ok("an unknown billing choice is refused", "Choose when" in refused(lambda: RentalOtherChargeIn(bill_on="weekly")))
ok("a numbered invoice must be 2 or later", "2 or later" in refused(lambda: RentalOtherChargeIn(bill_on="period", period=1)))
ok("  and must be given", "2 or later" in refused(lambda: RentalOtherChargeIn(bill_on="period")))
ok("a number is dropped for the other choices", RentalOtherChargeIn(bill_on="every", period=4).period is None)
ok("more than ten on one line is refused", "at most 10" in refused(lambda: store_other_charges([OtherChargeIn()] * 11)))
taken: set[str] = set()
kept = store_other_charges([OtherChargeIn(id="ABC123", amount="5"), OtherChargeIn(id="abc123", amount="6"), OtherChargeIn(amount="7")], taken)
ok("a charge keeps its id; a repeated or missing id gets a new one", kept[0]["id"] == "ABC123"
   and len({row["id"] for row in kept}) == 3 and all(len(row["id"]) == 6 for row in kept), kept)
ok("cells print only charges with a value", [cell["label"] for cell in other_charge_cells(
    {"other_charges": [{"id": "A1B2C3", "label": "Rush fee", "amount": "25"}, {"id": "D4E5F6", "label": "Others", "amount": "0"}]}, "1",
)] == ["Rush fee"])


print("\nB. Sales")


def sales_line(kind="product", price="100", qty=1, shipping="0", setup="0", labor="0", other=None):
    line = SalesQuotationLineItem(item_kind=kind, description="Line", quantity=qty, unit_price=D(price), shipping_fee=D(shipping),
                                  setup_fee=D(setup), labor_fee=D(labor), other_charges=other, total=D("0"))
    return line


plain = sales_line(shipping="10", setup="20", labor="30")
ok("a line without other charges is priced as before", _quotation_pricing([plain]) == (D("160.00"), D("130.00"), D("10.73"), D("170.73")),
   _quotation_pricing([plain]))
priced = sales_line(other=[{"id": "AAAAAA", "label": "Rush fee", "amount": "50.00", "taxable": True},
                           {"id": "BBBBBB", "label": "Permit", "amount": "20.00", "taxable": False}])
subtotal, base, tax, total = _quotation_pricing([priced])
ok("other charges add to the line; only the taxable one is taxed (8.25% of $150 = $12.38)",
   (subtotal, base, tax, total) == (D("170.00"), D("150.00"), D("12.38"), D("182.38")) and priced.total == D("170.00"),
   (subtotal, base, tax, total))
trade = sales_line(kind="trade_in", price="500")
_, base, tax, _ = _quotation_pricing([priced, trade])
ok("a trade-in larger than the parts never reduces the tax on a taxable other charge", base == D("50.00") and tax == D("4.13"), (base, tax))

# OTHER_CHARGES_TEST_DB runs the same checks on a throwaway Postgres, as production uses.
engine = (
    sa.create_engine(os.environ["OTHER_CHARGES_TEST_DB"]) if os.environ.get("OTHER_CHARGES_TEST_DB")
    else sa.create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
)
Base.metadata.create_all(engine)
Session = sessionmaker(bind=engine)
db = Session()
part = InventoryPart(part_number="SALE-1", part_type="sales", description="Monitor", unit_price=D("100"), condition="new",
                     quantity_on_hand=5, reorder_level=0, status="active")
db.add(part)
db.flush()
admin = User(id=7, full_name="Admin", role=UserRole.ADMIN)
quotation = SalesQuotation(quotation_type="standard", tax_amount=D("0"), discount_amount=D("0"), history=[])
_apply_items(db, quotation, [SalesQuotationItemIn(part_id=part.id, quantity=1, other_charges=[
    {"label": "Rush fee", "amount": "50", "taxable": True}, {"label": "", "amount": "0"}])], admin)
line = quotation.line_items[0]
ok("a quotation line keeps its charges, the blank one named Others", [(c["label"], c["amount"], c["taxable"]) for c in line.other_charges]
   == [("Rush fee", "50.00", True), ("Others", "0.00", False)], line.other_charges)
ok("  and its total includes them", line.total == D("150.00"), line.total)
response = _line_response(line)
ok("  the line returns them, amounts as numbers", [c["amount"] for c in response["other_charges"]] == [50.0, 0.0], response["other_charges"])
from fastapi import HTTPException  # noqa: E402
try:
    _apply_items(db, SalesQuotation(quotation_type="standard", tax_amount=D("0"), discount_amount=D("0"), history=[]),
                 [SalesQuotationItemIn(item_kind="refund", description="Refund", unit_price="10", other_charges=[{"amount": "5"}])], admin)
    credit_refused = ""
except HTTPException as error:
    credit_refused = error.detail
ok("a refund or trade-in line cannot carry other charges", "product line only" in str(credit_refused), credit_refused)
db.rollback()
db.close()


print("\nC. Rentals: the amounts")


def item(rate="100", charges=None, **fees):
    return SimpleNamespace(rental_rate=D(rate), quantity=1, shipping_fee=D(fees.get("shipping", "0")), setup_fee=D(fees.get("setup", "0")),
                           labor_fee=D("0"), removal_fee=D(fees.get("removal", "0")), security_deposit=D("0"),
                           part_number="BED", part_description="Hospital Bed", other_charges=charges or [])


def term(items, periods=4):
    start = date(2026, 1, 1)
    return SimpleNamespace(billing_frequency="monthly", start_date=start, end_date=rental_billing.advance_billing_date(start, "monthly", periods) - timedelta(days=1),
                           committed_periods=periods, open_ended=False, discount_type=None, discount_value=None, discount_application_mode=None,
                           discount_invoice_number=None, discount_apply_after_periods=None, discount_continue=False, discount_requires_card=False,
                           auto_charge_authorized_at=None, security_deposit=D("0"), periods_billed=0, items=items)


before = term([item(setup="50")])
ok("an agreement without other charges: the first invoice as before ($150 + $12.38)",
   (_initial_invoice_amounts(before)["subtotal"], _initial_invoice_amounts(before)["tax"]) == (D("150"), D("12.38")))
ok("  and later periods as before ($100 + $8.25, subtotal is the rent)",
   (_recurring_invoice_amounts(before, 2)["subtotal"], _recurring_invoice_amounts(before, 2)["tax"], _recurring_invoice_amounts(before, 2)["total"])
   == (D("100"), D("8.25"), D("108.25")))
charges = [
    {"id": "F1F1F1", "label": "Permit", "amount": "40", "taxable": False, "bill_on": "first"},
    {"id": "E2E2E2", "label": "Cleaning", "amount": "10", "taxable": True, "bill_on": "every"},
    {"id": "C3C3C3", "label": "Calibration", "amount": "30", "taxable": True, "bill_on": "period", "period": 3},
    {"id": "A4A4A4", "label": "Disposal", "amount": "25", "taxable": False, "bill_on": "last"},
]
rental = term([item(charges=charges)])
first = _initial_invoice_amounts(rental)
ok("first invoice: rent + Permit (untaxed) + Cleaning (taxed); tax 8.25% of $110 = $9.08",
   (first["subtotal"], first["tax"], first["total"]) == (D("150"), D("9.08"), D("159.08")), first)
second = _recurring_invoice_amounts(rental, 2)
ok("period 2: rent + Cleaning", (second["subtotal"], second["tax"], second["total"]) == (D("110"), D("9.08"), D("119.08")), second)
third = _recurring_invoice_amounts(rental, 3)
ok("period 3: rent + Cleaning + Calibration (both taxed: 8.25% of $140 = $11.55)",
   (third["subtotal"], third["tax"], third["total"]) == (D("140"), D("11.55"), D("151.55")), third)
ok("Disposal waits for the final invoice: on no scheduled period",
   all("A4A4A4" not in str(rental_billing._period_invoice_line_items(rental, period)) for period in (2, 3, 4)))
schedule = projected_billing_schedule(rental)
ok("the schedule shows each period's other charges", [row["other_charges"] for row in schedule] == [D("50"), D("10"), D("40"), D("10")],
   [row["other_charges"] for row in schedule])
ok("a zero charge is never billed", _initial_invoice_amounts(term([item(charges=[{"id": "Z0Z0Z0", "amount": "0", "bill_on": "every"}])]))["subtotal"] == D("100"))
lines = rental_billing._period_invoice_line_items(rental, 3)
ok("period 3's lines: rent, Cleaning coded taxed, Calibration coded taxed",
   [(line["item_number"], line["description"]) for line in lines] == [("BED", "Hospital Bed"), ("OTHER-E2E2E2", "Cleaning - Hospital Bed"),
                                                                       ("OTHER-C3C3C3", "Calibration - Hospital Bed")], lines)
first_lines = rental_billing._initial_invoice_line_items(rental)
ok("the first invoice's lines code the untaxed Permit OTHER-NT-", "OTHER-NT-F1F1F1" in [line["item_number"] for line in first_lines], first_lines)
ok("a line's tax follows its code", not rental_line_is_taxable("OTHER-NT-F1F1F1") and rental_line_is_taxable("OTHER-E2E2E2"))
ok("  so Billing's recalculation matches the invoice", rental_tax_for_lines(first_lines) == first["tax"], rental_tax_for_lines(first_lines))


print("\nC. Rentals: through the API")
read_cache.settings.READ_CACHE_ENABLED = False
rentals.send_html_email = lambda *a, **k: True
rental_billing._email_invoice_due = lambda *a, **k: False
seed = Session()
boss = User(username="boss", email="boss@medrad.test", full_name="Boss", hashed_password="x",
            user_type=UserType.EMPLOYEE, role=UserRole.SUPERADMIN, is_active=True)
bed = InventoryPart(part_number="MBTS0019", part_type="rental", description="Hospital Bed", unit_price=0,
                    condition="new", quantity_on_hand=50, reorder_level=0, status="active")
seed.add_all([boss, bed])
seed.commit()
BOSS, BED = boss.id, bed.id
seed.close()


def override_db():
    session = Session()
    try:
        yield session
    finally:
        session.close()


def override_user():
    session = Session()
    try:
        yield session.get(User, BOSS)
    finally:
        session.close()


api = FastAPI()
api.include_router(rentals.router, prefix="/rentals")
api.dependency_overrides[get_db] = override_db
api.dependency_overrides[get_current_user] = override_user
http = TestClient(api)
TODAY = date.today()


def agreement(other_charges, committed=3, start=None):
    start = start or TODAY
    end = rental_billing.advance_billing_date(start, "monthly", committed) - timedelta(days=1)
    response = http.post("/rentals", json={
        "customer_name": "Clinic", "customer_email": "c@clinic.example.com", "customer_phone": "2145550100",
        "delivery_street": "1 St", "delivery_city": "Plano", "delivery_state": "TX", "delivery_zip": "75024",
        "billing_frequency": "monthly", "start_date": str(start), "end_date": str(end), "committed_periods": committed,
        "discount_requires_card": False,
        "items": [{"part_id": BED, "quantity": 1, "rental_rate": "100", "other_charges": other_charges}]})
    assert response.status_code == 201, response.text
    return response.json()


def invoices(rental_id):
    session = Session()
    try:
        return session.query(Invoice).filter(Invoice.rental_id == rental_id).order_by(Invoice.id).all()
    finally:
        session.close()


def bill(days_ahead):
    session = Session()
    try:
        run_rental_recurring_billing(session, today=TODAY + timedelta(days=days_ahead))
    finally:
        session.close()


def codes(invoice):
    return [line["item_number"] for line in editable_line_items(invoice.notes)]


body = [
    {"label": "Permit", "amount": "40", "taxable": False, "bill_on": "first"},
    {"label": "Cleaning", "amount": "10", "taxable": True, "bill_on": "every"},
    {"label": "Calibration", "amount": "30", "taxable": True, "bill_on": "period", "period": 2},
    {"label": "Disposal", "amount": "25", "taxable": False, "bill_on": "last"},
]
r = agreement(body)
saved = r["items"][0]["other_charges"]
ok("the agreement keeps its charges, each with an id", [(c["label"], c["bill_on"], c["period"]) for c in saved]
   == [("Permit", "first", None), ("Cleaning", "every", None), ("Calibration", "period", 2), ("Disposal", "last", None)]
   and all(c["id"] for c in saved), saved)
ids = {c["label"]: c["id"] for c in saved}
opening = invoices(r["id"])[0]
ok("the first invoice bills rent, Permit and Cleaning: $150 + $9.08", (opening.subtotal, opening.tax_amount) == (D("150.00"), D("9.08"))
   and codes(opening)[-2:] == [f"OTHER-NT-{ids['Permit']}", f"OTHER-{ids['Cleaning']}"], (opening.subtotal, opening.tax_amount, codes(opening)))

# An edit that sends the ids back keeps them; the agreement is re-priced the same.
edit = http.put(f"/rentals/{r['id']}", json={"items": [{"part_id": BED, "quantity": 1, "rental_rate": "100", "other_charges": saved}]})
ok("editing the agreement with its charges keeps their ids", edit.status_code == 200
   and [c["id"] for c in edit.json()["items"][0]["other_charges"]] == [c["id"] for c in saved], edit.text[:200])

bill(31)
second = invoices(r["id"])[-1]
ok("period 2 bills rent, Cleaning and Calibration: $140 + $11.55", second.rental_period_number == 2
   and (second.subtotal, second.tax_amount, second.total_amount) == (D("140.00"), D("11.55"), D("151.55"))
   and codes(second) == ["MBTS0019", f"OTHER-{ids['Cleaning']}", f"OTHER-{ids['Calibration']}"], (second.subtotal, second.tax_amount, codes(second)))
preview = http.get(f"/rentals/{r['id']}/final-invoice-preview").json()
state = {c["label"]: (c["already_billed"], c["quantity"]) for c in preview["other_charges"]}
ok("the final-invoice preview: Permit and Calibration billed; Cleaning for period 3, still unbilled; Disposal due",
   state == {"Permit": (True, 1), "Cleaning": (False, 1), "Calibration": (True, 1), "Disposal": (False, 1)}, state)
session = Session()
row = session.get(Rental, r["id"])
row.actual_return_date = row.end_date  # returned on its end date: a final invoice is made at return
for rental_item in row.items:
    rental_item.item_status = RentalItemStatus.RETURNED.value
session.commit()
session.close()
converted = http.post(f"/rentals/{r['id']}/convert-to-invoice", json={"action": "convert_to_invoice"})
final = invoices(r["id"])[-1]
ok("the final invoice bills period 3 with Cleaning, and Disposal untaxed: $135 + $9.08", converted.status_code == 200
   and (final.subtotal, final.tax_amount) == (D("135.00"), D("9.08"))
   and codes(final) == ["MBTS0019", f"OTHER-{ids['Cleaning']}", f"OTHER-NT-{ids['Disposal']}"],
   (converted.text[:200], final.subtotal, final.tax_amount, codes(final)))

# A charge whose invoice was cancelled, or whose period never came, is billed on the final invoice.
r = agreement([{"label": "Calibration", "amount": "30", "taxable": True, "bill_on": "period", "period": 3},
               {"label": "Setup check", "amount": "15", "taxable": True, "bill_on": "first"}], committed=4)
opening = invoices(r["id"])[0]
cancel = http.put(f"/rentals/invoices/{opening.id}", json={"status": "cancelled"})
session = Session()
row = session.get(Rental, r["id"])
row.actual_return_date = TODAY + timedelta(days=5)
for rental_item in row.items:
    rental_item.item_status = RentalItemStatus.RETURNED.value
session.commit()
session.close()
preview = http.get(f"/rentals/{r['id']}/final-invoice-preview").json()
due = {c["label"]: c["already_billed"] for c in preview["other_charges"]}
ok("returned after period 1 with its first invoice cancelled: both one-time charges still due",
   cancel.status_code == 200 and due == {"Calibration": False, "Setup check": False}, (cancel.text[:120], due))
converted = http.post(f"/rentals/{r['id']}/convert-to-invoice", json={"action": "convert_to_invoice"})
final = invoices(r["id"])[-1]
ok("  so the final invoice bills them once: $45 + $3.71", converted.status_code == 200
   and sum(D(str(line["total_amount"])) for line in editable_line_items(final.notes) if line["item_number"].startswith("OTHER-")) == D("45.00"),
   (converted.text[:200], codes(final)))

# Kept late: the days past the end are billed by the day; no new period, so "every invoice" is not billed again.
r = agreement([{"label": "Cleaning", "amount": "10", "taxable": True, "bill_on": "every"}], committed=1, start=TODAY - timedelta(days=45))
session = Session()
row = session.get(Rental, r["id"])
row.actual_return_date = TODAY
for rental_item in row.items:
    rental_item.item_status = RentalItemStatus.RETURNED.value
session.commit()
session.close()
converted = http.post(f"/rentals/{r['id']}/convert-to-invoice", json={"action": "convert_to_invoice"})
final = invoices(r["id"])[-1]
cleaning = [line for line in editable_line_items(final.notes) if line["item_number"].startswith("OTHER-")]
late_days = (TODAY - date.fromisoformat(r["end_date"])).days
ok("kept late: the days past the end billed at $3.33 a day, Cleaning not billed again", converted.status_code == 200
   and final.subtotal == D("3.33") * late_days and not cleaning,
   (converted.text[:200], final.subtotal, late_days, cleaning))

# Billing removes a taxable other charge from an invoice: its tax goes with it.
r = agreement([{"label": "Cleaning", "amount": "100", "taxable": True, "bill_on": "first"}], committed=1)
opening = invoices(r["id"])[0]
kept_lines = [line for line in editable_line_items(opening.notes) if not line["item_number"].startswith("OTHER-")]
edited = http.put(f"/rentals/invoices/{opening.id}", json={"line_items": kept_lines, "subtotal": "100.00",
                                                           "tax_amount": str(opening.tax_amount), "total_amount": str(D("100") + opening.tax_amount)})
opening = invoices(r["id"])[0]
ok("removing a taxed other charge in Billing recalculates the tax: 8.25% of $100", edited.status_code == 200
   and opening.tax_amount == D("8.25"), (edited.text[:160], opening.tax_amount))
preview = http.get(f"/rentals/{r['id']}/final-invoice-preview").json()
ok("  and the final invoice then bills it, as no invoice carries it", [c["already_billed"] for c in preview["other_charges"]] == [False], preview["other_charges"])

refuse = http.post("/rentals", json={
    "customer_name": "Clinic", "customer_email": "c@clinic.example.com", "customer_phone": "2145550100",
    "delivery_street": "1 St", "delivery_city": "Plano", "delivery_state": "TX", "delivery_zip": "75024",
    "billing_frequency": "monthly", "start_date": str(TODAY), "end_date": str(TODAY + timedelta(days=60)), "committed_periods": 2,
    "items": [{"part_id": BED, "quantity": 1, "rental_rate": "100", "other_charges": [{"amount": "5", "bill_on": "period", "period": 1}]}]})
ok("a numbered invoice of 1 is refused (that is the first invoice)", refuse.status_code == 422 and "2 or later" in refuse.text, refuse.text[:200])

print("\n" + ("ALL PASSED" if not failures else f"{len(failures)} FAILED: " + "; ".join(failures)))
sys.exit(1 if failures else 0)
