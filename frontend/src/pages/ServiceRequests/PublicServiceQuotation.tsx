/**
 * What a facility sees through a service quotation's link, without signing in,
 * once the quotation is authorized: the quotation as Billing prints it, paying
 * its balance by Square, or reporting an ACH, MBMTS ACH or cheque payment for
 * Billing to check. Nothing else.
 */
import { useParams } from 'react-router-dom'
import {
  fetchPublicServiceQuotation, payPublicServiceQuotation, reportPublicServiceQuotationPayment, type ServiceQuotationDocument,
} from '@/api/serviceQuotationLinks'
import PublicInvoicePayPage from '@/components/Billing/PublicInvoicePayPage'
import { buildPrintableHtml } from '@/components/Billing/InvoicePrintDialog'
import { printStyles } from '@/utils/invoiceDocumentStyles'
import { printHtmlDocument } from '@/utils/printHtmlDocument'

// As Billing prints a service quotation (pages/Sales/Billing.tsx, its printable item and line items).
const quotationHtml = (doc: ServiceQuotationDocument) => `${printStyles}${buildPrintableHtml(
  {
    invoice_number: doc.quotation_number,
    invoice_type: 'quotation', // Its eyebrow reads "Service quotation".
    reference_number: doc.request_number || '-',
    customer_name: doc.facility_name || '-',
    customer_email: null,
    facility_name: doc.facility_name || '-',
    subtotal: Number(doc.subtotal || 0),
    tax_amount: Number(doc.tax_amount || 0),
    discount_amount: 0,
    total_amount: Number(doc.total_amount || 0),
    amount_paid: Number(doc.amount_paid || 0),
    balance_due: Number(doc.balance_due || 0),
    status: doc.status,
    issue_date: doc.created_at,
    notes: doc.description || null,
    document_notes: doc.notes,
    summary_rows: [],
    card_fee_amount: Number(doc.card_fee_amount || 0),
    card_fee_label: 'Card processing fee',
  },
  'invoice',
  doc.line_items.map(line => ({
    item_number: doc.quotation_number,
    description: line.description,
    quantity: Number(line.quantity || 0),
    unit_price: Number(line.unit_price || 0),
    shipping_fee: 0,
    setup_fee: 0,
    condition: line.no_tax ? `${line.item_type} · No tax` : line.item_type,
    total_amount: Number(line.total || 0),
  })),
  [],
  'Service',
  'Quotation',
  '#6550BD',
  'Qty',
)}`

const PublicServiceQuotation = () => {
  const { token = '' } = useParams()
  return (
    <PublicInvoicePayPage
      token={token}
      kind="service-quotation"
      noun="Quotation"
      fetchInvoice={fetchPublicServiceQuotation}
      payByCard={payPublicServiceQuotation}
      reportPayment={reportPublicServiceQuotationPayment}
      buildHtml={quotationHtml}
      print={printHtmlDocument}
    />
  )
}

export default PublicServiceQuotation
