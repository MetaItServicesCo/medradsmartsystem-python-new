"""Build docs/medrad-customer-agent-knowledge-base.pdf, the facts the landing-page agent answers from.

python docs/build_customer_agent_kb.py   (needs reportlab)
Everything here is public. Keep out prices, contact details, internals and anything about one customer.
"""
import re
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import (BaseDocTemplate, Frame, KeepTogether, ListFlowable, ListItem, PageBreak, PageTemplate,
                                Paragraph, Spacer, Table, TableStyle)
from reportlab.platypus.tableofcontents import TableOfContents

OUT = Path(__file__).with_name("medrad-customer-agent-knowledge-base.pdf")
# The same words as plain text, which the website agent reads (public-agent-service).
TEXT_OUT = Path(__file__).resolve().parents[1] / "public-agent-service" / "app" / "knowledge_base.md"
# The approved positioning the agent states without searching: one source, so the guide and the agent agree.
POSITIONING = Path(__file__).resolve().parents[1] / "public-agent-service" / "app" / "positioning.md"
UPDATED = "23 December 2026"
VIOLET, INK, TEXT, LINE, PALE = (colors.HexColor(c) for c in ("#6550BD", "#1E1B4B", "#34324F", "#D9D5EE", "#F5F3FC"))


def style(name, **kw):
    base = dict(fontName="Helvetica", fontSize=10, leading=14.5, textColor=TEXT)
    return ParagraphStyle(name, **{**base, **kw})


H1 = style("H1", fontName="Helvetica-Bold", fontSize=18, leading=23, textColor=INK, spaceAfter=8)
H2 = style("H2", fontName="Helvetica-Bold", fontSize=13.5, leading=18, textColor=VIOLET, spaceBefore=14, spaceAfter=4, keepWithNext=1)
H3 = style("H3", fontName="Helvetica-Bold", textColor=INK, spaceBefore=6, spaceAfter=2, keepWithNext=1)
P = style("P", spaceAfter=6)
LI = style("LI")
Q = style("Q", fontName="Helvetica-Bold", textColor=INK, spaceBefore=6, spaceAfter=1)
CELL = style("CELL", fontSize=9, leading=12.5)
HEAD = style("HEAD", fontName="Helvetica-Bold", fontSize=9, leading=12.5, textColor=colors.white)
TOC1 = style("TOC1", fontName="Helvetica-Bold", leading=14, textColor=INK)
TOC2 = style("TOC2", fontSize=9, leading=11, leftIndent=16)

story = []
text = []  # the plain-text copy, built alongside the PDF


def plain(markup):
    return re.sub(r"<[^>]+>", "", markup).replace("&amp;", "&")


def h1(title):
    story.extend([PageBreak(), Paragraph(title, H1)])
    if title != "Contents":
        text.append(f"\n# {title}")


def h2(title):
    story.append(Paragraph(title, H2))
    text.append(f"\n## {title}")


def h3(title):
    story.append(Paragraph(title, H3))
    text.append(f"{title}:")


def p(markup):
    story.append(Paragraph(markup, P))
    text.append(plain(markup))


def bullets(items):
    story.append(ListFlowable([ListItem(Paragraph(i, LI), leftIndent=14, spaceAfter=2) for i in items],
                              bulletType="bullet", start="•", bulletColor=VIOLET, leftIndent=14))
    story.append(Spacer(1, 5))
    text.extend(f"- {plain(i)}" for i in items)


def qa(question, answer):
    story.append(KeepTogether([Paragraph(question, Q), Paragraph(answer, P)]))
    text.append(f"Q: {plain(question)}\nA: {plain(answer)}")


def table(head, rows, widths):
    data = [[Paragraph(c, HEAD) for c in head]] + [[Paragraph(c, CELL) for c in r] for r in rows]
    t = Table(data, colWidths=[w * inch for w in widths], repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), VIOLET), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PALE]), ("LINEBELOW", (0, 0), (-1, -1), .5, LINE),
                           ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    story.extend([t, Spacer(1, 8)])
    text.extend(" | ".join(plain(c) for c in r) for r in [head] + rows)


def module(name, what, can, how=None, faq=()):
    story.append(KeepTogether([Paragraph(name, H2), Paragraph(what, P), Paragraph(f"What you can do in {name}", H3), Spacer(1, 40)]))
    story[-1]._content.pop()
    text.extend([f"\n## {name}", plain(what), f"What you can do in {name}:"])
    bullets(can)
    if how:
        story.append(KeepTogether([Paragraph("How it works", H3), Paragraph(how, P)]))
        text.append(f"How it works: {plain(how)}")
    for question, answer in faq:
        qa(question, answer)


# ---------------------------------------------------------------- cover and contents
story += [Spacer(1, 1.6 * inch), Paragraph("MedRad", style("brand", fontName="Helvetica-Bold", fontSize=15, leading=20, textColor=VIOLET)),
          Paragraph("Customer agent knowledge base", style("title", fontName="Helvetica-Bold", fontSize=30, leading=36, textColor=INK, spaceAfter=12)),
          Paragraph("What MedRad is, what each module does, how customers pay, and how to answer the questions visitors ask.",
                    style("sub", fontSize=13, leading=19, spaceAfter=20)),
          Paragraph(f"For the customer-facing agent on the MedRad website. Last updated {UPDATED}.", P)]
h1("Contents")
story.append(TableOfContents(levelStyles=[TOC1, TOC2], dotsMinLevel=-1))

# ---------------------------------------------------------------- 1
h1("1. How the agent should use this document")
p("The agent talks to visitors on the MedRad website. Some are thinking about using MedRad. Others are customers of a company that uses MedRad, and have received an invoice, quotation or agreement link.")
h3("Rules for answering")
bullets([
    "Answer only from this document. If the answer is not here, say so plainly and point the visitor to the MedRad team.",
    "Keep answers short: one to three sentences, then offer more detail.",
    "Describe what MedRad does today. Do not promise future features or dates. Custom modules are scoped by the MedRad team with the customer before anything is agreed: never say something will be built.",
    "Do not give prices, discounts, contract terms or delivery times. None are in this document.",
    "Do not make up a phone number, email address or office address. None are in this document.",
    "Do not claim certifications or legal compliance, such as HIPAA, SOC 2 or FDA approval. Pass these questions to the MedRad team.",
    "Never ask for a password, a card number, bank details, or patient or health information. If a visitor types any of these, ask them not to share it in chat.",
    "The agent cannot see accounts, invoices, payments or service requests. It cannot look anything up, change a record or take a payment.",
    "Do not give medical advice, or advice on operating or repairing medical equipment. For an equipment emergency, tell the visitor to follow their facility's procedures and call their service provider directly.",
])
h3("When to hand over to a person")
table(["The visitor asks about", "What to say"], [
    ["Pricing, plans, contracts, trials or a demo", "The MedRad team will answer this. Point them to the Request a demo button on the website."],
    ["Their own invoice, payment, refund, quotation or agreement", "The company that sent the link can help. Its details are on the document or in the email the link came in."],
    ["A sign-in problem, a forgotten password or a missing module", "The MedRad administrator at their own company can help."],
    ["Security reviews, compliance, data location or data agreements", "The MedRad team will answer this directly."],
    ["Integrations, data import, or anything not in this document", "Say you do not have details on it, and that the MedRad team can confirm."],
], [2.7, 4.1])

# ---------------------------------------------------------------- 2
h1("2. MedRad in brief")
bullets([escape(line[2:]) for line in POSITIONING.read_text(encoding="utf-8").splitlines() if line.startswith("- ")])
p("MedRad keeps facilities, equipment, service requests, inspections, sales, rentals and invoices in one system, so a job goes from request to paid invoice without retyping. It also covers the people side: HR, attendance, timesheets and leave.")
h3("What makes it useful")
bullets([
    "<b>One record.</b> A service request already knows the facility and the equipment. Its hours and parts go straight into the invoice.",
    "<b>One billing screen.</b> Service, inspection, sales and rental invoices are handled in the same place.",
    "<b>Payment links.</b> Customers open a secure link, see the full invoice and pay. They do not need a MedRad account.",
    "<b>A view for each role.</b> Administrators, technicians, HR managers, facility staff and clients each see the modules meant for them.",
    "<b>Works in a browser.</b> MedRad runs on computers and in phone browsers, so technicians can update jobs on site.",
])
h3("How one job moves through MedRad")
table(["Step", "What happens"], [
    ["1. A request comes in", "A service request is created with the facility and the equipment attached, and a priority."],
    ["2. A technician is assigned", "The job appears on the technician's list."],
    ["3. The work is logged", "The technician records notes, working hours, parts used and travel."],
    ["4. The invoice is created", "The service fee, labor, parts and travel come from the job."],
    ["5. The customer pays", "The invoice goes out as a secure link. The payment is recorded on the invoice."],
], [2.1, 4.7])

# ---------------------------------------------------------------- 3 and 4
h1("3. Who uses MedRad")
p("Each person signs in with their own account and role. A role comes with standard access, and an administrator can change what each person may open, view, add, edit or delete, module by module.")
table(["Role", "What they usually do in MedRad"], [
    ["Super Admin", "Has full access to every module, including users and permissions."],
    ["Admin", "Runs daily operations: service, inspections, sales, rentals, inventory, billing, leads, reports and HR."],
    ["Facility Admin and Facility Manager", "Work for one facility: service requests, equipment, parts, sales, rentals and billing."],
    ["Technician", "Carries out service requests and inspections, logs hours and parts, and uses the calendar and chat."],
    ["HR Manager", "Manages employees, attendance, leave, timesheets, payroll and recruitment."],
    ["Employee", "Uses self-service pages for attendance, timesheets, leave and policies, plus the calendar and chat."],
    ["Client", "A customer who signs in to see their own facility, equipment, service requests, inspections and invoices, and can raise a service request."],
], [2.1, 4.7])
qa("Do customers need an account?", "No. Customers can open and pay an invoice from its link without an account. A company can also give a customer a Client account, so they can see their own records and raise service requests.")
qa("Can one person have more than one job?", "Yes. For example, an administrator can also be marked as a technician, so jobs can be assigned to them.")

h1("4. All modules at a glance")
table(["Module", "What it is for"], [
    ["Dashboard", "Key numbers, revenue and alerts in one view"],
    ["Facilities", "The hospitals, clinics and sites a company serves"],
    ["Facility Inventory", "The medical equipment at each facility"],
    ["Service Requests", "Repairs and service jobs, from new to completed"],
    ["Inspections", "Scheduled and on-demand equipment inspections with reports"],
    ["Test Equipment", "The tools used for service and inspection work"],
    ["Sales", "Quotations and invoices for parts and equipment"],
    ["Lease to Own", "Installment agreements that end in ownership"],
    ["Rentals", "Equipment rental agreements with repeating billing"],
    ["Parts Inventory", "Stock, batches, serial numbers and stock movements"],
    ["Leads", "Possible customers and where they stand"],
    ["Billing", "All invoices, payments, refunds and bulk invoices"],
    ["Reports", "Service reports, inspection reports and service history"],
    ["HR", "Employees, leave, timesheets, payroll, recruitment and documents"],
    ["Attendance", "Check-in, check-out and breaks, with review by HR"],
    ["Self-service", "My Attendance, My Timesheets, My Leave, and Policies and Notices"],
    ["Calendar", "Personal events, team meetings and technician schedules"],
    ["Chat", "Messages, group workspaces, files, and voice and video calls"],
    ["Users", "Accounts, roles and permissions"],
], [2.1, 4.7])

# ---------------------------------------------------------------- 5
h1("5. Service and equipment modules")
module("Dashboard", "The Dashboard shows how the business is doing for a chosen period and compares it with an earlier one.", [
    "See net revenue collected, services completed, inspections completed and new facilities.",
    "See alerts such as critical service requests, overdue inspections, low stock and expiring parts.",
    "Open the related module from a number or an alert.",
], faq=[("Does everyone see the same dashboard?", "No. The dashboard shows only what a person's access allows them to see.")])
module("Facilities", "Facilities holds every hospital, clinic or site a company serves, with its contacts, billing details, equipment, departments and users.", [
    "Record contacts, addresses, time zone and operating hours.",
    "Group sites under a parent facility.",
    "Keep separate billing contacts and addresses, and mark a facility as tax exempt.",
    "Store documents with the facility.",
    "Give a facility a service tier. A tier sets its response time, labor rate, service call fee, maintenance fee and mileage rate.",
    "Export facility information.",
], faq=[("Can MedRad handle a hospital group with many sites?", "Yes. Sites can be linked to a parent facility, and one bulk invoice can cover several facilities.")])
module("Facility Inventory", "Facility Inventory is the list of medical equipment at each facility.", [
    "Record the asset number, make, model, serial number, department, location and picture.",
    "Sort equipment by type, such as imaging, patient monitoring, laboratory or treatment.",
    "Record purchase details, warranty and coverage dates, and risk priority.",
    "Track preventive maintenance (PM) dates and the inspection form each device uses.",
    "Export the equipment list as a spreadsheet file (CSV).",
], faq=[("Is service work linked to the device?", "Yes. Service requests and inspections are made for a specific piece of equipment, so its work can be looked up.")])
module("Service Requests", "Service Requests tracks every repair or service job, from the first report to the paid invoice.", [
    "Create a request for a facility and its equipment, with a priority of low, medium, high or critical.",
    "Assign or reassign a technician.",
    "Log work sessions with start and end times, or enter total hours.",
    "Record notes, parts used, test equipment used, travel charges and mileage.",
    "Send a quotation for the work and get it authorized.",
    "Create the invoice from the job, and print a service report.",
    "Reopen a completed request when more work is needed.",
], "A request starts as New, becomes Assigned and then In Progress. It can wait on parts, on approval, or on a depot or vendor repair. It ends as Completed or Cancelled.", [
    ("Can a customer raise a service request?", "Yes, if the company has given them a Client account. They can then follow its status."),
    ("Can technicians use it on site?", "Yes. MedRad works in a phone browser, so technicians can open their jobs and log work on site."),
])
module("Inspections", "Inspections covers scheduled compliance checks and on-demand checks of medical equipment.", [
    "Schedule inspections monthly, quarterly, semi-annually or annually, or start an instant inspection.",
    "Group many devices at one facility into one work order.",
    "Build inspection forms with text, numbers, dates, choices, tables and signatures.",
    "Record a pass or fail result and complete the technician's report.",
    "Print a report or save it as a PDF.",
    "Create an invoice for the inspection work, including travel.",
], "An inspection is Upcoming, then In Progress, then Completed or Closed. Inspections past their date show as Overdue.", [
    ("Can we use our own inspection forms?", "Yes. MedRad has a form builder, so a company can create its own forms and use them for the right equipment."),
    ("Does MedRad make us compliant with a regulation?", "MedRad helps a team schedule, record and report inspections. Whether that meets a specific regulation is something to confirm with the MedRad team and your own compliance staff."),
])
module("Service and Inspection Quotations", "A company can also send a quotation for service or inspection work before there is any request.", [
    "List parts, labor and other lines, with a description and price.",
    "Address it to a facility, or to a customer who is not in the system yet.",
    "Share it by a secure link. The customer can view it and save it as a PDF.",
])
module("Test Equipment", "Test Equipment is the catalog of tools a team uses during service and inspection work.", [
    "Record the model, serial number, description and picture.",
    "Note which technician has it and its status.",
    "Select the test equipment used on a service request.",
])

# ---------------------------------------------------------------- 6
h1("6. Sales, rental and stock modules")
module("Sales", "Sales covers quotations and invoices for parts and equipment.", [
    "Build a quotation from parts marked for sale, with discounts, shipping, setup and other charges.",
    "Include a trade-in, so the value of the customer's old equipment is credited.",
    "Send it by a secure link for the customer to review and sign.",
    "Revise a quotation and keep its history.",
    "Turn a quotation into an invoice, or create an invoice directly.",
    "Record payments and refunds, and follow the sale to completion.",
], faq=[
    ("Can a customer approve a quotation online?", "Yes. The customer opens the link, reviews the quotation, types their full legal name as an electronic signature and accepts the terms."),
    ("What if a customer does not agree with a quotation?", "They can decline it or ask for changes from the same link. The company can then send a revised quotation."),
])
module("Lease to Own", "Lease to Own lets a customer pay for equipment in installments and own it after the last payment.", [
    "Set the down payment, number of installments and schedule: weekly, every two weeks, monthly or quarterly.",
    "Show the customer the full payment schedule before they sign.",
    "Let the customer sign online and save a card, so each payment is taken on its due date.",
    "Offer an early buyout, which the customer can start from their link.",
], "The lease price is the cash price plus a markup that is fixed at the start. Interest is not added. Sales tax is charged on each payment as it falls due. An agreement can include a grace period and a late fee.", [
    ("What happens if the customer pays off a lease early?", "With an early buyout, the customer pays the part of the cash price that is still unpaid, and the markup not yet due is waived. Taxes and any late fees owed can still apply. The exact figure comes from the company that issued the agreement."),
])
module("Rentals", "Rentals manages equipment that is rented out, from the agreement to the return.", [
    "Create agreements with a start and end date, delivery address and security deposit.",
    "Bill daily, weekly, every two weeks, monthly, quarterly or on a custom schedule.",
    "Add delivery, setup, training and other fees, and apply discount packages.",
    "Send the agreement by link for the customer to review, sign and pay.",
    "Charge a saved card automatically on each billing date, if the customer agrees.",
    "Handle extensions, returns, final invoices and the deposit.",
], "The customer signs the agreement online and pays the first invoice. Later invoices follow the billing schedule. When the equipment comes back, staff record its condition and settle the deposit, which can be refunded or used for deductions.", [
    ("Can a customer extend a rental?", "Yes. They can ask for a new end date or more billing periods from their agreement link. Staff review it and send the extension for the customer to accept."),
    ("Can a customer ask for changes before signing?", "Yes. They can send a message from the agreement link. Staff then send a revised agreement to sign."),
    ("Can a customer remove a saved card?", "Yes, from their agreement link. Card details are held by Square, not by MedRad."),
])
module("Parts Inventory", "Parts Inventory tracks the stock used for service, sales and rentals.", [
    "Register parts with part number, make, model, serial number, batch and expiry date.",
    "Mark parts for sale or for rental.",
    "Record every stock movement, including transfers between facilities.",
    "Set reorder levels, and see low stock and expiring parts.",
    "Capture parts with a phone: take a photo, set the quantity and add the details later.",
    "Export the parts list as a spreadsheet file (CSV).",
], faq=[("Do service, sales and rentals share the same stock?", "Yes. Parts used on jobs, sold or rented out all come from the same inventory.")])
module("Leads", "Leads helps a company follow up possible customers.", [
    "Record the name, company, contact details and source, such as website, referral, phone call or trade show.",
    "Move a lead through the stages: New, Contacted, Qualified, Proposal sent, then Won or Lost.",
    "Record what was won and its value, or why the lead was lost.",
])

# ---------------------------------------------------------------- 7
h1("7. Billing, payments and reports")
module("Billing", "Billing is one screen for every invoice: service, inspection, sales and rental.", [
    "See what is pending, partly paid, paid, overdue or cancelled.",
    "Send an invoice as a secure payment link.",
    "Combine invoices from one or more facilities into one bulk invoice, with one total and one link.",
    "Take card payments, and check the ACH and cheque payments that customers report.",
    "Record refunds.",
    "Print invoices or save them as PDF.",
])
h2("How customers pay an invoice")
table(["Way to pay", "How it works"], [
    ["Card", "Paid on the invoice page through Square. A card processing fee is added. The fee and the total are shown before the customer pays."],
    ["ACH bank transfer", "The customer sends the transfer from their bank, then reports it on the invoice page. They can attach proof. The company checks it before it counts as paid."],
    ["MBMTS ACH", "The same as ACH, using the bank details given on the invoice page."],
    ["Cheque", "The customer sends the cheque and reports it on the invoice page. The company checks it before it counts as paid."],
], [1.6, 5.2])
qa("Is there a fee for paying by card?", "Yes. A card processing fee is added to card payments, and the customer sees it before paying. ACH and cheque payments do not have this fee.")
qa("Can I pay part of an invoice?", "Yes, by card from the invoice link. Enter the amount to pay, from $1 up. The rest stays open on the same invoice. Rental and lease agreement payments are paid in full.")
qa("Is my card number stored by MedRad?", "No. Square takes the card details, so MedRad never stores card numbers. If a customer saves a card for rental or lease payments, Square holds it.")
qa("I paid by ACH or cheque. Why does my invoice still show as unpaid?", "These payments are checked by the company before they count, so the invoice can still show as open until then. If it takes longer than expected, contact the company that sent the invoice.")
qa("My invoice link does not work. What should I do?", "Check that the whole link was opened. If it still does not work, ask the company that sent it for a new one. An invoice that is being updated can also be unavailable for a short time.")
qa("Who do I contact about a refund?", "The company that sent the invoice. Its billing staff handle refunds.")
qa("How do I know a link is genuine?", "Check that it came from a company you work with and that the invoice number and details match your records. If unsure, call the company on a number you already have. Never send card details by chat or email.")
h2("What customers can open by link")
table(["Link", "What the customer can do, without an account"], [
    ["Service, inspection, sales or rental invoice", "View it, pay by card, or report an ACH or cheque payment"],
    ["Bulk invoice", "View the summary and every invoice in it, and pay them together"],
    ["Sales quotation", "Review and sign it, ask for changes, or decline it"],
    ["Quotation on a service request", "Review it, and pay once it is authorized"],
    ["Service or inspection quotation sent before any request", "View it and save it as a PDF"],
    ["Rental agreement", "Review and sign it, pay, save a card, or ask for changes or an extension"],
    ["Lease-to-own agreement", "Review and sign it, pay installments, save a card, or start an early buyout"],
], [2.7, 4.1])
module("Reports", "Reports is a read-only library of service and inspection work for the facilities a person is allowed to see.", [
    "Open service reports, inspection reports and service request history.",
    "Filter by date and other details.",
    "Print a report.",
])

# ---------------------------------------------------------------- 8
h1("8. People and team modules")
module("HR", "HR keeps employee records and people processes in one place.", [
    "Manage employees, announcements, holidays and meetings.",
    "Set leave types and allowances, and approve or reject requests.",
    "Review timesheets and approve overtime.",
    "Run payroll, with pay settings and tax brackets.",
    "Manage job openings, candidates, offers and onboarding checklists.",
    "Record awards, promotions, resignations and terminations.",
    "Publish documents and policies, ask staff to acknowledge them, and keep contracts.",
])
module("Attendance", "Attendance records check-in, check-out and breaks.", [
    "Check in and out with face recognition, once a person is enrolled.",
    "Let HR review entries that need a second look.",
    "Set attendance policies, such as late grace and overtime, and assign them to people.",
    "See attendance history for each employee.",
], "Timesheets can be built from attendance records, so hours are not entered twice. Employees see their own record and can question an entry they think is wrong.", [
    ("Does MedRad track employees?", "MedRad has an optional work-tracking feature for a company's own staff. It is switched on per person and collects nothing until that person has agreed. It keeps data only from their working shift. For what it covers, speak to the MedRad team, or to HR if you are an employee."),
])
module("Self-service", "Every employee has their own pages, without access to anyone else's HR records.", [
    "<b>My Attendance:</b> see check-ins and check-outs.",
    "<b>My Timesheets:</b> log daily work and follow its approval.",
    "<b>My Leave:</b> ask for time off and see the decision.",
    "<b>Policies and Notices:</b> read company policies, notices, leave allowances and holidays.",
])
module("Calendar", "Calendar brings personal events, team meetings and technician schedules together.", [
    "Add personal and group events.",
    "Schedule one or more technicians, with a location.",
    "See when a technician's schedule clashes with another.",
])
module("Chat", "Chat keeps team conversations inside MedRad.", [
    "Send direct messages and files.",
    "Create group workspaces.",
    "Start voice and video calls, and plan meetings.",
])
module("Users", "Users is where administrators manage accounts and access.", [
    "Create, activate and deactivate accounts.",
    "Give each person a role.",
    "Fine-tune what a person may open, view, add, edit or delete in each module.",
], faq=[
    ("Can I create an account myself?", "Anyone can fill in the sign-up form, but the account does not work until an administrator approves it. If your company uses MedRad, ask your administrator. If you are thinking about using MedRad, choose Request a demo instead."),
    ("I forgot my password. What do I do?", "Ask the MedRad administrator at your company. The website agent cannot reset passwords."),
    ("Why can't I see a module?", "Your role may not include it, or it may not be part of your company's subscription. Your administrator can tell you."),
])
module("AI Assistant", "MedRad includes an AI assistant for signed-in users, where it is switched on. Each person gets answers only from the records their role can see.", [
    "Ask questions about the company's own MedRad records, by typing or speaking.",
    "Get answers based on those records.",
], faq=[("Is the website agent the same as the AI Assistant in MedRad?", "No. The website agent answers general questions about MedRad and cannot see any company's records.")])

# ---------------------------------------------------------------- 9 and 10
h1("9. General questions")
for question, answer in [
    ("What is MedRad?", "MedRad is service software for biomedical teams. It keeps facilities, equipment, service requests, inspections, sales, rentals and invoices in one system, along with HR and attendance."),
    ("Who is MedRad for?", "Companies and teams that service, inspect, sell or rent medical equipment for healthcare facilities."),
    ("How much does MedRad cost?", "I don't have pricing details. The MedRad team can go through this with you. Please use the Request a demo button."),
    ("Can I see MedRad before deciding?", "Yes. The Tour section on this website shows the app with sample data in about 40 seconds. You can also request a demo."),
    ("Do I need to install anything?", "No. The main MedRad app runs in a web browser on a computer or a phone."),
    ("Can we use only some of the modules?", "Access can be set module by module for each person. Which modules come with a subscription is a question for the MedRad team."),
    ("Can several facilities be billed together?", "Yes. A bulk invoice puts several facilities on one total and one payment link."),
    ("Can MedRad charge rentals automatically?", "Yes. When the customer agrees and saves a card, rental payments are charged on their billing dates."),
    ("Is MedRad only for service work?", "No. Service, inspections, sales, lease to own and rentals share the same facilities and billing."),
    ("Does MedRad connect to our accounting or hospital system?", "I don't have details on integrations other than card payments through Square. The MedRad team can tell you what is possible."),
    ("Can you move our existing data into MedRad?", "Please ask the MedRad team. They will need to know what system you use and what you want to bring over."),
    ("Is MedRad an electronic health record (EHR)?", "No. MedRad manages medical equipment, service work and billing. It is not a patient record system. Patient-facing features are not part of MedRad today; the MedRad team can assess them as a custom requirement."),
    ("Is MedRad HIPAA compliant?", "I can't confirm compliance or certifications. Please ask the MedRad team, who can answer security and compliance questions directly."),
]:
    qa(question, answer)

h1("10. Security, privacy and words to know")
h2("Security and privacy in plain words")
bullets([
    "People sign in with their own account and see only what their role and permissions allow.",
    "New sign-ups do not work until an administrator approves them.",
    "Card payments go through Square. MedRad does not store card numbers.",
    "Invoice, quotation and agreement links are private. Anyone who has the link can open that document, so customers should not forward it to people who should not see it.",
    "The website agent has no access to company or customer records.",
])
p("For anything deeper, such as certifications, data location, backups or a security questionnaire, hand the visitor over to the MedRad team.")
h2("Words used in MedRad")
table(["Word", "Meaning"], [
    ["ACH", "A bank-to-bank transfer in the United States"],
    ["Asset", "One piece of medical equipment, with its own asset number"],
    ["Bulk invoice", "Several invoices put on one total and one payment link"],
    ["Facility", "A hospital, clinic or other site that is served"],
    ["Modality", "A type of medical equipment, such as imaging or patient monitoring"],
    ["PM", "Preventive maintenance: planned service that keeps equipment working"],
    ["Quotation", "A priced offer sent to a customer before the work or sale"],
    ["Square", "The payment company that processes card payments on MedRad invoices"],
    ["Tier", "A service level that sets a facility's response time and rates"],
    ["Work order", "A group of inspections done together at one facility"],
], [1.6, 5.2])


class Doc(BaseDocTemplate):
    def beforeDocument(self):
        self.marks = 0

    def afterFlowable(self, flowable):
        level = {"H1": 0, "H2": 1}.get(getattr(getattr(flowable, "style", None), "name", ""))
        if level is None or flowable.getPlainText() == "Contents":
            return
        self.marks += 1
        key = f"s{self.marks}"
        self.canv.bookmarkPage(key)
        self.canv.addOutlineEntry(flowable.getPlainText(), key, level, level == 0)
        self.notify("TOCEntry", (level, flowable.getPlainText(), self.page, key))


def footer(canv, doc):
    if doc.page == 1:
        return
    canv.saveState()
    canv.setFont("Helvetica", 8)
    canv.setFillColor(colors.HexColor("#6B6884"))
    canv.drawString(.85 * inch, .5 * inch, f"MedRad customer agent knowledge base, {UPDATED}")
    canv.drawRightString(LETTER[0] - .85 * inch, .5 * inch, str(doc.page))
    canv.restoreState()


doc = Doc(str(OUT), pagesize=LETTER, title="MedRad customer agent knowledge base", author="MedRad",
          subject="Facts for the customer-facing agent on the MedRad website")
doc.addPageTemplates(PageTemplate(frames=[Frame(.85 * inch, .8 * inch, LETTER[0] - 1.7 * inch, LETTER[1] - 1.55 * inch, 0, 0, 0, 0)], onPage=footer))
doc.multiBuild(story)
print(OUT)
TEXT_OUT.write_text(f"# MedRad customer agent knowledge base ({UPDATED})\n" + "\n".join(text).strip() + "\n", encoding="utf-8")
print(TEXT_OUT)
