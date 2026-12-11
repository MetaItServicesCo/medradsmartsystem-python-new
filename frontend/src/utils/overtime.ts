/** Overtime: paid in its policy's currency (USD or PKR), once HR approves it. */

export const OVERTIME_CURRENCIES = ['USD', 'PKR'] as const

const SIGN: Record<string, string> = { USD: '$', PKR: 'Rs ' }

/** 1500 in PKR -> "Rs 1,500.00"; 12.5 in USD -> "$12.50". */
export const moneyIn = (amount: number | string | null | undefined, currency?: string | null) =>
  `${SIGN[currency || 'USD'] ?? `${currency} `}${Number(amount || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`

// `short` is for a column already headed Overtime.
export const OVERTIME_STATUS: Record<string, { label: string; short: string; color: 'warning' | 'success' | 'error' }> = {
  pending: { label: 'Overtime pending', short: 'Pending', color: 'warning' },
  approved: { label: 'Overtime approved', short: 'Approved', color: 'success' },
  rejected: { label: 'Overtime rejected', short: 'Rejected', color: 'error' },
}
