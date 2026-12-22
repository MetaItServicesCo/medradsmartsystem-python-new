/**
 * Sales tax on service work, worked out the way the server does
 * (backend/app/utils/service_tax.py), so a preview shows what is charged.
 *
 * A quotation paid on its own: tax on its part and other lines, not labor
 * nor a line staff marked no tax.
 *   Part $150 + Labor $100 = $250 + 8.25% of $150 ($12.38) = $262.38
 * A service invoice that includes a quotation: tax on the whole invoice but
 * travel. Without a quotation: no tax.
 *   Service Fee $150 + Labor $150 + quotation $150 = $450 + 8.25% ($37.13)
 */

export const DEFAULT_SERVICE_TAX_RATE = 8.25

const cents = (value: unknown) => Math.round((Number(value) || 0) * 100)

/** `rate` percent of `amount`, to the cent, half up: 8.25% of $450 is $37.13. */
export const serviceTaxOn = (amount: unknown, rate: unknown = DEFAULT_SERVICE_TAX_RATE): number => {
  const base = cents(amount)
  if (base <= 0) return 0
  // In whole cents and basis points, so $450 × 8.25% is exactly 3712.5 cents.
  const basisPoints = Math.round((Number(rate) || 0) * 100)
  return Math.round((base * basisPoints) / 10000) / 100
}

export const isTaxableQuotationLine = (itemType: unknown) =>
  String(itemType || '').trim().toLowerCase() !== 'labor'

export interface QuotationTaxLine {
  item_type?: string | null
  total?: number | string | null
  no_tax?: boolean | null
}

/** The subtotal, the taxable part and the tax of a quotation's lines. */
export const quotationTax = (lines: QuotationTaxLine[], rate: unknown = DEFAULT_SERVICE_TAX_RATE) => {
  let subtotal = 0
  let taxable = 0
  for (const line of lines) {
    const total = cents(line.total)
    subtotal += total
    if (isTaxableQuotationLine(line.item_type) && !line.no_tax) taxable += total
  }
  const tax = serviceTaxOn(taxable / 100, rate)
  return { subtotal: subtotal / 100, taxable: taxable / 100, tax, total: (subtotal + cents(tax)) / 100 }
}

/** A quotation's amount before its own tax (its lines' part of it). */
export const quotationBeforeTax = (quotation: { amount?: number | string | null; tax_amount?: number | string | null }) =>
  (cents(quotation.amount) - cents(quotation.tax_amount)) / 100

/** What a quotation adds to a service invoice: its full amount, its own tax included. */
export const quotationInvoiceAmount = (quotation: { amount?: number | string | null }) => cents(quotation.amount) / 100

/**
 * What a service invoice is taxed on by itself: nothing. The Service Fee and
 * labor are not taxed, and a quotation goes on at its amount without its tax.
 * A tax entered by hand is charged as entered. (The server applies the same rule.)
 */
export const serviceInvoiceTaxable = (
  _serviceFee: unknown, _labor: unknown, _quotationsBeforeTax: unknown, _includesQuotation: boolean,
) => 0
