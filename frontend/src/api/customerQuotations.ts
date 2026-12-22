/** Service and inspection quotations made before any request, and their customer link. */
import apiClient from './client'
import type { ServiceInvoiceShareOptions, ServiceInvoiceShareResult } from './serviceRequests'

export type QuotationKind = 'service' | 'inspection'
/** 'part', 'labor', 'other', or a type staff name, such as "PM" or "Test" (taxed as 'other'). */
export type QuotationLineType = string

export interface QuotationLine {
  item_type: QuotationLineType
  description: string
  quantity: string | number
  unit_price: string | number
  total?: string
  /** Staff took the tax off this line (labor is never taxed). */
  no_tax?: boolean
}

/** What the customer's link shows: the quotation, nothing internal. */
export interface QuotationDocument {
  quotation_number: string
  kind: QuotationKind
  facility_name: string | null
  customer_name: string
  customer_email: string | null
  customer_phone: string | null
  customer_address: string | null
  notes: string | null
  valid_until: string | null
  issue_date: string
  line_items: QuotationLine[]
  subtotal: string
  tax_rate: string
  tax_exempt: boolean
  /** Staff took the tax off this quotation. */
  no_tax: boolean
  tax_amount: string
  total_amount: string
  /** Past its Valid until date: it can no longer be accepted, only changes asked for. */
  expired?: boolean
  /** The customer's answer through the link; null until they give one, and again once staff change the quotation. */
  response_status?: QuotationResponseStatus | null
  response_name?: string | null
  response_message?: string | null
  responded_at?: string | null
}

export type QuotationResponseStatus = 'accepted' | 'changes_requested'

export interface CustomerQuotation extends QuotationDocument {
  id: number
  facility_id: number | null
  created_by_name: string | null
  created_at: string
  updated_at: string
  link_sent_at: string | null
  link_email: string | null
  /** The email the customer gave with their answer. */
  response_email?: string | null
}

export interface CustomerQuotationIn {
  kind: QuotationKind
  facility_id: number | null
  customer_name: string
  customer_email: string | null
  customer_phone: string | null
  customer_address: string | null
  notes: string | null
  valid_until: string | null
  no_tax: boolean
  line_items: QuotationLine[]
}

const URL = '/customer-quotations/'

export const fetchCustomerQuotations = async (
  params: { kind: QuotationKind; search?: string; skip?: number; limit?: number },
): Promise<{ items: CustomerQuotation[]; total: number }> => {
  const res = await apiClient.get(URL, { params: { ...params, search: params.search || undefined } })
  return res.data
}

export const createCustomerQuotation = async (data: CustomerQuotationIn): Promise<CustomerQuotation> => {
  const res = await apiClient.post(URL, data)
  return res.data
}

export const updateCustomerQuotation = async (id: number, data: CustomerQuotationIn): Promise<CustomerQuotation> => {
  const res = await apiClient.put(`${URL}${id}`, data)
  return res.data
}

export const deleteCustomerQuotation = async (id: number): Promise<void> => {
  await apiClient.delete(`${URL}${id}`)
}

export const fetchCustomerQuotationShareOptions = async (id: number): Promise<ServiceInvoiceShareOptions> => {
  const res = await apiClient.get(`${URL}${id}/share-options`)
  return res.data
}

export const shareCustomerQuotation = async (
  id: number,
  data: { channel: 'email' | 'link'; recipient_user_id?: number; email?: string },
): Promise<ServiceInvoiceShareResult> => {
  const res = await apiClient.post(`${URL}${id}/share`, data)
  return res.data
}

export const fetchPublicCustomerQuotation = async (token: string): Promise<QuotationDocument> => {
  const res = await apiClient.get(`/public/customer-quotations/${token}`)
  return res.data
}

export interface QuotationResponseIn {
  name: string
  email: string
  /** Asked for with changes; not taken with an acceptance. */
  message?: string
}

export const acceptPublicCustomerQuotation = async (token: string, data: QuotationResponseIn): Promise<QuotationDocument> => {
  const res = await apiClient.post(`/public/customer-quotations/${token}/accept`, data)
  return res.data
}

export const requestPublicCustomerQuotationChanges = async (token: string, data: QuotationResponseIn): Promise<QuotationDocument> => {
  const res = await apiClient.post(`/public/customer-quotations/${token}/request-changes`, data)
  return res.data
}
