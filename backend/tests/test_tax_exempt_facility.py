"""Tax Exempt Facility: no tax of any kind on a facility with the box ticked.

Through the API, for Sales, Rentals, Lease to Own, Service and Inspections:
an exempt facility is charged no tax; every other customer exactly as before.
The facility's setting is read when something is priced. An invoice already
issued keeps the tax it was issued with, until staff edit it. Only internal
administrators can change the setting.

    DATABASE_URL=sqlite:// venv312/Scripts/python.exe tests/test_tax_exempt_facility.py
    (TAX_EXEMPT_TEST_DB=postgresql://... runs it on a throwaway Postgres.)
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

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, event  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import app.models  # noqa: E402,F401
from app.api.v1.endpoints import inspections, sales, sales_portal, service_requests  # noqa: E402
from app.core.deps import get_current_user  # noqa: E402
from app.db.base import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.equipment import Equipment  # noqa: E402
from app.models.facility import Facility  # noqa: E402
from app.models.inventory import InventoryPart  # noqa: E402
from app.models.invoice import Invoice  # noqa: E402
from app.models.modality import Modality, ModalityCategory  # noqa: E402
from app.models.rental import Rental, RentalItemStatus  # noqa: E402
from app.models.service_request import Priority, ServiceRequest, ServiceRequestStatus  # noqa: E402
from app.models.tier import Tier  # noqa: E402
from app.models.user import User, UserRole, UserType  # noqa: E402
from app.utils import lease_service, read_cache, rental_billing  # noqa: E402
from app.utils.invoice_editing import editable_line_items, parse_invoice_edit_metadata  # noqa: E402

read_cache.settings.READ_CACHE_ENABLED = False
for module in (sales, sales_portal, service_requests):
    if hasattr(module, "enforce_rate_limit"):
        module.enforce_rate_limit = lambda **_: None
    if hasattr(module, "send_html_email"):
        module.send_html_email = lambda *a, **k: None

failures: list[str] = []


def ok(label: str, condition: bool, detail: object = "") -> None:
    print("{}  {}{}".format("PASS" if condition else "FAIL", label, f"  {str(detail)[:400]}" if not condition and detail != "" else ""))
    if not condition:
        failures.append(label)


if os.environ.get("TAX_EXEMPT_TEST_DB"):
    engine = create_engine(os.environ["TAX_EXEMPT_TEST_DB"])
    Base.metadata.drop_all(engine)
else:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _no_driver_transactions(connection, _record):
        connection.isolation_level = None

    @event.listens_for(engine, "begin")
    def _begin(connection):
        connection.exec_driver_sql("BEGIN")


def _buildable(table) -> bool:
    from sqlalchemy.schema import CreateTable
    try:
        CreateTable(table).compile(dialect=engine.dialect)
        return True
    except Exception:
        return False


Base.metadata.create_all(engine, tables=[t for t in Base.metadata.sorted_tables if _buildable(t)])
Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
seed = Session()


def facility(name, exempt):
    row = Facility(name=name, contact_person="C", phone="2145550100", email="c@clinic.example.com", address="1 St", city="Waco",
                   state="TX", zip_code="76701", country="US", tax_exemption=exempt)
    seed.add(row)
    seed.flush()
    return row.id


def user(name, role, facility_id=None):
    row = User(username=name, email=f"{name}@clinic.example.com", full_name=name.title(), hashed_password="x", role=role, is_active=True,
               user_type=UserType.EMPLOYEE if facility_id is None else UserType.CLIENT, facility_id=facility_id)
    seed.add(row)
    seed.flush()
    return row.id


EXEMPT, TAXED = facility("Charity Hospital", True), facility("Life Path", False)
BOSS = user("boss", UserRole.SUPERADMIN)
BUYER = {EXEMPT: user("buyer1", UserRole.FACILITY_ADMIN, EXEMPT), TAXED: user("buyer2", UserRole.FACILITY_ADMIN, TAXED)}
OWN_ADMIN = user("ownadmin", UserRole.ADMIN, EXEMPT)
monitor = InventoryPart(part_number="SALE-1", part_type="sales", description="Monitor", unit_price=D("100"), condition="new",
                        quantity_on_hand=500, reorder_level=0, status="active")
# Stored at the exempt facility: who stores it must never decide who is taxed.
bed = InventoryPart(part_number="BED-1", part_type="rental", description="Bed", unit_price=D("100"), condition="new",
                    quantity_on_hand=500, reorder_level=0, status="active", facility_id=EXEMPT)
tier = Tier(tier_code="T1", name="Gold", labor_rate_per_hour=D("100"), service_call_fee=D("150"), preventive_maintenance_fee=D("80"), mileage_rate=D("1"))
modality = Modality(name="Monitor", category=list(ModalityCategory)[0])
seed.add_all([monitor, bed, tier, modality])
seed.flush()
SALE, BED = monitor.id, bed.id
EQUIPMENT = {}
for fid in (EXEMPT, TAXED):
    row = Equipment(asset_tag=f"A-{fid}", make="Acme", model="M1", serial_number=f"SN-{fid}", modality_id=modality.id, facility_id=fid, tier_id=tier.id)
    seed.add(row)
    seed.flush()
    EQUIPMENT[fid] = row.id
seed.commit()
seed.close()
current = {"id": BOSS}


def db_override():
    db = Session()
    try:
        yield db
    finally:
        db.close()


def user_override():
    db = Session()
    try:
        row = db.get(User, current["id"])
        db.expunge(row)
        return row
    finally:
        db.close()


app.dependency_overrides[get_db] = db_override
app.dependency_overrides[get_current_user] = user_override
http = TestClient(app, raise_server_exceptions=False, base_url="http://localhost")
V1 = "/api/v1"
TODAY = date.today()


def money(value) -> D:
    return D(str(value or 0)).quantize(D("0.01"))


def tick(facility_id, exempt):
    r = http.put(f"{V1}/facilities/{facility_id}", json={"tax_exemption": exempt})
    assert r.status_code == 200, r.text


def invoice(invoice_id) -> Invoice:
    db = Session()
    try:
        return db.get(Invoice, invoice_id)
    finally:
        db.close()


def label(row) -> str:
    return (parse_invoice_edit_metadata(row.notes).get("labels") or {}).get("tax", "")


print("A. Sales")
ITEM = {"part_id": SALE, "quantity": 2, "shipping_fee": "50", "setup_fee": "25", "labor_fee": "40"}  # $315; 8.25% of $275 = $22.69


def quote(facility_id, kind="quotations", **extra):
    buyer = {"primary_recipient_user_id": BUYER[facility_id]} if facility_id else {}
    r = http.post(f"{V1}/sales/{kind}", json={"facility_id": facility_id, "customer_name": "Clinic", "customer_email": "c@clinic.example.com",
                                              "customer_phone": "2145550100", "items": [ITEM], **buyer, **extra})
    assert r.status_code == 201, r.text
    return r.json()


q, t, outside = quote(EXEMPT), quote(TAXED), quote(None)
ok("an exempt facility's quotation has no tax: $315.00", money(q["tax_amount"]) == 0 and money(q["total_amount"]) == D("315.00") and q["tax_exempt"], q)
ok("another facility's is taxed as before: $315.00 + $22.69", money(t["tax_amount"]) == D("22.69") and money(t["total_amount"]) == D("337.69") and not t["tax_exempt"], t)
ok("an outside customer's too", money(outside["tax_amount"]) == D("22.69") and not outside["tax_exempt"], outside)
for row, tax, text in ((q, "0.00", "Sales Tax (Exempt)"), (t, "22.69", "Sales Tax (8.25%)")):
    r = http.post(f"{V1}/sales/quotations/{row['id']}/convert-to-invoice", json={"action": "convert_to_invoice"})
    made = invoice(r.json().get("id"))
    ok(f"converted to an invoice: tax ${tax}, \"{text}\"", r.status_code == 200 and money(made.tax_amount) == D(tax)
       and money(made.total_amount) == D("315.00") + D(tax) and label(made) == text, r.text)
moved = quote(TAXED)
r = http.put(f"{V1}/sales/quotations/{moved['id']}", json={"facility_id": EXEMPT, "primary_recipient_user_id": BUYER[EXEMPT]})
ok("moving a draft to the exempt facility removes its tax", r.status_code == 200 and money(r.json()["tax_amount"]) == 0, r.text)
r = http.put(f"{V1}/sales/quotations/{moved['id']}", json={"facility_id": TAXED, "primary_recipient_user_id": BUYER[TAXED]})
ok("  and moving it back puts it on again", r.status_code == 200 and money(r.json()["tax_amount"]) == D("22.69"), r.text)


def send(quotation_id):
    r = http.post(f"{V1}/sales/quotations/{quotation_id}/send?email_customer=false", json={"expires_in_days": 30})
    assert r.status_code == 200, r.text
    return next(link for link in r.json()["delivery_links"] if link["recipient_type"] == "primary")["share_url"].rsplit("/", 1)[1]


early = quote(TAXED)                       # saved while taxed
sent_early = send(quote(TAXED)["id"])      # sent while taxed
direct = quote(TAXED, "direct-invoices")   # an invoice, sent while taxed
direct_token = send(direct["id"])
tick(TAXED, True)
token = send(early["id"])
shown = http.get(f"{V1}/public/quotations/{token}").json()["quotation"]
ok("a quotation saved before the box was ticked is sent without tax", money(shown["tax_amount"]) == 0 and shown["tax_exempt"], shown)
shown = http.get(f"{V1}/public/quotations/{sent_early}").json()["quotation"]
r = http.post(f"{V1}/public/quotations/{sent_early}/accept", json={"signature_name": "Buyer", "terms_accepted": True})
db = Session()
accepted = db.query(Invoice).filter(Invoice.sales_quotation_id == shown["id"]).one()
db.close()
ok("one already sent shows as exempt, and is accepted and invoiced without tax", shown["tax_exempt"] and r.status_code == 200
   and money(accepted.tax_amount) == 0 and money(accepted.total_amount) == D("315.00") and label(accepted) == "Sales Tax (Exempt)", r.text)
shown = http.get(f"{V1}/public/quotations/{direct_token}").json()["quotation"]
r = http.post(f"{V1}/public/quotations/{direct_token}/accept", json={"signature_name": "Buyer", "terms_accepted": True})
after = r.json().get("quotation", {})
issued = invoice(direct["converted_invoice_id"])
ok("an invoice already sent keeps its tax; signed for exactly what it says", r.status_code == 200 and not shown["tax_exempt"]
   and money(issued.total_amount) == D("337.69") == money(after.get("total_amount")), (r.text, issued.total_amount))
draft = quote(EXEMPT, "direct-invoices")
ok("a direct invoice for an exempt facility has no tax", money(invoice(draft["converted_invoice_id"]).tax_amount) == 0)
tick(TAXED, False)
r = http.put(f"{V1}/sales/invoices/{draft['converted_invoice_id']}", json={"tax_amount": "10", "total_amount": "325"})
ok("tax cannot be added by hand to an exempt facility's invoice", r.status_code == 409 and "tax exempt" in r.text, r.text)
tick(EXEMPT, False)
shown = http.get(f"{V1}/sales/quotations/{draft['id']}").json()
ok("unticked later, an invoice made without tax still shows none", shown["tax_exempt"] and money(shown["tax_amount"]) == 0, shown)
r = http.put(f"{V1}/sales/direct-invoices/{draft['converted_invoice_id']}", json={"notes": "x"})
ok("  until staff edit it: then it follows the facility's setting", r.status_code == 200
   and money(invoice(draft["converted_invoice_id"]).tax_amount) == D("22.69"), r.text)
tick(EXEMPT, True)

print("\nB. Lease to Own")
terms = dict(customer_name="Clinic", customer_email="c@clinic.example.com", part_id=SALE, quantity=1, markup_percent=D("0"), down_payment=D("0"),
             installment_count=2, frequency="monthly", first_due_date=TODAY + timedelta(days=30))
db = Session()
boss = db.get(User, BOSS)
for fid, tax in ((EXEMPT, "0.00"), (TAXED, "8.26")):  # 8.25% of each $50 is $4.13
    lease = lease_service.create_agreement(db, lease_service.LeaseInput(**terms, facility_id=fid), boss)
    ok(f"a $100 lease's tax is ${tax}", money(lease.total_tax) == D(tax), lease.total_tax)
db.rollback()
db.close()

print("\nC. Rentals")


def agreement(facility_id, **extra):
    end = rental_billing.advance_billing_date(TODAY, "monthly", 3) - timedelta(days=1)
    buyer = {"customer_user_id": BUYER[facility_id]} if facility_id else {}
    r = http.post(f"{V1}/rentals", json={
        "facility_id": facility_id, **buyer, "customer_name": "Clinic", "customer_email": "c@clinic.example.com", "customer_phone": "2145550100",
        "delivery_street": "1 St", "delivery_city": "Plano", "delivery_state": "TX", "delivery_zip": "75024", "billing_frequency": "monthly",
        "start_date": str(TODAY), "end_date": str(end), "committed_periods": 3, "discount_requires_card": False,
        "items": [{"part_id": BED, "quantity": 1, "rental_rate": "100", "setup_fee": "50", "security_deposit": "200"}], **extra})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def bills(rental_id):
    db = Session()
    try:
        return db.query(Invoice).filter(Invoice.rental_id == rental_id).order_by(Invoice.id).all()
    finally:
        db.close()


def returned(rental_id):
    """The equipment back on its end date: a final invoice is made at return."""
    db = Session()
    rental = db.get(Rental, rental_id)
    rental.actual_return_date = rental.end_date
    for item in rental.items:
        item.item_status = RentalItemStatus.RETURNED.value
    db.commit()
    db.close()


def bill_next(rental_id):
    db = Session()
    made = rental_billing._generate_period_invoice(db, db.get(Rental, rental_id))
    rental = db.get(Rental, rental_id)
    rental.periods_billed = int(made.rental_period_number)
    db.commit()
    db.close()
    return bills(rental_id)[-1]


free, taxed, walk_in = agreement(EXEMPT), agreement(TAXED), agreement(None)
first = bills(free)[0]
ok("an exempt facility's first invoice has no tax: $350.00, \"Tax (Exempt)\"", money(first.tax_amount) == 0 and money(first.total_amount) == D("350.00")
   and label(first) == "Tax (Exempt)", (first.tax_amount, first.total_amount, label(first)))
ok("another facility's is taxed as before: 8.25% of $150 = $12.38", money(bills(taxed)[0].tax_amount) == D("12.38") and label(bills(taxed)[0]) == "Tax (8.25%)")
ok("an outside customer is taxed, though the bed is stored at the exempt facility", money(bills(walk_in)[0].tax_amount) == D("12.38"), bills(walk_in)[0].tax_amount)
ok("every later period is billed the same way", money(bill_next(free).tax_amount) == 0 and money(bill_next(taxed).tax_amount) == D("8.25"))
schedule = {"billing_frequency": "monthly", "start_date": str(TODAY), "end_date": str(TODAY + timedelta(days=88)), "committed_periods": 2,
            "items": [{"part_id": BED, "quantity": 1, "rental_rate": "100"}]}
for fid, tax in ((EXEMPT, "0.00"), (TAXED, "8.25"), (None, "8.25")):
    r = http.post(f"{V1}/rentals/preview-schedule", json={**schedule, "facility_id": fid})
    ok(f"the schedule preview shows ${tax} tax a period", r.status_code == 200 and {money(p["tax"]) for p in r.json()["billing_schedule"]} == {D(tax)}, r.text)

tick(TAXED, True)
second = bill_next(taxed)
ok("ticked during an agreement: the next invoice has no tax", money(second.tax_amount) == 0 and label(second) == "Tax (Exempt)", second.tax_amount)
ok("  the ones already issued keep theirs", [money(i.tax_amount) for i in bills(taxed)[:2]] == [D("12.38"), D("8.25")])
db = Session()
for row in db.query(Invoice).filter(Invoice.rental_id == taxed).all():
    rental_billing.reprice_unpaid_rental_invoice(row, db.get(Rental, taxed))
db.commit()
db.close()
ok("  a customer saving or removing a card does not change that either way", [money(i.tax_amount) for i in bills(taxed)] == [D("12.38"), D("8.25"), D("0.00")],
   [i.tax_amount for i in bills(taxed)])
opening = bills(taxed)[0]
lines = [line for line in editable_line_items(opening.notes) if line["item_number"] != "DEL-SETUP"]
r = http.put(f"{V1}/rentals/invoices/{opening.id}", json={"line_items": lines, "subtotal": "300", "tax_amount": "12.38", "total_amount": "312.38"})
ok("  staff changing an issued invoice's lines in Billing removes its tax", r.status_code == 200 and money(r.json()["tax_amount"]) == 0
   and money(r.json()["total_amount"]) == D("300.00") and r.json()["tax_exempt"], r.text)
tick(TAXED, False)
unsigned = agreement(TAXED)
r = http.put(f"{V1}/rentals/{unsigned}", json={"facility_id": EXEMPT, "customer_user_id": BUYER[EXEMPT], "customer_phone": "2145550100"})
ok("moving an unsigned agreement to the exempt facility removes the tax from its invoice", r.status_code == 200
   and money(bills(unsigned)[0].tax_amount) == 0 and label(bills(unsigned)[0]) == "Tax (Exempt)", (r.text[:200], bills(unsigned)[0].tax_amount))
returned(unsigned)
preview = http.get(f"{V1}/rentals/{unsigned}/final-invoice-preview").json()
r = http.post(f"{V1}/rentals/{unsigned}/convert-to-invoice", json={"action": "convert_to_invoice", "shipping_fee": "100"})
final = bills(unsigned)[-1]
ok("its final invoice has none", preview["tax_exempt"] and r.status_code == 200 and money(final.tax_amount) == 0 and money(final.total_amount) == money(final.subtotal) >= D("100"), r.text)
returned(walk_in)
r = http.post(f"{V1}/rentals/{walk_in}/convert-to-invoice", json={"action": "convert_to_invoice", "shipping_fee": "100"})
final = bills(walk_in)[-1]  # rent and shipping: all of it taxable
ok("  another customer's is taxed as before", r.status_code == 200 and money(final.tax_amount) == rental_billing.rental_tax_on(money(final.subtotal), False) > 0, r.text)

print("\nD. Service")
PART = {"item_type": "part", "description": "Pump", "quantity": 1, "unit_price": 150, "total": 150}


def service_request(number, facility_id):
    db = Session()
    row = ServiceRequest(request_number=number, facility_id=facility_id, equipment_id=EQUIPMENT[facility_id], requester_id=BOSS,
                         problem_description="Broken", priority=Priority.MEDIUM, status=ServiceRequestStatus.IN_PROGRESS,
                         time_spent_hours=D("1.50"), total_cost=D("150"), history=[])
    db.add(row)
    db.commit()
    db.close()
    return row.id


def service_quote(request_id):
    r = http.post(f"{V1}/service-requests/{request_id}/quotations", json={"description": "Repair", "line_items": [PART]})
    assert r.status_code == 201, r.text
    return r.json()


def service_invoice(request_id, **body):
    db = Session()
    db.get(ServiceRequest, request_id).status = ServiceRequestStatus.COMPLETED
    db.commit()
    db.close()
    r = http.post(f"{V1}/service-requests/{request_id}/generate-invoice", json={"include_quotations": True, **body})
    assert r.status_code == 200, r.text
    return r.json()


a, b = service_request("SR-X-1", EXEMPT), service_request("SR-X-2", TAXED)
qa, qb = service_quote(a), service_quote(b)
ok("an exempt facility's quotation has no tax: $150.00", money(qa["tax_amount"]) == 0 == money(qa["tax_rate"]) and money(qa["amount"]) == D("150.00"), qa)
ok("another's is taxed as before: $162.38", money(qb["amount"]) == D("162.38") and money(qb["tax_rate"]) == D("8.25"), qb)
r = http.put(f"{V1}/service-requests/quotations/{qa['id']}", json={"line_items": [{**PART, "unit_price": 200, "total": 200}]})
ok("  still none after its lines change", r.status_code == 200 and money(r.json()["amount"]) == D("200.00"), r.text)
ok("the request tells the screen its rate: 0, and 8.25", [money(http.get(f"{V1}/service-requests/{i}").json()["service_tax_rate"]) for i in (a, b)] == [D("0.00"), D("8.25")])
made = service_invoice(a, tax_amount="25")
ok("its invoice has no tax, even typed in: $150 fee + $150 labor + $200 = $500.00", money(made["tax_amount"]) == 0 and money(made["total_amount"]) == D("500.00"), made)
r = http.put(f"{V1}/service-requests/invoices/{made['id']}", json={"tax_amount": "5", "total_amount": "505"})
ok("  nor can Billing add it", r.status_code == 409 and "tax exempt" in r.text, r.text)
made = service_invoice(b, tax_amount="25")
ok("another facility's invoice as before, with the tax typed in: $487.38", money(made["total_amount"]) == D("487.38"), made)
c = service_request("SR-X-3", TAXED)
service_quote(c)
tick(TAXED, True)
made = service_invoice(c)
ok("a quotation from before the box was ticked goes on the invoice without its tax: $450.00", money(made["total_amount"]) == D("450.00"), made)
tick(TAXED, False)

print("\nE. Inspections")
for fid, tax in ((EXEMPT, "0"), (TAXED, "7")):
    place = SimpleNamespace(tax_exemption=fid == EXEMPT, facility_tiers=[], tiers=[], tier=None)
    inspection = SimpleNamespace(facility_id=fid, facility=place, inventory_part=None, equipment=SimpleNamespace(tier=None, make="A", model="B", asset_tag="1"))
    inspections._get_billable_tier = lambda *a: None
    got = inspections._inspection_invoice_amounts(inspection, inspections.InspectionComplete(form_data={}, inspection_charge=D("100"), tax_amount=D("7"), notes="n"))
    ok(f"$7 of tax on a $100 inspection is charged as ${tax}", (got[1], got[3]) == (D(tax), D("100") + D(tax)), got)

print("\nF. Who can change it")
current["id"] = OWN_ADMIN
r = http.put(f"{V1}/facilities/{EXEMPT}", json={"tax_exemption": False})
ok("a facility's own administrator cannot change it", r.status_code == 403 and "tax exemption" in r.text, r.text)
r = http.put(f"{V1}/facilities/{EXEMPT}", json={"tax_exemption": True, "city": "Plano"})
ok("  but can still save the rest of the form", r.status_code == 200 and r.json()["city"] == "Plano", r.text)
current["id"] = BOSS

print()
print(f"{len(failures)} failed" if failures else "All tax exempt facility checks passed")
sys.exit(1 if failures else 0)
