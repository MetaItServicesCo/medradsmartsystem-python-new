/**
 * A service or inspection quotation as a document: the invoice sheet Billing
 * prints, titled Quotation, without what was paid or is owed. The same for
 * staff and for the customer's link, on screen, printed and as a PDF.
 */
import type { QuotationDocument, QuotationLine } from '@/api/customerQuotations'
import { buildPrintableHtml } from '@/components/Billing/InvoicePrintDialog'
import { printStyles } from '@/utils/invoiceDocumentStyles'
import { renderReportPdf } from '@/utils/serviceReportPdf'

export { quotationTotals } from '@/utils/quotationTotals'

const ACCENT = { service: '#7C3AED', inspection: '#2563EB' }
const MODULE = { service: 'Service', inspection: 'Inspection' }
const TYPE_LABEL: Record<string, string> = { part: 'Part', labor: 'Labor', other: 'Other' }
export const TAX_RATE_PERCENT = '8.25'

// A date alone ("2026-12-31") read as local midnight, so it never shows the day before.
const localDate = (value: string | null) => (value && /^\d{4}-\d{2}-\d{2}$/.test(value) ? `${value}T00:00:00` : value)

/** The sheet with its styles, to show in a frame or print on its own. */
export const quotationHtml = (quotation: QuotationDocument): string => {
  const kind = quotation.kind
  const sheet = buildPrintableHtml(
    {
      invoice_number: quotation.quotation_number,
      invoice_type: 'quotation',
      reference_number: quotation.facility_name || '-',
      customer_name: quotation.customer_name,
      customer_email: quotation.customer_email,
      customer_phone: quotation.customer_phone,
      customer_address: quotation.customer_address,
      facility_name: quotation.facility_name || '',
      subtotal: Number(quotation.subtotal),
      tax_amount: Number(quotation.tax_amount),
      discount_amount: 0,
      total_amount: Number(quotation.total_amount),
      amount_paid: 0,
      balance_due: Number(quotation.total_amount),
      status: 'quotation',
      issue_date: quotation.issue_date,
      due_date: localDate(quotation.valid_until),
      payment_method: null,
      document_notes: quotation.notes,
      labels: {
        billTo: 'Prepared For',
        reference: 'Facility',
        issued: 'Date',
        due: 'Valid until',
        tax: quotation.no_tax ? 'No tax' : quotation.tax_exempt ? 'Tax (Exempt)' : `Tax (${Number(quotation.tax_rate || TAX_RATE_PERCENT)}% on taxed lines, labor not taxed)`,
        condition: 'Type',
      },
    },
    'quotation',
    quotation.line_items.map((line, index) => ({
      item_number: String(index + 1),
      description: line.description,
      quantity: Number(line.quantity),
      unit_price: Number(line.unit_price),
      shipping_fee: 0,
      setup_fee: 0,
      condition: [TYPE_LABEL[line.item_type] || line.item_type, line.no_tax ? 'No tax' : ''].filter(Boolean).join(' · ') || null,
      total_amount: Number(line.total ?? 0),
    })),
    [],
    MODULE[kind],
    'Quotation',
    ACCENT[kind],
  )
  // A description or note pasted as paragraphs or a list keeps its line breaks.
  return `${printStyles}<style>.sheet table td:nth-child(2),.sheet .note{white-space:pre-line;overflow-wrap:anywhere}</style>${sheet}`
}

/** Download the quotation as a PDF file: QT-SVC-000001.pdf. */
export const downloadQuotationPdf = async (quotation: QuotationDocument) => {
  const html = `<!doctype html><html><head><meta charset="utf-8"/></head><body style="margin:0">`
    + `<section class="page">${quotationHtml(quotation)}</section>`
    + `<style>.sheet{width:100%!important;min-height:0!important;margin:0!important;box-shadow:none!important}</style></body></html>`
  const pdf = await renderReportPdf(html)
  pdf.save(`${quotation.quotation_number.replace(/[^A-Za-z0-9._-]+/g, '-')}.pdf`)
}
