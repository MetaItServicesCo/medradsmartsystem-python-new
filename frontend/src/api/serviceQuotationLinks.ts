/** A service quotation sent to its facility once authorized, and paid through its own link. */
import apiClient from './client'
import { linkPaymentForm, type LinkPaymentReport, type PublicServiceInvoice, type ServiceInvoiceShareOptions, type ServiceInvoiceShareResult } from './serviceRequests'

/** As a service invoice's, plus why it cannot be sent yet (not authorized), when so. */
export type ServiceQuotationShareOptions = ServiceInvoiceShareOptions & { blocked: string | null }

/** The quotation with the fields Billing prints it from. */
export interface ServiceQuotationDocument {
  quotation_number: string
  request_number?: string | null
  facility_name?: string | null
  description?: string | null
  notes?: string | null
  subtotal: string
  tax_amount: string
  /** Card processing fees paid on top; already in total_amount and amount_paid. */
  card_fee_amount?: string
  total_amount: string
  amount_paid: string
  balance_due: string
  status: string
  created_at?: string | null
  line_items: { item_type?: string | null; description: string; quantity: string; unit_price: string; total: string; no_tax?: boolean }[]
}

/** The link page's response: as an invoice link's; `invoice_number` is the quotation number. */
export type PublicServiceQuotation = Omit<PublicServiceInvoice, 'document'> & { document: ServiceQuotationDocument | null }

export const fetchServiceQuotationShareOptions = async (quotationId: number): Promise<ServiceQuotationShareOptions> => {
  const res = await apiClient.get(`/service-quotations/${quotationId}/share-options`)
  return res.data
}

export const shareServiceQuotation = async (
  quotationId: number,
  data: { channel: 'email' | 'link'; recipient_user_id?: number; email?: string },
): Promise<ServiceInvoiceShareResult> => {
  const res = await apiClient.post(`/service-quotations/${quotationId}/share`, data)
  return res.data
}

export const fetchPublicServiceQuotation = async (token: string): Promise<PublicServiceQuotation> => {
  const res = await apiClient.get(`/public/service-quotations/${token}`)
  return res.data
}

export const payPublicServiceQuotation = async (
  token: string,
  data: { source_id: string; idempotency_key: string; payer_name: string; charge_amount?: string; amount?: string },
): Promise<PublicServiceQuotation> => {
  const res = await apiClient.post(`/public/service-quotations/${token}/square-payment`, data)
  return res.data
}

export const reportPublicServiceQuotationPayment = async (token: string, report: LinkPaymentReport): Promise<PublicServiceQuotation> => {
  const res = await apiClient.post(`/public/service-quotations/${token}/payment-proof`, linkPaymentForm(report), {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
  return res.data
}
