/**
 * A service or inspection quotation's subtotal, tax and total in cents, as the
 * server prices them (app/utils/service_tax.quotation_tax): each line to the
 * cent, 8.25% on every line but labor and a line staff marked no tax (a type of its own, "PM", is taxed) rounded half up, none
 * at all for a tax exempt facility. Whole cents only, so nothing drifts.
 */
export interface TotalsLine {
  item_type: string
  quantity: string | number
  unit_price: string | number
  /** Staff took the tax off this line. */
  no_tax?: boolean
}

const cents = (value: string | number) => Math.round(Number(value || 0) * 100)
// Half up on whole numbers: exact, whatever floating point would do.
const divideHalfUp = (numerator: number, divisor: number) => Math.floor((numerator + divisor / 2) / divisor)

export const quotationTotals = (lines: TotalsLine[], exempt: boolean) => {
  let subtotal = 0
  let taxable = 0
  for (const line of lines) {
    const total = divideHalfUp(cents(line.quantity) * cents(line.unit_price), 100)
    subtotal += total
    // "Labor" in any case is labor, as the server reads it.
    if (line.item_type.trim().toLowerCase() !== 'labor' && !line.no_tax) taxable += total
  }
  const tax = exempt ? 0 : divideHalfUp(taxable * 825, 10000)
  return { subtotal, tax, total: subtotal + tax }
}
