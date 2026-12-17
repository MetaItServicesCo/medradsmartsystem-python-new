from fastapi import APIRouter
from app.api.v1.endpoints import (
    assistant,
    auth,
    users,
    facilities,
    tiers,
    facility_users,
    modalities,
    departments,
    equipment,
    chat,
    websocket,
    calendar,
    audit,
    service_requests,
    inventory,
    inventory_capture,
    dashboard,
    notifications,
    inspections,
    test_equipment,
    sales,
    sales_portal,
    rentals,
    rental_portal,
    leases,
    lease_portal,
    attendance,
    hr,
    tracking,
    tracking_screen,
    service_invoice_portal,
    inspection_invoice_portal,
    customer_invoice_portal,
    service_quotation_portal,
    reports,
    billing,
    bulk_invoices,
    square_webhooks,
    leads,
    customer_quotations,
    public_agent,
)

api_router = APIRouter()

api_router.include_router(auth.router, prefix="/auth", tags=["authentication"])
api_router.include_router(users.router, prefix="/users", tags=["users"])
api_router.include_router(facilities.router, prefix="/facilities", tags=["facilities"])
api_router.include_router(tiers.router, prefix="/tiers", tags=["tiers"])
api_router.include_router(facility_users.router, prefix="/facility-users", tags=["facility-users"])
api_router.include_router(modalities.router, prefix="/modalities", tags=["modalities"])
api_router.include_router(departments.router, prefix="/departments", tags=["departments"])
api_router.include_router(equipment.router, prefix="/equipment", tags=["equipment"])
api_router.include_router(chat.router, prefix="/chat", tags=["chat"])
api_router.include_router(websocket.router, tags=["websocket"])
api_router.include_router(calendar.router, prefix="/calendar", tags=["calendar"])
api_router.include_router(audit.router, prefix="/audit-logs", tags=["audit-logs"])
api_router.include_router(service_requests.router, prefix="/service-requests", tags=["service-requests"])
# Its own paths: the service invoice document, sending it, and paying through its link.
api_router.include_router(service_invoice_portal.router, tags=["service-requests"])
api_router.include_router(inspection_invoice_portal.router, tags=["inspections"])
# Service and inspection quotations made before any request, and their customer link.
api_router.include_router(customer_quotations.router, tags=["quotations"])
# Sales and rental invoices: sending them, and paying through their own link.
api_router.include_router(customer_invoice_portal.router, tags=["billing"])
# Service quotations: sending them once authorized, and paying through their own link.
api_router.include_router(service_quotation_portal.router, tags=["service-requests"])
api_router.include_router(inventory.router, prefix="/inventory", tags=["inventory"])
# Its own prefix, so nothing that already answers under /inventory changes.
api_router.include_router(
    inventory_capture.router, prefix="/inventory-captures", tags=["inventory"],
)
api_router.include_router(dashboard.router, prefix="/dashboard", tags=["dashboard"])
api_router.include_router(notifications.router, prefix="/notifications", tags=["notifications"])
api_router.include_router(inspections.router, prefix="/inspections", tags=["inspections"])
api_router.include_router(test_equipment.router, prefix="/test-equipment", tags=["test-equipment"])
api_router.include_router(leads.router, prefix="/leads", tags=["leads"])
# The AI assistant on the public website: no sign-in, its own limits.
api_router.include_router(public_agent.router, prefix="/public-agent", tags=["public-agent"])
api_router.include_router(sales.router, prefix="/sales", tags=["sales"])
api_router.include_router(sales_portal.router, tags=["sales-portal"])
api_router.include_router(rentals.router, prefix="/rentals", tags=["rentals"])
api_router.include_router(rental_portal.router, tags=["rental-portal"])
api_router.include_router(leases.router, prefix="/leases", tags=["leases"])
api_router.include_router(lease_portal.router, tags=["lease-portal"])
api_router.include_router(attendance.router, prefix="/attendance", tags=["attendance"])
api_router.include_router(hr.router, prefix="/hr", tags=["hr"])
api_router.include_router(tracking.router, prefix="/tracking", tags=["tracking"])
# No prefix: live screen view sockets must stay under /api/v1/ws/ for the proxy to upgrade them.
api_router.include_router(tracking_screen.router, tags=["tracking"])
api_router.include_router(reports.router, prefix="/reports", tags=["reports"])
api_router.include_router(billing.router, prefix="/billing", tags=["billing"])
# Bulk invoices in Billing, and the customer's bulk invoice link.
api_router.include_router(bulk_invoices.router, prefix="/billing/bulk-invoices", tags=["billing"])
api_router.include_router(bulk_invoices.public_router, tags=["billing"])
api_router.include_router(square_webhooks.router, prefix="/webhooks", tags=["webhooks"])
api_router.include_router(assistant.router, prefix="/assistant", tags=["assistant"])
# No prefix: the path must stay under /api/v1/ws/ for the proxy to upgrade it.
api_router.include_router(assistant.voice_router, tags=["assistant"])
