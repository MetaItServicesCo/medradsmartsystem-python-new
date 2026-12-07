/** What was refunded on an invoice, as the server's refund_response sends it. */
export interface InvoiceRefunds {
  refunded_amount?: number | string | null
  refund_status?: string | null
  refunds?: { refunded_at: string; amount: number | string; method: string }[] | null
}

type RefundedInvoice = InvoiceRefunds & { amount_paid?: number | string | null }

export const refundedAmount = (invoice: InvoiceRefunds) => Number(invoice.refunded_amount || 0)

export const netPaid = (invoice: RefundedInvoice) => (
  Math.max(0, Number((Number(invoice.amount_paid || 0) - refundedAmount(invoice)).toFixed(2)))
)

/** The status to show. The invoice's own status still decides what can be done with it. */
export const invoiceStatus = (invoice: InvoiceRefunds & { status?: string | null }) => {
  const status = String(invoice.status || '')
  if (status === 'cancelled' || refundedAmount(invoice) <= 0) return status
  return invoice.refund_status === 'refunded' ? 'refunded' : 'partially_refunded'
}

/** The rows under "Paid" on an invoice: each refund, then what was kept. None without a refund. */
export const refundLines = (invoice: RefundedInvoice, money: (value: number) => string): [label: string, amount: string][] => {
  const refunded = refundedAmount(invoice)
  if (refunded <= 0) return []
  const refunds: [string, string][] = (invoice.refunds || []).map(refund => [
    `Refunded ${new Date(refund.refunded_at).toLocaleDateString('en-US', { month: '2-digit', day: '2-digit', year: 'numeric' })} (${refund.method})`,
    `-${money(Number(refund.amount || 0))}`,
  ])
  return [...(refunds.length ? refunds : [['Refunded', `-${money(refunded)}`] as [string, string]]), ['Net paid', money(netPaid(invoice))]]
}
