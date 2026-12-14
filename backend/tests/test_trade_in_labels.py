"""A trade-in on a sales invoice always reads as one, even after a Billing edit.

Run: DATABASE_URL=sqlite:// python tests/test_trade_in_labels.py
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.utils.invoice_editing import with_part_serials  # noqa: E402

failures: list[str] = []


def ok(label: str, condition: bool, detail: str = "") -> None:
    print(("PASS  " if condition else "FAIL  ") + label + (f"  {detail}" if detail and not condition else ""))
    if not condition:
        failures.append(label)


def line(id, kind, part_number=None, trade_number=None):
    return SimpleNamespace(
        id=id, item_kind=kind,
        part=SimpleNamespace(part_number=part_number, serial_number=None) if part_number else None,
        item_metadata={"inventory_part": {"part_number": trade_number}} if trade_number else {},
    )


quotation = SimpleNamespace(line_items=[
    line(1, "product", part_number="MON-100"),
    line(2, "trade_in", trade_number="OLD-MON"),
    line(3, "trade_in"),                       # no part number: TRADE-IN
    line(4, "refund"),
])
invoice = SimpleNamespace(sales_quotation=quotation, rental=None)

rows = with_part_serials([
    {"id": "sales-line-1", "item_number": "MON-100", "total": 1000},
    {"id": "sales-line-2", "item_number": "OLD-MON", "total": -200},
    {"id": "sales-line-4", "item_number": "REFUND", "total": -50},
], invoice)
ok("a line keeps its kind by line id: product", rows[0].get("item_kind") == "product")
ok("  trade-in", rows[1].get("item_kind") == "trade_in")
ok("  refund", rows[2].get("item_kind") == "refund")

# Edited in Billing: id and kind were dropped, only the visible fields kept.
edited = with_part_serials([
    {"item_number": "MON-100", "total_amount": 1000},
    {"item_number": "OLD-MON", "total_amount": -200},
    {"item_number": "TRADE-IN", "total_amount": -75},
    {"item_number": "OLD-MON", "total_amount": 300},
    {"item_number": "ITEM-5", "total_amount": -10},
], invoice)
ok("an edited trade-in is found again by its number", edited[1].get("item_kind") == "trade_in")
ok("  one with no part number too (TRADE-IN)", edited[2].get("item_kind") == "trade_in")
ok("  a product is never called a trade-in", edited[0].get("item_kind") is None)
ok("  nor a positive line that shares the number", edited[3].get("item_kind") is None)
ok("  nor a credit with another number", edited[4].get("item_kind") is None)

kept = with_part_serials([{"item_number": "OLD-MON", "total": -200, "item_kind": "refund"}], invoice)
ok("a stored kind is never overwritten", kept[0]["item_kind"] == "refund")

ok("a rental invoice is left alone", with_part_serials(
    [{"item_number": "OLD-MON", "total": -1}], SimpleNamespace(sales_quotation=None, rental=None),
) == [{"item_number": "OLD-MON", "total": -1}])

portal = (Path(__file__).resolve().parents[1] / "app" / "api" / "v1" / "endpoints" / "sales_portal.py").read_text(encoding="utf-8")
ok("the payment page's own lines carry their kind", '"item_kind": line.item_kind or "product"' in portal)

print()
if failures:
    print(f"{len(failures)} check(s) failed")
    sys.exit(1)
print("All trade-in label checks passed")
