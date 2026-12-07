interface LedgerEntry {
  transaction_type: string
  amount: number
  is_square?: boolean
}

/** Whether a refund goes back to the card through Square. Same rule as the server's invoice_refunds.py. */
export const refundGoesToCard = (transactions: LedgerEntry[] | undefined, method: string) => {
  const entries = transactions || []
  const cardTotal = (type: string) =>
    entries.filter(t => t.transaction_type === type && t.is_square).reduce((sum, t) => sum + Number(t.amount || 0), 0)
  if (cardTotal('payment') - cardTotal('refund') <= 0) return false
  const paidOfflineToo = entries.some(t => t.transaction_type === 'payment' && !t.is_square)
  return !paidOfflineToo || !method || method.toLowerCase().includes('card')
}
