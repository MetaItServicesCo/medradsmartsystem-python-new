import type { OtherCharge, OtherChargeBillOn } from '@/utils/otherCharges'
import type { InvoiceRefunds } from '@/utils/invoiceRefunds'
import apiClient from './client'
import type { CardCharge } from './cardPayments'

export type RentalStatus = 'draft' | 'active' | 'completed' | 'cancelled'
export type BillingFrequency = 'daily' | 'weekly' | 'biweekly' | 'monthly' | 'quarterly' | 'custom'
export type RentalItemStatus = 'out' | 'returned'
export type RentalDiscountType = 'flat' | 'percent'
export type RentalDepositStatus = 'held' | 'refunded' | 'deducted' | 'waived'
export type RentalInvoiceStatus = 'pending' | 'partially_paid' | 'paid' | 'overdue' | 'cancelled'

export interface RentalProjectedPayment {
  period: number | null
  billing_date: string
  amount: number
  tax: number
  discount: number
  status: 'due' | 'scheduled'
  invoice_id: number | null
  invoice_number: string | null
  discount_conditional?: boolean
}

export interface RentalBillingPeriod {
  period: number
  billing_date: string
  period_end: string
  rental_amount: number
  /** Other charges billed in this period (on top of the rent). */
  other_charges?: number
  discount: number
  tax: number
  total: number
  balance_due: number
  status: RentalInvoiceStatus | 'upcoming'
  invoice_id: number | null
  invoice_number: string | null
  discount_conditional?: boolean
}

export interface RentalPart {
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
  unit_price: number
  facility_id: number | null
  facility_name: string | null
  status: string
}

export interface RentalHistoryItem {
  action: string
  by: string
  user_id: number
  at: string
  details: Record<string, any>
  rental_id: number
  rental_number: string
  facility_name: string | null
  customer_name: string
  part_number: string | null
  part_description: string | null
}

export interface RentalItem {
  id: number
  part_id: number | null
  equipment_id: number | null
  part_number: string | null
  part_description: string | null
  /** Live from the linked inventory part. */
  serial_number?: string | null
  default_picture_url: string | null
  part_stock?: number | null
  quantity: number
  rental_rate: number
  item_condition: string | null
  shipping_fee: number
  setup_fee: number
  labor_fee: number
  removal_fee: number
  other_charges?: OtherCharge[]
  security_deposit: number
  deposit_status: RentalDepositStatus | null
  deposit_settled_amount: number | null
  initial_condition: string | null
  return_condition: string | null
  initial_meter_reading: string | null
  final_meter_reading: number | null
  returned_at: string | null
  item_status: RentalItemStatus
}

export interface RentalSecondaryRecipient {
  user_id: number | null
  name: string
  email: string
}

export interface Rental {
  id: number
  rental_number: string
  facility_id: number | null
  facility_name: string | null
  customer_user_id: number | null
  customer_user_name: string | null
  is_overdue: boolean
  /** Create Final Invoice is offered: once, when overdue or returned with something left to bill (agreements list). */
  final_invoice_offered?: boolean
  items: RentalItem[]
  auto_charge: boolean
  auto_charge_authorized_at: string | null
  auto_charge_authorized_by: string | null
  saved_card: { brand: string | null; last4: string | null; exp_month: number | null; exp_year: number | null } | null
  revision: number
  acceptance: {
    accepted_by_name: string
    signature_name: string
    terms_accepted: boolean
    agreement_revision: number
    accepted_at: string
    ip_address: string | null
    user_agent: string | null
  } | null
  committed_periods: number | null
  /** Kept open until every item is returned: committed periods are the minimum term. */
  open_ended?: boolean
  periods_billed: number
  next_bill_date: string | null
  next_payment: RentalProjectedPayment | null
  billing_schedule?: RentalBillingPeriod[]
  discount_type: RentalDiscountType | null
  discount_value: number | null
  discount_apply_after_periods: number | null
  discount_application_mode: 'single_invoice' | 'commitment'
  discount_invoice_number: number | null
  discount_continue: boolean
  discount_requires_card: boolean
  deposit_status: RentalDepositStatus | null
  deposit_settled_amount: number | null
  equipment_id: number | null
  part_id: number | null
  part_number: string | null
  part_description: string | null
  customer_name: string
  customer_email: string
  customer_phone: string
  secondary_recipients: RentalSecondaryRecipient[]
  customer_address: string
  delivery_street: string | null
  delivery_city: string | null
  delivery_state: string | null
  delivery_zip: string | null
  billing_frequency: BillingFrequency
  rental_rate: number
  security_deposit: number
  quantity: number
  shipping_fee: number
  setup_fee: number
  item_condition: string | null
  /** Empty only on a draft saved before its term was entered. */
  start_date: string | null
  end_date: string | null
  actual_return_date: string | null
  status: RentalStatus
  initial_condition: string | null
  return_condition: string | null
  initial_meter_reading: string | null
  final_meter_reading: number | null
  terms_and_conditions: string | null
  converted_invoice_id: number | null
  converted_invoice_number: string | null
  converted_invoice_status: RentalInvoiceStatus | null
  converted_invoice_amount_paid: number | null
  converted_invoice_refund?: InvoiceRefunds
  converted_invoice_balance_due: number | null
  converted_invoice_payment_method: string | null
  created_by_id: number | null
  created_by_name: string | null
  created_at: string
  updated_at: string
  history: RentalHistoryItem[]
  /** The customer's open request for changes, in their words; null once the link is sent again or signed. */
  change_request?: RentalChangeRequest | null
  extension: RentalExtension | null
  extension_history: Array<RentalExtension | null>
}

export interface RentalChangeRequest {
  by: string
  at: string | null
  comments: string
}

export interface RentalInvoice extends InvoiceRefunds {
  id: number
  invoice_number: string
  invoice_type: string
  rental_id: number | null
  rental_number: string | null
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
  balance_due: number
  refunded_amount?: number
  refund_status?: 'none' | 'partially_refunded' | 'refunded'
  status: RentalInvoiceStatus
  issue_date: string
  due_date: string
  payment_method: string | null
  notes: string | null
  /** The Notes box: what staff wrote for the customer; none when empty. */
  document_notes?: string | null
  created_at: string
  updated_at: string
  transactions?: InvoiceTransaction[]
  line_items?: any[]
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

export interface RentalInvoiceCreatePayload {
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
  /** The overdue days to bill, as changed in the window. */
  overdue_items?: Array<{ item_id: number; days: number; day_rate: number }>
}

export interface RentalItemPayload {
  part_id?: number | null
  equipment_id?: number | null
  quantity?: number
  rental_rate?: number
  item_condition?: string | null
  shipping_fee?: number
  setup_fee?: number
  labor_fee?: number
  removal_fee?: number
  other_charges?: OtherCharge[]
  security_deposit?: number
  initial_condition?: string | null
  initial_meter_reading?: string | null
}

export interface RentalPayload {
  facility_id?: number | null
  customer_user_id?: number | null
  customer_name: string
  customer_email: string
  customer_phone: string
  secondary_recipients?: RentalSecondaryRecipient[]
  customer_address: string
  delivery_street: string | null
  delivery_city: string | null
  delivery_state: string | null
  delivery_zip: string | null
  billing_frequency: BillingFrequency
  security_deposit: number
  start_date: string
  end_date: string
  terms_and_conditions?: string | null
  items?: RentalItemPayload[]
  // Legacy single-item fallback (still accepted by the backend during transition).
  part_id?: number
  rental_rate?: number
  quantity?: number
  shipping_fee?: number
  setup_fee?: number
  item_condition?: string | null
  initial_condition?: string | null
  initial_meter_reading?: string | null
  // Recurring billing / commitment discount configuration.
  auto_charge?: boolean
  committed_periods?: number | null
  open_ended?: boolean
  discount_type?: RentalDiscountType | null
  discount_value?: number | null
  discount_apply_after_periods?: number | null
  discount_application_mode?: 'single_invoice' | 'commitment'
  discount_invoice_number?: number | null
  discount_continue?: boolean
  discount_requires_card?: boolean
}

export interface RentalFacilityCustomer {
  id: number
  full_name: string
  email: string
  phone: string | null
  role: 'facility_admin' | 'facility_manager' | 'client'
}

export interface RentalProductRate {
  part_id: number
  daily_rate: number | null
  weekly_rate: number | null
  biweekly_rate: number | null
  monthly_rate: number | null
  quarterly_rate: number | null
  default_deposit: number | null
}

export interface RentalDiscountPackage {
  id: number
  name: string
  discount_type: RentalDiscountType
  discount_value: number
  application_mode: 'single_invoice' | 'commitment'
  invoice_number: number
  continue_after: boolean
  requires_saved_card: boolean
  created_at: string
  updated_at: string
}

export type RentalDiscountPackagePayload = Omit<RentalDiscountPackage, 'id' | 'created_at' | 'updated_at'>

export interface RentalItemReturnPayload {
  item_id: number
  return_condition?: string | null
  final_meter_reading?: number | null
  deposit_action?: 'refund' | 'deduct' | 'waive' | null
  deposit_deduction?: number | null
}

export interface RentalReturnPayload {
  actual_return_date: string
  return_condition?: string | null
  final_meter_reading?: number | null
  // When provided, only these items are returned (partial return).
  items?: RentalItemReturnPayload[]
  // Security-deposit settlement, applied when the agreement is fully returned.
  deposit_action?: 'refund' | 'deduct' | 'waive' | null
  deposit_deduction?: number | null
}

export const fetchRentalParts = async (
  search?: string,
  limit?: number,
  skip?: number,
  searchField?: string,
  dateFrom?: string,
  dateTo?: string,
): Promise<{ items: RentalPart[]; total: number }> => {
  const res = await apiClient.get('/rentals/parts', { params: { search, search_field: searchField, date_from: dateFrom, date_to: dateTo, limit, skip } })
  return res.data
}

export const fetchRentalDiscountPackages = async (): Promise<RentalDiscountPackage[]> => {
  const res = await apiClient.get('/rentals/discount-packages')
  return res.data.items
}

export const createRentalDiscountPackage = async (
  data: RentalDiscountPackagePayload,
): Promise<RentalDiscountPackage> => {
  const res = await apiClient.post('/rentals/discount-packages', data)
  return res.data
}

export const updateRentalDiscountPackage = async (
  id: number,
  data: RentalDiscountPackagePayload,
): Promise<RentalDiscountPackage> => {
  const res = await apiClient.put(`/rentals/discount-packages/${id}`, data)
  return res.data
}

export const deleteRentalDiscountPackage = async (id: number): Promise<void> => {
  await apiClient.delete(`/rentals/discount-packages/${id}`)
}

export const fetchRentals = async (
  params: { status?: string; search?: string; search_field?: string; date_from?: string; date_to?: string; skip?: number; limit?: number } = {}
): Promise<{ items: Rental[]; total: number }> => {
  const res = await apiClient.get('/rentals', { params })
  return res.data
}

export const fetchRentalFacilityCustomers = async (
  facilityId: number,
  search?: string,
): Promise<{ items: RentalFacilityCustomer[]; total: number }> => {
  const res = await apiClient.get(`/rentals/facilities/${facilityId}/customers`, {
    params: { search, limit: 100 },
  })
  return res.data
}

export const fetchRentalDetail = async (id: number): Promise<Rental> => {
  const res = await apiClient.get(`/rentals/agreements/${id}/detail`)
  return res.data
}

// save_as_draft stores the agreement without reserving stock, raising an
// invoice or billing it; activateRental later makes it live.
export const createRental = async (data: RentalPayload & { save_as_draft?: boolean }): Promise<Rental> => {
  const res = await apiClient.post('/rentals', data)
  return res.data
}

export const activateRental = async (id: number): Promise<Rental> => {
  const res = await apiClient.post(`/rentals/${id}/activate`)
  return res.data
}

export const updateRental = async (
  id: number,
  /** save_as_draft: a draft saved as it is; activating it checks everything. */
  data: Partial<RentalPayload> & { status?: string; save_as_draft?: boolean }
): Promise<Rental> => {
  const res = await apiClient.put(`/rentals/${id}`, data)
  return res.data
}

export const deleteRental = async (id: number): Promise<void> => {
  await apiClient.delete(`/rentals/${id}`)
}

export const returnRental = async (
  id: number,
  data: RentalReturnPayload
): Promise<Rental> => {
  const res = await apiClient.post(`/rentals/${id}/return`, data)
  return res.data
}

/** What Convert to Invoice would bill now: only what no invoice has billed yet. */
export interface RentalFinalInvoicePreview {
  /** The customer's facility is tax exempt. */
  tax_exempt?: boolean
  scheduled: boolean
  last_day: string | null
  periods_billed: number
  periods_covered: number
  unbilled_periods: number
  rent_per_period: string
  rent: string
  fees: Array<{ kind: 'shipping' | 'setup' | 'removal' | 'labor'; code: string; description: string; amount: string; already_billed: boolean }>
  /** Each other charge: billed now unless already billed; "every invoice" ones once per period billed. */
  other_charges?: Array<{
    id: string; code: string; label: string; item: string; amount: string; taxable: boolean
    bill_on: OtherChargeBillOn; period: number | null; quantity: number; already_billed: boolean
  }>
  /** Each item kept past the end date: its days (to its return, or today) at the day rate. */
  overdue?: Array<{ item_id: number; item: string; code: string; description: string; quantity: number; days: number; day_rate: string }>
}

export const fetchRentalFinalInvoicePreview = async (id: number): Promise<RentalFinalInvoicePreview> => {
  const res = await apiClient.get(`/rentals/${id}/final-invoice-preview`)
  return res.data
}

export const convertRentalToInvoice = async (
  id: number,
  data: RentalInvoiceCreatePayload
): Promise<RentalInvoice> => {
  const res = await apiClient.post(`/rentals/${id}/convert-to-invoice`, data)
  return res.data
}

export const fetchRentalInvoices = async (
  params: { status?: RentalInvoiceStatus; search?: string; search_field?: string; date_from?: string; date_to?: string; skip?: number; limit?: number } = {}
): Promise<{ items: RentalInvoice[]; total: number }> => {
  const res = await apiClient.get('/rentals/invoices', { params })
  return res.data
}

export const fetchRentalSummary = async (): Promise<{ total_invoiced: number; total_collected: number; products: number }> => {
  const res = await apiClient.get('/rentals/summary')
  return res.data
}

export const updateRentalInvoice = async (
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
    status?: RentalInvoiceStatus | string
    payment_method?: string | null
    notes?: string | null
    line_items?: any[]
    labels?: Record<string, any>
    summary_rows?: Array<{ id?: string; label: string; value: number }>
  }
): Promise<RentalInvoice> => {
  const res = await apiClient.put(`/rentals/invoices/${id}`, data)
  return res.data
}

export const refundRentalInvoice = async (
  id: number,
  data: { amount: number; payment_method?: string; notes?: string }
): Promise<RentalInvoice> => {
  const { completePaymentRequest, paymentRequestKey } = await import('@/utils/paymentIdempotency')
  const fingerprint = `rental-refund:${id}:${Number(data.amount).toFixed(2)}:${data.payment_method || ''}`
  const res = await apiClient.post(`/rentals/invoices/${id}/refunds`, { ...data, idempotency_key: paymentRequestKey(fingerprint) })
  completePaymentRequest(fingerprint)
  return res.data
}

export const fetchRentalHistory = async (
  params: { search?: string; search_field?: string; date_from?: string; date_to?: string; skip?: number; limit?: number } = {}
): Promise<{ items: RentalHistoryItem[]; total: number }> => {
  const res = await apiClient.get('/rentals/history', { params })
  return res.data
}

export interface RentalSchedulePreviewPayload {
  billing_frequency: BillingFrequency
  start_date: string
  end_date: string
  committed_periods: number
  discount_type?: RentalDiscountType | null
  discount_value?: number | null
  discount_application_mode?: 'single_invoice' | 'commitment'
  discount_invoice_number?: number | null
  discount_continue?: boolean
  discount_requires_card?: boolean
  card_authorized_scenario?: boolean
  facility_id?: number | null
  items: RentalItemPayload[]
}

export const previewRentalSchedule = async (
  data: RentalSchedulePreviewPayload,
): Promise<{ billing_schedule: RentalBillingPeriod[] }> => {
  const res = await apiClient.post('/rentals/preview-schedule', data)
  return res.data
}

export const fetchRentalProductRate = async (partId: number): Promise<RentalProductRate> => {
  const res = await apiClient.get(`/rentals/product-rates/${partId}`)
  return res.data
}

export const upsertRentalProductRate = async (
  partId: number,
  data: Partial<Omit<RentalProductRate, 'part_id'>>,
): Promise<RentalProductRate> => {
  const res = await apiClient.put(`/rentals/product-rates/${partId}`, data)
  return res.data
}

export interface RentalPortalItem {
  id: number
  part_number: string | null
  part_description: string | null
  serial_number?: string | null
  quantity: number
  rental_rate: number
  shipping_fee: number
  setup_fee: number
  labor_fee: number
  removal_fee: number
  other_charges?: OtherCharge[]
  security_deposit: number
  deposit_status: RentalDepositStatus | null
  deposit_settled_amount: number | null
  item_condition: string | null
  item_status: RentalItemStatus
}

export interface RentalPortalInvoice {
  id: number
  invoice_number: string
  rental_period_number: number | null
  rental_period_start: string | null
  rental_period_end: string | null
  payment_attempt_count: number
  next_payment_retry_at: string | null
  subtotal: number
  tax_amount: number
  discount_amount: number
  total_amount: number
  amount_paid: number
  balance_due: number
  card_fee_amount?: number | string
  /** What a card payment charges now: the balance, the card processing fee, and both. */
  card_charge?: CardCharge
  status: RentalInvoiceStatus
  issue_date: string
  due_date: string
  notes: string | null
  /** The Notes box: what staff wrote for the customer; none when empty. */
  document_notes?: string | null
  line_items: Array<{ item_number?: string; serial_number?: string | null; description?: string; quantity?: number; unit_price?: number; total_amount?: number }>
}

export interface RentalExtension {
  id: number
  sequence: number
  status: 'requested' | 'offered' | 'accepted' | 'rejected' | 'cancelled'
  requested_end_date: string | null
  requested_additional_periods: number | null
  request_reason: string | null
  requested_by_name: string
  requested_at: string
  original_end_date: string
  original_committed_periods: number | null
  offered_end_date: string | null
  offered_total_periods: number | null
  offered_terms: string | null
  offered_at: string | null
  decision_notes: string | null
  accepted_by_name: string | null
  signature_name: string | null
  terms_accepted: boolean
  continue_auto_charge: boolean
  accepted_at: string | null
  activated_at: string | null
  rejected_at: string | null
}

export interface RentalPortal {
  company_name: string
  agreement: {
    rental_number: string
    revision: number
    customer_name: string
    customer_email: string
    customer_address: string
    billing_frequency: BillingFrequency
    start_date: string
    end_date: string
    next_bill_date: string | null
    committed_periods: number | null
    periods_billed: number
    discount_type: RentalDiscountType | null
    discount_value: number | null
    discount_application_mode: 'single_invoice' | 'commitment'
    discount_invoice_number: number | null
    discount_continue: boolean
    discount_requires_card: boolean
    effective_periods: number
    /** Billed a period at a time past its committed periods, until everything is returned. */
    open_ended?: boolean
    security_deposit: number
    status: RentalStatus
    auto_charge: boolean
    auto_charge_authorized: boolean
    auto_charge_authorized_at: string | null
    auto_charge_authorized_by: string | null
    terms_and_conditions: string | null
    items: RentalPortalItem[]
    has_card_on_file: boolean
    saved_card: { brand: string | null; last4: string | null; exp_month: number | null; exp_year: number | null } | null
    auto_charge_consent_text: string
    card_removal_pending: boolean
  }
  acceptance: {
    accepted_by_name: string
    signature_name: string
    terms_accepted: boolean
    agreement_revision: number
    accepted_at: string
  } | null
  can_transact: boolean
  can_sign: boolean
  /** The customer's open request for changes; the agreement can be signed once it is answered. */
  change_request?: RentalChangeRequest | null
  can_request_changes?: boolean
  invoices: RentalPortalInvoice[]
  billing_schedule: RentalBillingPeriod[]
  next_payment: RentalProjectedPayment | null
  extension: RentalExtension | null
  can_request_extension: boolean
  square: {
    enabled: boolean
    environment: string
    application_id: string | null
    location_id: string | null
    currency: string
    sdk_url: string
  }
}

// emailCustomer=false issues the same secure link but emails nobody (Share Link Only).
export const sendRentalPortalLink = async (
  id: number,
  emailCustomer = true,
): Promise<{ detail: string; link: string; emailed?: boolean }> => {
  const res = await apiClient.post(`/rentals/${id}/send`, undefined, { params: { email_customer: emailCustomer } })
  return res.data
}

export const fetchRentalPortal = async (token: string): Promise<RentalPortal> => {
  const res = await apiClient.get(`/rentals/public/${token}`)
  return res.data
}

export const fetchRentalExtensionPortal = async (token: string): Promise<RentalPortal> => {
  const res = await apiClient.get(`/rentals/extensions/public/${token}`)
  return res.data
}

export interface RentalExtensionRequestInput {
  requested_end_date?: string | null
  additional_periods?: number | null
  reason?: string | null
}

export const requestPublicRentalExtension = async (token: string, data: RentalExtensionRequestInput): Promise<RentalPortal> => {
  const res = await apiClient.post(`/rentals/public/${token}/extensions`, data)
  return res.data
}

export const requestAccountRentalExtension = async (rentalId: number, data: RentalExtensionRequestInput): Promise<RentalPortal> => {
  const res = await apiClient.post(`/rentals/account/${rentalId}/extensions`, data)
  return res.data
}

export const acceptPublicRentalExtension = async (
  token: string,
  signatureName: string,
  continueAutoCharge: boolean,
): Promise<RentalPortal> => {
  const res = await apiClient.post(`/rentals/extensions/public/${token}/accept`, {
    signature_name: signatureName,
    terms_accepted: true,
    continue_auto_charge: continueAutoCharge,
  })
  return res.data
}

export const acceptRentalLinkExtension = async (
  token: string,
  extensionId: number,
  signatureName: string,
  continueAutoCharge: boolean,
): Promise<RentalPortal> => {
  const res = await apiClient.post(`/rentals/public/${token}/extensions/${extensionId}/accept`, {
    signature_name: signatureName,
    terms_accepted: true,
    continue_auto_charge: continueAutoCharge,
  })
  return res.data
}

export const acceptAccountRentalExtension = async (
  rentalId: number,
  extensionId: number,
  signatureName: string,
  continueAutoCharge: boolean,
): Promise<RentalPortal> => {
  const res = await apiClient.post(`/rentals/account/${rentalId}/extensions/${extensionId}/accept`, {
    signature_name: signatureName,
    terms_accepted: true,
    continue_auto_charge: continueAutoCharge,
  })
  return res.data
}

export interface RentalExtensionOfferInput {
  end_date: string
  total_periods?: number | null
  terms?: string | null
  decision_notes?: string | null
}

export const createRentalExtension = async (
  rentalId: number,
  data: RentalExtensionOfferInput,
): Promise<{ detail: string; link: string; extension: RentalExtension }> => {
  const res = await apiClient.post(`/rentals/${rentalId}/extensions`, data)
  return res.data
}

export const offerRentalExtension = async (
  rentalId: number,
  extensionId: number,
  data: RentalExtensionOfferInput,
): Promise<{ detail: string; link: string; extension: RentalExtension }> => {
  const res = await apiClient.post(`/rentals/${rentalId}/extensions/${extensionId}/offer`, data)
  return res.data
}

export const rejectRentalExtension = async (
  rentalId: number,
  extensionId: number,
  decisionNotes?: string,
): Promise<{ detail: string; extension: RentalExtension }> => {
  const res = await apiClient.post(`/rentals/${rentalId}/extensions/${extensionId}/reject`, { decision_notes: decisionNotes || null })
  return res.data
}

export const cancelRentalExtension = async (
  rentalId: number,
  extensionId: number,
  decisionNotes?: string,
): Promise<{ detail: string; extension: RentalExtension }> => {
  const res = await apiClient.post(`/rentals/${rentalId}/extensions/${extensionId}/cancel`, { decision_notes: decisionNotes || null })
  return res.data
}

// Customer-side withdraw of a pending extension (their own request, or an offer they decline).
export const cancelExtensionByToken = async (token: string): Promise<RentalPortal> => {
  const res = await apiClient.post(`/rentals/extensions/public/${token}/cancel`)
  return res.data
}

export const cancelRentalLinkExtension = async (token: string, extensionId: number): Promise<RentalPortal> => {
  const res = await apiClient.post(`/rentals/public/${token}/extensions/${extensionId}/cancel`)
  return res.data
}

export const cancelAccountRentalExtension = async (rentalId: number, extensionId: number): Promise<RentalPortal> => {
  const res = await apiClient.post(`/rentals/account/${rentalId}/extensions/${extensionId}/cancel`)
  return res.data
}

export const requestPublicRentalChanges = async (token: string, comments: string): Promise<RentalPortal> => {
  const res = await apiClient.post(`/rentals/public/${token}/request-changes`, { comments })
  return res.data
}

export const requestAccountRentalChanges = async (rentalId: number, comments: string): Promise<RentalPortal> => {
  const res = await apiClient.post(`/rentals/account/${rentalId}/request-changes`, { comments })
  return res.data
}

export const acceptPublicRental = async (token: string, signatureName: string): Promise<RentalPortal> => {
  const res = await apiClient.post(`/rentals/public/${token}/accept`, {
    signature_name: signatureName,
    terms_accepted: true,
  })
  return res.data
}

export const savePublicRentalCard = async (token: string, sourceId: string, authorizeAutoCharge = false, idempotencyKey?: string): Promise<RentalPortal> => {
  const res = await apiClient.post(`/rentals/public/${token}/save-card`, {
    source_id: sourceId,
    authorize_auto_charge: authorizeAutoCharge,
    idempotency_key: idempotencyKey,
  })
  return res.data
}

export const saveAccountRentalCard = async (rentalId: number, sourceId: string, authorizeAutoCharge = false, idempotencyKey?: string): Promise<RentalPortal> => {
  const res = await apiClient.post(`/rentals/account/${rentalId}/save-card`, {
    source_id: sourceId,
    authorize_auto_charge: authorizeAutoCharge,
    idempotency_key: idempotencyKey,
  })
  return res.data
}

export const removePublicRentalCard = async (token: string): Promise<RentalPortal> => {
  const res = await apiClient.post(`/rentals/public/${token}/remove-card`, { confirm: true })
  return res.data
}

export const removeAccountRentalCard = async (rentalId: number): Promise<RentalPortal> => {
  const res = await apiClient.post(`/rentals/account/${rentalId}/remove-card`, { confirm: true })
  return res.data
}

export const payPublicRentalInvoice = async (
  token: string,
  invoiceId: number,
  sourceId: string,
  idempotencyKey: string,
  saveCard = false,
  authorizeAutoCharge = false,
  chargeAmount?: string,
): Promise<RentalPortal> => {
  const res = await apiClient.post(`/rentals/public/${token}/pay-invoice`, {
    invoice_id: invoiceId,
    source_id: sourceId,
    idempotency_key: idempotencyKey,
    save_card: saveCard,
    authorize_auto_charge: authorizeAutoCharge,
    ...(chargeAmount ? { charge_amount: chargeAmount } : {}),
  })
  return res.data
}

export const fetchAccountRental = async (rentalId: number): Promise<RentalPortal> => {
  const res = await apiClient.get(`/rentals/account/${rentalId}`)
  return res.data
}

export const acceptAccountRental = async (rentalId: number, signatureName: string): Promise<RentalPortal> => {
  const res = await apiClient.post(`/rentals/account/${rentalId}/accept`, {
    signature_name: signatureName,
    terms_accepted: true,
  })
  return res.data
}

export const payAccountRentalInvoice = async (
  rentalId: number,
  invoiceId: number,
  sourceId: string,
  idempotencyKey: string,
  saveCard = false,
  authorizeAutoCharge = false,
  chargeAmount?: string,
): Promise<RentalPortal> => {
  const res = await apiClient.post(`/rentals/account/${rentalId}/pay-invoice`, {
    invoice_id: invoiceId,
    source_id: sourceId,
    idempotency_key: idempotencyKey,
    save_card: saveCard,
    authorize_auto_charge: authorizeAutoCharge,
    ...(chargeAmount ? { charge_amount: chargeAmount } : {}),
  })
  return res.data
}

export const runRecurringBilling = async (): Promise<Record<string, number>> => {
  const res = await apiClient.post('/rentals/run-recurring-billing')
  return res.data
}

export const saveRentalCard = async (id: number, sourceId: string): Promise<Rental> => {
  const res = await apiClient.post(`/rentals/${id}/save-card`, { source_id: sourceId })
  return res.data
}
