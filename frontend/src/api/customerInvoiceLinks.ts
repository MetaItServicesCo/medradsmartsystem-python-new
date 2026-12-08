/** A sales or rental invoice sent to its customer, and paid through its own link. */
import apiClient from './client'
import { linkPaymentForm, type LinkPaymentReport, type PublicServiceInvoice, type ServiceInvoiceShareOptions, type ServiceInvoiceShareResult } from './serviceRequests'

export type CustomerInvoiceKind = 'sales' | 'rental'

/** As a service invoice's, plus why the invoice is paid another way, when it is. */
export type CustomerInvoiceShareOptions = ServiceInvoiceShareOptions & { blocked: string | null }

/** The link page's response: as a service invoice's, with the invoice as Billing prints it. */
export type PublicCustomerInvoice = Omit<PublicServiceInvoice, 'document'> & { document: Record<string, any> | null }

export const fetchCustomerInvoiceShareOptions = async (kind: CustomerInvoiceKind, invoiceId: number): Promise<CustomerInvoiceShareOptions> => {
  const res = await apiClient.get(`/${kind}-invoices/${invoiceId}/share-options`)
  return res.data
}

export const shareCustomerInvoice = async (
  kind: CustomerInvoiceKind,
  invoiceId: number,
  data: { channel: 'email' | 'link'; recipient_user_id?: number; email?: string },
): Promise<ServiceInvoiceShareResult> => {
  const res = await apiClient.post(`/${kind}-invoices/${invoiceId}/share`, data)
  return res.data
}

export const fetchPublicCustomerInvoice = async (kind: CustomerInvoiceKind, token: string): Promise<PublicCustomerInvoice> => {
  const res = await apiClient.get(`/public/${kind}-invoices/${token}`)
  return res.data
}

export const payPublicCustomerInvoice = async (
  kind: CustomerInvoiceKind,
  token: string,
  data: { source_id: string; idempotency_key: string; payer_name: string; charge_amount?: string; amount?: string },
): Promise<PublicCustomerInvoice> => {
  const res = await apiClient.post(`/public/${kind}-invoices/${token}/square-payment`, data)
  return res.data
}

export const reportPublicCustomerInvoicePayment = async (
  kind: CustomerInvoiceKind,
  token: string,
  report: LinkPaymentReport,
): Promise<PublicCustomerInvoice> => {
  const res = await apiClient.post(`/public/${kind}-invoices/${token}/payment-proof`, linkPaymentForm(report), {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
  return res.data
}
