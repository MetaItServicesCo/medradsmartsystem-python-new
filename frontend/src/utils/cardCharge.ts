/**
 * Paying part of a balance by card: what it charges, worked out exactly as the
 * server does (the fee on the amount paid, rounded half up to the cent), and
 * why an amount cannot be paid. The server checks it again before charging.
 */

/** Square takes no card payment under $1 (US); a smaller balance is paid as it is. */
export const MINIMUM_CARD_PAYMENT = 1

const DOLLARS_AND_CENTS = /^\d+(\.\d{1,2})?$/

const dollars = (cents: number) => `${Math.floor(cents / 100)}.${String(cents % 100).padStart(2, '0')}`

export const cardChargeFor = (amount: string, balance: string | number, percent: string, label: string) => {
  const text = amount.trim()
  const due = Math.round(Number(balance || 0) * 100)
  const minimum = Math.min(MINIMUM_CARD_PAYMENT * 100, due)
  const base = DOLLARS_AND_CENTS.test(text) ? Math.round(Number(text) * 100) : 0
  const problem = !DOLLARS_AND_CENTS.test(text) ? 'Enter the amount in dollars and cents'
    : base > due ? `Up to the balance, $${dollars(due)}`
    : base < minimum || base <= 0 ? `At least $${dollars(minimum)}`
    : ''
  // The percentage as a whole number over a power of ten, so the fee is exact: 3.5% is 35 / 1000.
  const [whole, fraction = ''] = String(percent || '0').split('.')
  const scale = 100 * 10 ** fraction.length
  const fee = Math.floor((2 * base * Number(`${whole}${fraction}`) + scale) / (2 * scale))
  return {
    problem,
    /** Less than the whole balance: sent as `amount`; the whole balance is sent as before. */
    partial: base !== due,
    charge: {
      base_amount: dollars(base),
      card_fee: dollars(fee),
      card_fee_percent: percent,
      card_fee_label: label,
      charge_amount: dollars(base + fee),
    },
  }
}
