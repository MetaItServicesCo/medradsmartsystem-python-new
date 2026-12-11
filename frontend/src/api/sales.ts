import type { OtherCharge } from '@/utils/otherCharges'
import type { InvoiceRefunds } from '@/utils/invoiceRefunds'
import apiClient from './client'
import type { CardCharge } from './cardPayments'

export type SalesQuotationStatus = 'draft' | 'sent' | 'viewed' | 'changes_requested' | 'declined' | 'accepted' | 'pending' | 'in_progress' | 'completed' | 'cancelled'
export type SalesPaidStatus = 'unpaid' | 'paid'
export type SalesInvoiceStatus = 'pending' | 'partially_paid' | 'paid' | 'overdue' | 'cancelled'

export interface SalesStockCommitment {
  type: 'open_quotation' | 'reserved_unpaid_invoice'
  quantity: number
  quotation_id: number
  quotation_number: string
  quotation_status: string
  invoice_id: number | null
  invoice_number: string | null
  invoice_status: string | null
}

export interface SalesPart {
  id: number
  part_number: string
  part_type: string
  description: string
  make: string | null
  model: string | null
  default_picture_url: string | null
  serial_number: string | null
  condition: string
  quantity_on_hand: number
  quantity_reserved: number
  quantity_available: number
  quantity_in_open_quotations: number
  stock_commitments: SalesStockCommitment[]
  unit_price: number
  facility_id: number | null
  facility_name: string | null
  status: string
}

export interface SalesQuotationLineItem {
  id: number
  part_id: number | null
  item_kind: 'product' | 'trade_in' | 'refund'
  is_default: boolean
  is_selected: boolean
  item_metadata?: Record<string, any>
  trade_in_part?: SalesTradeInPart | null
  part_number: string | null
  /** Live from the linked inventory part. */
  serial_number?: string | null
  part_description: string | null
  description: string
  quantity: number
  unit_price: number
  shipping_fee: number
  setup_fee: number
  labor_fee: number
  /** Named extra charges on a product line (utils/otherCharges.ts). */
  other_charges?: OtherCharge[]
  condition: string | null
  total: number
}

export interface SalesTradeInPart {
  part_number: string
  description: string
  make?: string | null
  model?: string | null
  serial_number?: string | null
  batch_number?: string | null
  default_picture_url?: string | null
  condition: string
  reorder_level?: number
  location?: string | null
  supplier_name?: string | null
  supplier_contact?: string | null
  supplier_email?: string | null
  supplier_phone?: string | null
  supplier_address?: string | null
  vendor_name?: string | null
  purchase_location?: string | null
  shipping_method?: string | null
  acquisition_date?: string | null
  warehouse_arrival_date?: string | null
}

export interface SalesQuotationRecipient {
  id: number
  user_id: number | null
  recipient_type: 'primary' | 'additional'
  name: string
  email: string
  role: string | null
  status: string
  sent_at: string | null
  viewed_at: string | null
  accepted_at: string | null
}

export interface SalesQuotationRecipientCandidate {
  id: number
  full_name: string
  email: string
  phone: string | null
  role: 'facility_admin' | 'facility_manager' | 'client' | string
}

export interface SalesSecondaryRecipient {
  user_id: number | null
  name: string
  email: string
}

export interface SalesHistoryItem {
  action: string
  by: string
  user_id: number
  at: string
  details: Record<string, any>
  quotation_id: number
  quotation_number: string
  work_order: string
  facility_name: string | null
  customer_name: string
}

export interface SalesQuotationAcceptance {
  id: number
  accepted_by_name: string
  signature_name: string
  terms_accepted: boolean
  accepted_at: string
  quotation_revision: number
  selection_snapshot: Array<Record<string, any>>
  pricing_snapshot: Record<string, string | number>
  ip_address?: string | null
  user_agent?: string | null
}

export interface SalesPaymentAuthorization {
  id: number
  invoice_id: number
  quotation_id: number
  status: string
  amount: number
  currency: string
  payment_method: string
  channel: string
  submitted_by_name?: string | null
  submitted_by_email?: string | null
  cardholder_name?: string | null
  card_brand?: string | null
  card_last_four?: string | null
  card_expiration?: string | null
  authorization_reference?: string | null
  notes?: string | null
  requested_by_name?: string | null
  requested_at: string
  submitted_at?: string | null
  processed_at?: string | null
  token_expires_at: string
}

export interface SalesQuotation {
  id: number
  quotation_number: string
  work_order: string
  facility_id: number | null
  facility_name: string | null
  customer_name: string
  customer_email: string | null
  customer_phone: string | null
  customer_address: string | null
  document_kind: 'quotation' | 'direct_invoice'
  quotation_type: string
  selection_status: 'pending' | 'accepted'
  selection_channel: string | null
  selection_snapshot: Array<Record<string, any>>
  accepted_by_id: number | null
  accepted_by_name: string | null
  accepted_at: string | null
  sent_at: string | null
  expires_at: string | null
  revision: number
  status: SalesQuotationStatus | string
  paid_status: SalesPaidStatus | string
  requested_date: string | null
  notes: string | null
  worked_hours: number
  setup_fee: number
  service_fee: number
  shipping_fee: number
  application_fee: number
  tax_rate: number
  /** Its facility is tax exempt; once invoiced, whether the invoice was made without tax. */
  tax_exempt?: boolean
  payment_method: string | null
  subtotal: number
  tax_amount: number
  discount_amount: number
  total_amount: number
  created_by_id: number
  created_by_name: string | null
  converted_invoice_id: number | null
  converted_invoice_number: string | null
  converted_invoice_status: SalesInvoiceStatus | string | null
  converted_invoice_amount_paid: number | null
  converted_invoice_refund?: InvoiceRefunds
  converted_invoice_balance_due: number | null
  converted_invoice_due_date: string | null
  converted_invoice_payment_method: string | null
  created_at: string
  updated_at: string
  history: SalesHistoryItem[]
  line_items: SalesQuotationLineItem[]
  recipients: SalesQuotationRecipient[]
  primary_recipient: SalesQuotationRecipient | null
  additional_recipients: SalesQuotationRecipient[]
  acceptance?: SalesQuotationAcceptance | null
  payment_authorizations?: SalesPaymentAuthorization[]
}

export interface SalesInvoice extends InvoiceRefunds {
  id: number
  /** The quotation's notes, shown on the invoice's printed copy and link. */
  document_notes?: string | null
  invoice_number: string
  invoice_type: string
  sales_quotation_id: number | null
  sales_quotation_number: string | null
  source_document_kind: 'quotation' | 'direct_invoice' | null
  source_document_status: string | null
  work_order: string | null
  customer_name: string
  customer_email: string
  customer_phone?: string | null
  customer_address?: string | null
  facility_id: number | null
  facility_name: string | null
  subtotal: number
  tax_amount: number
  discount_amount: number
  total_amount: number
  amount_paid: number
  refunded_amount: number
  net_paid: number
  refund_status: 'none' | 'partially_refunded' | 'refunded'
  balance_due: number
  status: SalesInvoiceStatus
  issue_date: string
  due_date: string
  payment_method: string | null
  notes: string | null
  created_at: string
  updated_at: string
  transactions?: InvoiceTransaction[]
  line_items?: SalesQuotationLineItem[]
  labels?: Record<string, any> | null
  summary_rows?: Array<{ id?: string; label: string; value: number }>
  billing_approval_status: 'pending' | 'approved'
  approved_for_billing_by_id?: number | null
  approved_for_billing_by_name?: string | null
  approved_for_billing_at?: string | null
  approved_total_amount?: number | null
  approval_invalidated_at?: string | null
}

export interface InvoiceTransaction {
  id: number
  invoice_id: number
  facility_id: number | null
  transaction_type: string
  is_square?: boolean
  amount: number
  payment_method: string | null
  reference_number: string | null
  description: string | null
  created_by_id: number | null
  created_by_name: string | null
  created_at: string
}

export interface SalesInvoiceCreatePayload {
  labour_hours?: number
  worked_hours?: number
  setup_fee?: number
  service_fee?: number
  shipping_fee?: number
  application_fee?: number
  tax_rate?: number
  discount_type?: 'fixed' | 'percent'
  discount_amount?: number
  payment_method?: string | null
  action?: string | null
  due_date?: string | null
  notes?: string | null
  selected_line_item_ids?: number[]
  selection_channel?: string
}

export interface SalesQuotationPayload {
  facility_id?: number | null
  customer_name: string
  customer_email?: string | null
  customer_phone?: string | null
  customer_address?: string | null
  quotation_type?: string
  requested_date?: string | null
  notes?: string | null
  tax_amount?: number
  discount_amount?: number
  items: Array<{
    part_id?: number | null
    item_kind?: 'product' | 'trade_in' | 'refund'
    is_default?: boolean
    quantity: number
    unit_price?: number
    shipping_fee?: number
    setup_fee?: number
    labor_fee?: number
    other_charges?: OtherCharge[]
    condition?: string | null
    description?: string
    item_metadata?: Record<string, any>
    trade_in_part?: SalesTradeInPart | null
  }>
  primary_recipient_user_id?: number | null
  additional_recipient_user_ids?: number[]
  secondary_recipients?: SalesSecondaryRecipient[]
  due_date?: string | null
  /** "Save as Draft": saved as it is; everything is checked when it is sent or converted. */
  save_as_draft?: boolean
}

export interface SalesQuotationDelivery extends SalesQuotation {
  emailed?: boolean
  primary_share_url: string | null
  delivery_links: Array<{
    recipient_id: number
    recipient_type: 'primary' | 'additional'
    name: string
    email: string
    share_url: string
  }>
}

export interface SalesQuotationPortal {
  company_name: string
  quotation: {
    id: number
    quotation_number: string
    document_kind: 'quotation' | 'direct_invoice'
    work_order: string
    revision: number
    quotation_type: string
    status: string
    selection_status: string
    facility_name: string | null
    customer_name: string
    customer_address: string | null
    requested_date: string | null
    sent_at: string | null
    expires_at: string | null
    notes: string | null
    subtotal: number
    tax_amount: number
    tax_exempt?: boolean
    discount_amount: number
    total_amount: number
    line_items: SalesQuotationLineItem[]
  }
  recipient: SalesQuotationRecipient
  /** The customer's request for changes or decline, until a quotation is sent to them again (primary recipient only). */
  customer_response?: { action: 'changes_requested' | 'declined'; at: string | null; comments: string } | null
  can_accept: boolean
  test_payment_enabled: boolean
  can_test_pay: boolean
  test_payment_notice: string | null
  square_payment: {
    enabled: boolean
    environment: 'sandbox' | 'production'
    application_id: string | null
    location_id: string | null
    currency: string
    sdk_url: string
  }
  can_square_pay: boolean
  acceptance: {
    accepted_by_name: string
    signature_name: string
    accepted_at: string
    quotation_revision: number
    selection_snapshot: Array<Record<string, any>>
    pricing_snapshot: Record<string, any>
  } | null
  invoice: {
    id: number
    invoice_number: string
    status: string
    billing_approval_required: boolean
    billing_approval_status: 'pending' | 'approved'
    total_amount: number
    amount_paid: number
    balance_due: number
    payment_method: string | null
    card_fee_amount?: number | string
    /** What a card payment charges now: the balance, the card processing fee, and both. */
    card_charge?: CardCharge
  } & InvoiceRefunds | null
}

export interface SalesPublicPaymentAuthorization {
  company_name: string
  authorization: {
    id: number
    status: string
    amount: number
    currency: string
    payment_method: string
    channel: string
    cardholder_name?: string | null
    card_brand?: string | null
    card_last_four?: string | null
    card_expiration?: string | null
    authorization_reference?: string | null
    submitted_by_name?: string | null
    submitted_at?: string | null
    requested_at: string
    token_expires_at: string
  }
  invoice: {
    id: number
    invoice_number: string
    status: string
    billing_approval_required: boolean
    billing_approval_status: 'pending' | 'approved'
    customer_name: string
    customer_email?: string | null
    customer_phone?: string | null
    customer_address?: string | null
    facility_name?: string | null
    subtotal: number
    tax_amount: number
    discount_amount: number
    total_amount: number
    amount_paid: number
    balance_due: number
    issue_date: string
    due_date: string
    line_items: Array<Record<string, any>>
  }
  quotation: { id: number; quotation_number: string; revision: number }
  acceptance: {
    accepted_by_name: string
    signature_name: string
    accepted_at: string
    quotation_revision: number
  } | null
  can_submit: boolean
  payment_note: string
}

export const fetchSalesParts = async (
  search?: string,
  limit?: number,
  skip?: number,
  searchField?: string,
  dateFrom?: string,
  dateTo?: string,
  partIds?: string,
): Promise<{ items: SalesPart[]; total: number }> => {
  const res = await apiClient.get('/sales/parts', { params: { search, search_field: searchField, date_from: dateFrom, date_to: dateTo, part_ids: partIds, limit, skip } })
  return res.data
}

export const fetchSalesQuotations = async (
  params: { status?: string; view?: 'quotations' | 'in_progress' | 'completed'; search?: string; search_field?: string; date_from?: string; date_to?: string; skip?: number; limit?: number } = {}
): Promise<{ items: SalesQuotation[]; total: number }> => {
  const res = await apiClient.get('/sales/quotations', { params })
  return res.data
}

export const fetchSalesSummary = async (): Promise<{
  quotations: number
  invoices: number
  in_progress: number
  completed: number
  history: number
  parts: number
  in_progress_total: number
  in_progress_paid: number
  completed_total: number
  completed_payment_methods: {
    credit_card: number
    cheque: number
    bank_transfer: number
  }
}> => {
  const res = await apiClient.get('/sales/summary')
  return res.data
}

export const fetchSalesQuotation = async (id: number): Promise<SalesQuotation> => {
  const res = await apiClient.get(`/sales/quotations/${id}`)
  return res.data
}

export const createSalesQuotation = async (data: SalesQuotationPayload): Promise<SalesQuotation> => {
  const res = await apiClient.post('/sales/quotations', data)
  return res.data
}

export const createDirectSalesInvoice = async (data: SalesQuotationPayload): Promise<SalesQuotation> => {
  const res = await apiClient.post('/sales/direct-invoices', {
    ...data,
    quotation_type: 'standard',
  })
  return res.data
}

export const updateDirectSalesInvoice = async (
  invoiceId: number,
  data: SalesQuotationPayload,
): Promise<SalesQuotation> => {
  const res = await apiClient.put(`/sales/direct-invoices/${invoiceId}`, {
    ...data,
    quotation_type: 'standard',
  })
  return res.data
}

export const updateSalesQuotation = async (
  id: number,
  data: Partial<SalesQuotationPayload> & { status?: string; paid_status?: string }
): Promise<SalesQuotation> => {
  const res = await apiClient.put(`/sales/quotations/${id}`, data)
  return res.data
}

export const reviseSalesQuotation = async (id: number): Promise<SalesQuotation> => {
  const res = await apiClient.post(`/sales/quotations/${id}/revise`)
  return res.data
}

export const fetchSalesQuotationRecipientCandidates = async (
  facilityId: number,
  search?: string,
): Promise<{ items: SalesQuotationRecipientCandidate[]; total: number }> => {
  const res = await apiClient.get(`/sales/facilities/${facilityId}/quotation-recipients`, {
    params: { search, limit: 100 },
  })
  return res.data
}

// emailCustomer=false issues the same secure link but emails nobody (Share Link Only).
export const sendSalesQuotation = async (
  id: number,
  expiresInDays = 30,
  emailCustomer = true,
): Promise<SalesQuotationDelivery> => {
  const res = await apiClient.post(`/sales/quotations/${id}/send`, {
    expires_in_days: expiresInDays,
  }, { params: { email_customer: emailCustomer } })
  return res.data
}

export const deleteSalesQuotation = async (id: number): Promise<void> => {
  await apiClient.delete(`/sales/quotations/${id}`)
}

export const convertSalesQuotationToInvoice = async (
  id: number,
  data: SalesInvoiceCreatePayload
): Promise<SalesInvoice> => {
  const res = await apiClient.post(`/sales/quotations/${id}/convert-to-invoice`, data)
  return res.data
}

export const requestSalesCardAuthorization = async (
  id: number,
  data: {
    card_holder_name?: string
    card_type?: string
    name_on_card?: string
    phone?: string
    title?: string
    expiration?: string
    masked_card_number?: string
    notes?: string
  } = {},
): Promise<{ authorization: SalesPaymentAuthorization; payment_url: string; invoice_number: string; amount: number }> => {
  const res = await apiClient.post(`/sales/quotations/${id}/request-card-authorization`, data)
  return res.data
}

export const completeSalesQuotation = async (id: number): Promise<SalesQuotation> => {
  const res = await apiClient.post(`/sales/quotations/${id}/complete`)
  return res.data
}

export const fetchSalesInvoices = async (
  params: { status?: SalesInvoiceStatus; search?: string; search_field?: string; date_from?: string; date_to?: string; skip?: number; limit?: number } = {}
): Promise<{ items: SalesInvoice[]; total: number }> => {
  const res = await apiClient.get('/sales/invoices', { params })
  return res.data
}

export const updateSalesInvoice = async (
  id: number,
  data: {
    customer_name?: string
    customer_email?: string
    customer_phone?: string | null
    customer_address?: string | null
    subtotal?: number
    tax_amount?: number
    discount_amount?: number
    total_amount?: number
    amount_paid?: number
    issue_date?: string
    due_date?: string
    status?: SalesInvoiceStatus | string
    payment_method?: string | null
    notes?: string | null
    line_items?: any[]
    labels?: Record<string, any>
    summary_rows?: Array<{ id?: string; label: string; value: number }>
  }
): Promise<SalesInvoice> => {
  const res = await apiClient.put(`/sales/invoices/${id}`, data)
  return res.data
}

export const returnSalesInvoiceToQuotation = async (id: number): Promise<SalesQuotation> => {
  const res = await apiClient.post(`/sales/invoices/${id}/return-to-quotation`)
  return res.data
}

export const refundSalesInvoice = async (
  id: number,
  data: { amount: number; payment_method?: string | null; notes?: string | null },
): Promise<SalesInvoice> => {
  const { completePaymentRequest, paymentRequestKey } = await import('@/utils/paymentIdempotency')
  const fingerprint = `sales-refund:${id}:${Number(data.amount).toFixed(2)}:${data.payment_method || ''}`
  const res = await apiClient.post(`/sales/invoices/${id}/refunds`, { ...data, idempotency_key: paymentRequestKey(fingerprint) })
  completePaymentRequest(fingerprint)
  return res.data
}

export const fetchSalesHistory = async (
  params: { search?: string; search_field?: string; date_from?: string; date_to?: string; skip?: number; limit?: number } = {}
): Promise<{ items: SalesHistoryItem[]; total: number }> => {
  const res = await apiClient.get('/sales/history', { params })
  return res.data
}

export const fetchPublicSalesQuotation = async (token: string): Promise<SalesQuotationPortal> => {
  const res = await apiClient.get(`/public/quotations/${token}`)
  return res.data
}

export const acceptPublicSalesQuotation = async (
  token: string,
  data: { selected_line_item_ids: number[]; signature_name: string; terms_accepted: boolean },
): Promise<SalesQuotationPortal> => {
  const res = await apiClient.post(`/public/quotations/${token}/accept`, data)
  return res.data
}

export const decidePublicSalesQuotation = async (
  token: string,
  action: 'decline' | 'request_changes',
  comments?: string,
): Promise<SalesQuotationPortal> => {
  const res = await apiClient.post(`/public/quotations/${token}/decision`, { action, comments })
  return res.data
}

export const payPublicSalesQuotationInTestMode = async (
  token: string,
  data: { payer_name: string; confirmation: boolean; notes?: string },
): Promise<SalesQuotationPortal> => {
  const res = await apiClient.post(`/public/quotations/${token}/test-payment`, data)
  return res.data
}

export const payPublicSalesQuotationWithSquare = async (
  token: string,
  data: { source_id: string; idempotency_key: string; payer_name: string; charge_amount?: string },
): Promise<SalesQuotationPortal> => {
  const res = await apiClient.post(`/public/quotations/${token}/square-payment`, data)
  return res.data
}

export const fetchClientSalesQuotations = async (
  params: { search?: string; skip?: number; limit?: number } = {},
): Promise<{ items: SalesQuotationPortal[]; total: number }> => {
  const res = await apiClient.get('/client-sales/quotations', { params })
  return res.data
}

export const fetchClientSalesQuotation = async (id: number): Promise<SalesQuotationPortal> => {
  const res = await apiClient.get(`/client-sales/quotations/${id}`)
  return res.data
}

export const acceptClientSalesQuotation = async (
  id: number,
  data: { selected_line_item_ids: number[]; signature_name: string; terms_accepted: boolean },
): Promise<SalesQuotationPortal> => {
  const res = await apiClient.post(`/client-sales/quotations/${id}/accept`, data)
  return res.data
}

export const decideClientSalesQuotation = async (
  id: number,
  action: 'decline' | 'request_changes',
  comments?: string,
): Promise<SalesQuotationPortal> => {
  const res = await apiClient.post(`/client-sales/quotations/${id}/decision`, { action, comments })
  return res.data
}

export const payClientSalesQuotationInTestMode = async (
  id: number,
  data: { payer_name: string; confirmation: boolean; notes?: string },
): Promise<SalesQuotationPortal> => {
  const res = await apiClient.post(`/client-sales/quotations/${id}/test-payment`, data)
  return res.data
}

export const payClientSalesQuotationWithSquare = async (
  id: number,
  data: { source_id: string; idempotency_key: string; payer_name: string; charge_amount?: string },
): Promise<SalesQuotationPortal> => {
  const res = await apiClient.post(`/client-sales/quotations/${id}/square-payment`, data)
  return res.data
}

export const fetchPublicSalesPaymentAuthorization = async (
  token: string,
): Promise<SalesPublicPaymentAuthorization> => {
  const res = await apiClient.get(`/public/sales-payment/${token}`)
  return res.data
}

export const submitPublicSalesPaymentAuthorization = async (
  token: string,
  data: {
    cardholder_name: string
    card_brand: string
    card_last_four: string
    card_expiration: string
    submitted_by_name: string
    submitted_by_email?: string
    terms_accepted: boolean
    notes?: string
  },
): Promise<SalesPublicPaymentAuthorization> => {
  const res = await apiClient.post(`/public/sales-payment/${token}/authorize`, data)
  return res.data
}
