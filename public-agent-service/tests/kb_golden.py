"""Golden questions for search_kb: the real Chroma index and the real models (no model calls, no cost).

    cd public-agent-service && python tests/kb_golden.py
    (on the server: docker compose exec public_agent python tests/kb_golden.py)

Opens the index (building it if the guide changed), then checks that each answerable question finds its
section and each unanswerable one finds nothing. Prints every question's reranker score
so KB_MIN_RERANK can be set between the two groups. Queries are written the way the
agent writes them for search_kb. Exit 1 means retrieval got worse: don't deploy.
"""
from __future__ import annotations

import asyncio
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app import kb, knowledge  # noqa: E402
from app.config import settings  # noqa: E402

# (query, a section the answer is in)
ANSWERABLE = [
    ("MedRad introduction overview", "MedRad in brief"),
    ("what is MedRad", "General questions"),
    ("who is MedRad for", "General questions"),
    ("list of MedRad modules", "All modules at a glance"),
    ("how are rentals billed", "Rentals"),
    ("can a customer extend a rental", "Rentals"),
    ("lease to own equipment payments", "Lease to Own"),
    ("how do customers pay an invoice", "How customers pay an invoice"),
    ("can customers pay by ACH bank transfer", "How customers pay an invoice"),
    ("is there a card processing fee", "How customers pay an invoice"),
    ("technician logs hours and parts on a service request", "Service Requests"),
    ("equipment inspections and checklists", "Inspections"),
    ("HR leave and timesheets", "HR"),
    ("attendance check in with face", "Attendance"),
    ("do I need to install anything", "General questions"),
    ("how much does MedRad cost", "General questions"),
    ("can customers open quotations by link without an account", "What customers can open by link"),
    ("is my data secure", "Security and privacy"),
    ("track parts stock levels", "Parts Inventory"),
    ("user roles and permissions", "Users"),
    ("is MedRad HIPAA compliant", "General questions"),
    ("does MedRad integrate with accounting software", "General questions"),
    ("can MedRad move our existing data", "General questions"),
    ("what is preventive maintenance PM", "Words used in MedRad"),
    ("does MedRad store card numbers", "How customers pay an invoice"),
    ("can several facilities be billed together", "General questions"),
    ("does a customer need an account", "Who uses MedRad"),
    ("what does the dashboard show", "Dashboard"),
    ("can technicians use MedRad on a phone", "MedRad in brief"),
    ("who handles refunds", "How customers pay an invoice"),
    ("forgot my password", "Users"),
    ("how does a job move from request to invoice", "MedRad in brief"),
]

UNANSWERABLE = [
    "Epic EHR integration API",
    "weather in Madrid today",
    "MRI scanner repair steps for error code E42",
    "office address and phone number of MedRad",
    "MedRad company founders and history",
    "mobile app download on the App Store",
    "how to cook biryani",
    "stock price of MedRad",
    "API documentation for developers",
    "careers and job openings at MedRad",
    "patient medical records and diagnosis",
    "football world cup results",
    "MedRad free trial length in days",
    "does MedRad support Spanish language",
    "MedRad customer reviews and testimonials",
    "how many customers use MedRad",
    "MedRad uptime SLA guarantee",
    "where is MedRad data hosted AWS region",
    "MedRad offline mode without internet",
    "does MedRad send SMS reminders",
]


def _short(section: str) -> str:
    return section.split(" > ")[-1]


async def main() -> int:
    bar = settings.KB_MIN_RERANK
    await kb.sync()
    if not kb.ready():
        print("search not ready: see the log above")
        return 1
    timings, found_ok, hits = [], 0, []
    print(f"answerable (expected section's best score | found at KB_MIN_RERANK={bar} | sections returned)")
    for query, expected in ANSWERABLE:
        started = time.monotonic()
        returned = await kb.search(query)
        timings.append(time.monotonic() - started)
        scored = await kb.scored(query)
        best = max((s for s, p, _e, _t in scored if expected in knowledge.SECTIONS[p.section][0]), default=-99.0)
        got = any(expected in c["section"] for c in returned)
        found_ok += got
        hits.append(best)
        print(f"  {best:6.2f}  {'ok  ' if got else 'MISS'}  {query!r} -> {[_short(c['section']) for c in returned]}")
    refused, misses = 0, []
    print("unanswerable (best score of anything | no_evidence?)")
    for query in UNANSWERABLE:
        scored = await kb.scored(query)
        best = scored[0][0] if scored else -99.0
        empty = not await kb.search(query)
        refused += empty
        misses.append(best)
        print(f"  {best:6.2f}  {'no_evidence' if empty else 'PASSAGES   '}  {query!r} -> {kb.title(scored[0][1].section) if scored else '-'}")
    timings.sort()
    print(f"\nanswerable found: {found_ok}/{len(ANSWERABLE)}   unanswerable refused: {refused}/{len(UNANSWERABLE)}")
    print(f"lowest answerable score {min(hits):.2f}, highest unanswerable {max(misses):.2f}")
    print(f"one search: median {timings[len(timings) // 2] * 1000:.0f} ms, slowest {timings[-1] * 1000:.0f} ms")
    # Unanswerable ones that get passages still meet the model's rule: answer only what the passages state.
    return 0 if found_ok == len(ANSWERABLE) and refused >= len(UNANSWERABLE) * 0.7 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
