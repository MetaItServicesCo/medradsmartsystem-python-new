/**
 * What a customer sees through a sales or rental invoice link, without signing
 * in: the invoice as Billing prints it, paying its balance by Square, or
 * reporting an ACH, MBMTS ACH or cheque payment for Billing to check. Nothing else.
 */
import { useParams } from 'react-router-dom'
import {
  fetchPublicCustomerInvoice, payPublicCustomerInvoice, reportPublicCustomerInvoicePayment, type CustomerInvoiceKind,
} from '@/api/customerInvoiceLinks'
import PublicInvoicePayPage from '@/components/Billing/PublicInvoicePayPage'
import { bulkInvoicePageHtml } from '@/utils/bulkInvoiceHtml'
import { printStyles } from '@/utils/invoiceDocumentStyles'
import { printHtmlDocument } from '@/utils/printHtmlDocument'

const PublicCustomerInvoice = ({ kind }: { kind: CustomerInvoiceKind }) => {
  const { token = '' } = useParams()
  return (
    <PublicInvoicePayPage
      token={token}
      kind={`${kind}-invoice`}
      fetchInvoice={link => fetchPublicCustomerInvoice(kind, link)}
      payByCard={(link, data) => payPublicCustomerInvoice(kind, link, data)}
      reportPayment={(link, report) => reportPublicCustomerInvoicePayment(kind, link, report)}
      // The same page a bulk invoice's link shows for it.
      buildHtml={async document => `${printStyles}${await bulkInvoicePageHtml({ invoice_number: String(document.invoice_number || ''), type_label: kind, kind, document })}`}
      print={printHtmlDocument}
    />
  )
}

export default PublicCustomerInvoice
