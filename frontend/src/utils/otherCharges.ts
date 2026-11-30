/**
 * Other charges: named, optional charges on a Sales quotation line or a rental
 * item, beside Shipping & Packing, Delivery & Setup and Labor
 * (backend/app/utils/other_charges.py). A charge is printed only when its
 * amount is more than $0. A rental charge also says which invoice bills it.
 */

export type OtherChargeBillOn = 'first' | 'period' | 'every' | 'last'

export interface OtherCharge {
  /** Kept by the server; sent back on edit so a billed charge is not billed again. */
  id?: string | null
  label: string
  amount: number
  taxable: boolean
  bill_on?: OtherChargeBillOn
  period?: number | null
}

export const MAX_OTHER_CHARGES = 10
export const OTHER_CHARGE_LABEL_MAX = 60
export const DEFAULT_OTHER_CHARGE_LABEL = 'Others'
const MAX_AMOUNT = 99_999_999.99

export const OTHER_CHARGE_BILL_ON: { value: OtherChargeBillOn; label: string }[] = [
  { value: 'first', label: 'First invoice' },
  { value: 'period', label: 'Invoice number…' },
  { value: 'every', label: 'Every invoice' },
  { value: 'last', label: 'Last invoice' },
]

export const newOtherCharge = (rental = false): OtherCharge => ({
  label: DEFAULT_OTHER_CHARGE_LABEL,
  amount: 0,
  taxable: false,
  ...(rental ? { bill_on: 'first' as const, period: null } : {}),
})

const cents = (value: unknown) => Math.round(Number(value || 0) * 100)

/** A charge as the API returns it, as the forms keep it. */
export const otherChargesFrom = (raw: unknown, rental = false): OtherCharge[] => (Array.isArray(raw) ? raw : [])
  .filter(charge => charge && typeof charge === 'object')
  .map((charge: any) => ({
    id: charge.id || null,
    label: String(charge.label || DEFAULT_OTHER_CHARGE_LABEL),
    amount: cents(charge.amount) / 100,
    taxable: Boolean(charge.taxable),
    ...(rental ? {
      bill_on: (['first', 'period', 'every', 'last'].includes(charge.bill_on) ? charge.bill_on : 'first') as OtherChargeBillOn,
      period: charge.bill_on === 'period' && charge.period ? Number(charge.period) : null,
    } : {}),
  }))

/** The charges for a save: names tidied, a blank name sent as Others. */
export const otherChargesPayload = (charges: OtherCharge[] | undefined, rental = false) => (charges || []).map(charge => ({
  ...(charge.id ? { id: charge.id } : {}),
  label: charge.label.replace(/\s+/g, ' ').trim() || DEFAULT_OTHER_CHARGE_LABEL,
  amount: cents(charge.amount) / 100,
  taxable: Boolean(charge.taxable),
  ...(rental ? {
    bill_on: charge.bill_on || 'first',
    period: charge.bill_on === 'period' ? Number(charge.period || 0) : null,
  } : {}),
}))

/** All of the charges, and the taxed part, to the cent. */
export const otherChargesTotal = (charges: OtherCharge[] | undefined) => {
  let total = 0
  let taxable = 0
  for (const charge of charges || []) {
    const amount = Math.max(0, cents(charge.amount))
    total += amount
    if (charge.taxable) taxable += amount
  }
  return { total: total / 100, taxable: taxable / 100 }
}

/** What is wrong with a set of charges, as the server would say it; nothing when they can be saved. */
export const otherChargesProblem = (charges: OtherCharge[] | undefined, rental = false): string | null => {
  const list = charges || []
  if (list.length > MAX_OTHER_CHARGES) return `A line can have at most ${MAX_OTHER_CHARGES} other charges`
  for (const charge of list) {
    const name = charge.label.replace(/\s+/g, ' ').trim() || DEFAULT_OTHER_CHARGE_LABEL
    if (name.length > OTHER_CHARGE_LABEL_MAX) return `"${name.slice(0, 20)}…" is longer than ${OTHER_CHARGE_LABEL_MAX} characters`
    const amount = Number(charge.amount)
    if (!Number.isFinite(amount) || amount < 0) return `Enter an amount of $0.00 or more for ${name}`
    if (amount > MAX_AMOUNT) return `The amount for ${name} is too large`
    if (rental && charge.bill_on === 'period') {
      const period = Number(charge.period)
      if (!Number.isInteger(period) || period < 2 || period > 1200) return `Enter the invoice number for ${name}: 2 or later`
    }
  }
  return null
}

const usd = (value: number) => `$${value.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`

/** The printed cells of a line's charges: only those with a value. */
export const otherChargeCells = (raw: unknown, prefix: string | number) => otherChargesFrom(raw)
  .filter(charge => charge.amount > 0)
  .map((charge, index) => ({ id: `other-${prefix}-${charge.id || index}`, label: charge.label, value: usd(charge.amount) }))

export const billOnLabel = (charge: Pick<OtherCharge, 'bill_on' | 'period'>) => {
  if (charge.bill_on === 'period') return `Invoice ${charge.period || '?'}`
  if (charge.bill_on === 'every') return 'Every invoice'
  if (charge.bill_on === 'last') return 'Last invoice'
  return 'First invoice'
}

/** A rental item's charges billed by a scheduled period's invoice (the server's rental_charges_for_period). */
export const rentalChargesForPeriod = (charges: OtherCharge[] | undefined, period: number) => (charges || []).filter(charge => (
  cents(charge.amount) > 0 && (
    charge.bill_on === 'every'
    || ((charge.bill_on || 'first') === 'first' && period === 1)
    || (charge.bill_on === 'period' && Number(charge.period) === period)
  )
))
