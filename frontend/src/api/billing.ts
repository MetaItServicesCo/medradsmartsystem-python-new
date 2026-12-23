import apiClient from './client'
import { completePaymentRequest, paymentRequestKey } from '@/utils/paymentIdempotency'

export interface InvoiceBillingApproval {
  id: number
  invoice_number: string
  billing_approval_status: 'pending' | 'approved'
  approved_for_billing_by_id?: number | null
  approved_for_billing_by_name?: string | null
  approved_for_billing_at?: string | null
  approved_total_amount?: number | null
  approval_invalidated_at?: string | null
}

export interface PaymentProof {
  id: number
  invoice_id?: number | null
  service_quotation_id?: number | null
  target_type: 'invoice' | 'service_quotation' | 'bulk_invoice'
  bulk_invoice_id?: number | null
  target_number?: string | null
  customer_name?: string | null
  payment_method: string
  claimed_amount: number
  notes?: string | null
  original_filename: string | null
  mime_type: string | null
  file_size: number | null
  /** A card payment a customer reported: no document, only the card's brand and last four. */
  is_card_claim?: boolean
  card_brand?: string | null
  card_last4?: string | null
  status: 'pending_verification' | 'approved' | 'rejected' | string
  extraction_status: 'queued' | 'processing' | 'retry' | 'completed' | 'failed' | 'cancelled' | string
  extraction_attempt_count: number
  extraction_completed_at?: string | null
  extraction_last_error?: string | null
  ocr_provider?: string | null
  ocr_text?: string | null
  extracted_data: Record<string, any>
  extraction_confidence?: number | null
  mismatch_flags: string[]
  requires_manual_review: boolean
  /** Empty for a payment reported through an invoice link: the payer is not a user. */
  submitted_by_id: number | null
  submitted_by_name?: string | null
  /** "payment_link" when the customer reported it through the invoice's link. */
  submitted_via?: string | null
  payer_name?: string | null
  payer_email?: string | null
  /** The cheque or transaction number the payer gave. */
  payer_reference?: string | null
  reviewed_by_id?: number | null
  reviewed_by_name?: string | null
  reviewed_at?: string | null
  review_notes?: string | null
  file_url: string | null
  created_at: string
}

/** A customer's card payment is not recorded at once: the server answers with a claim awaiting verification. */
export const isPendingCardClaim = (result: unknown): boolean =>
  Boolean(result && typeof result === 'object' && (result as { is_card_claim?: boolean }).is_card_claim)

export interface InvoicePaymentEvidenceItem {
  id: string
  evidence_type: 'card_payment' | 'card_refund' | 'recorded_refund' | 'uploaded_proof' | 'recorded_payment' | string
  status: string
  amount: number
  currency: string
  payment_method?: string | null
  reference_number?: string | null
  card_brand?: string | null
  card_last4?: string | null
  occurred_at?: string | null
  submitted_at?: string | null
  submitted_by_name?: string | null
  reviewed_at?: string | null
  reviewed_by_name?: string | null
  proof_id?: number | null
  proof_filename?: string | null
  proof_file_url?: string | null
  receipt_delivery_status?: string | null
  review_notes?: string | null
  ocr_provider?: string | null
  extraction_confidence?: number | null
  mismatch_flags?: string[]
}

export interface InvoicePaymentEvidence {
  invoice_id: number
  invoice_number: string
  items: InvoicePaymentEvidenceItem[]
}

export const approveInvoiceForBilling = async (invoiceId: number): Promise<InvoiceBillingApproval> => {
  const response = await apiClient.put(`/billing/invoices/${invoiceId}/approve`)
  return response.data
}

/** A Super Admin marks an invoice paid: its remaining balance is recorded as one payment. */
export const markInvoicePaid = async (
  invoiceId: number,
  data: { payment_method: string; reference?: string; notes?: string },
) => {
  const response = await apiClient.post(`/billing/invoices/${invoiceId}/mark-paid`, data)
  return response.data
}

export const recordInvoicePayment = async (
  invoiceId: number,
  data: { amount: number; payment_method: string; notes?: string; card_brand?: string; card_last4?: string },
) => {
  const fingerprint = `invoice:${invoiceId}:${Number(data.amount).toFixed(2)}:${data.payment_method}`
  const response = await apiClient.post(`/billing/invoices/${invoiceId}/payments`, {
    ...data,
    idempotency_key: paymentRequestKey(fingerprint),
  })
  completePaymentRequest(fingerprint)
  return response.data
}

export const submitInvoicePaymentProof = async (
  invoiceId: number,
  data: { amount: number; payment_method: string; notes?: string; file: File },
): Promise<PaymentProof> => {
  const form = new FormData()
  form.append('amount', String(data.amount))
  form.append('payment_method', data.payment_method)
  if (data.notes) form.append('notes', data.notes)
  form.append('proof_file', data.file)
  const response = await apiClient.post(`/billing/invoices/${invoiceId}/payment-proofs`, form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
  return response.data
}

export const fetchPaymentProofQueue = async (status = 'pending_verification'): Promise<PaymentProof[]> => {
  const response = await apiClient.get('/billing/payment-proofs', { params: { status } })
  return response.data
}

export const approveInvoicePaymentProof = async (proofId: number, notes?: string): Promise<PaymentProof> => {
  const response = await apiClient.post(`/billing/payment-proofs/${proofId}/approve`, { notes })
  return response.data
}

export const rejectInvoicePaymentProof = async (proofId: number, notes: string): Promise<PaymentProof> => {
  const response = await apiClient.post(`/billing/payment-proofs/${proofId}/reject`, { notes })
  return response.data
}

export const retryPaymentProofOcr = async (proofId: number): Promise<PaymentProof> => {
  const response = await apiClient.post(`/billing/payment-proofs/${proofId}/retry-ocr`)
  return response.data
}

export const openPaymentProofFile = async (proofId: number, filename: string): Promise<void> => {
  const response = await apiClient.get(`/billing/payment-proofs/${proofId}/file`, { responseType: 'blob' })
  const url = URL.createObjectURL(response.data)
  const opened = window.open(url, '_blank', 'noopener,noreferrer')
  if (!opened) {
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    link.click()
  }
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000)
}

export const fetchInvoicePaymentEvidence = async (invoiceId: number): Promise<InvoicePaymentEvidence> => {
  const response = await apiClient.get(`/billing/invoices/${invoiceId}/payment-evidence`)
  return response.data
}

/** Refund a service or inspection invoice: to the card through Square when it was paid by card, otherwise recorded. */
export const refundBillingInvoice = async (
  invoiceId: number,
  data: { amount: number; payment_method?: string; notes?: string },
) => {
  const fingerprint = `invoice-refund:${invoiceId}:${Number(data.amount).toFixed(2)}:${data.payment_method || ''}`
  const response = await apiClient.post(`/billing/invoices/${invoiceId}/refund`, {
    ...data,
    idempotency_key: paymentRequestKey(fingerprint),
  })
  completePaymentRequest(fingerprint)
  return response.data
}

/** One paid version of an invoice, kept when it was changed after payment. */
export interface InvoiceRevision {
  id: number
  invoice_id: number
  revision_number: number
  reason: string
  status: string
  total_amount: string
  amount_paid: string
  refunded_amount: string
  card_fee_amount: string
  created_by_name?: string | null
  created_at: string
  /** The invoice as its screens showed it then. */
  snapshot: Record<string, any>
}

export const fetchInvoiceRevisions = async (invoiceId: number): Promise<{ items: InvoiceRevision[] }> => {
  const response = await apiClient.get(`/billing/invoices/${invoiceId}/revisions`)
  return response.data
}
