import apiClient from './client'
import type { InvoiceRefunds } from '@/utils/invoiceRefunds'

export type InspectionStatus = 'upcoming' | 'in_progress' | 'completed' | 'overdue' | 'closed'
export type InspectionResult = 'pass' | 'fail' | 'pending'
export type InvoiceStatus = 'pending' | 'partially_paid' | 'paid' | 'overdue' | 'cancelled'
export type InspectionFrequency = 'instant' | 'quarterly' | 'semi_annual' | 'annual'

export interface InspectionFacility {
  id: number
  name: string
  city: string | null
  state: string | null
  tier_name: string | null
  inventory_count: number
}

export interface InspectionInventoryItem {
  id: number
  facility_id: number
  facility_name: string | null
  tier_id: number | null
  tier_name: string | null
  part_number: string
  part_type: string
  description: string
  make: string | null
  model: string | null
  serial_number: string | null
  location: string | null
  condition: string
  unit_price: number
  is_critical: boolean
  status: string
}

export interface InspectionEquipmentItem {
  id: number
  facility_id: number
  facility_name: string | null
  tier_name: string | null
  asset_tag: string
  make: string
  model: string
  serial_number: string
  modality_name: string | null
  status: string
  criticality: string
}

export interface InspectionInvoice extends InvoiceRefunds {
  id: number
  invoice_number: string
  invoice_type: string
  customer_name: string
  customer_email: string
  customer_phone: string | null
  customer_address: string | null
  facility_id: number | null
  inspection_id: number | null
  inspection_batch_id: number | null
  subtotal: number
  tax_amount: number
  discount_amount: number
  total_amount: number
  amount_paid: number
  balance_due: number
  status: InvoiceStatus
  issue_date: string
  due_date: string
  payment_terms: string | null
  payment_method?: string | null
  notes: string | null
  created_at: string
  updated_at: string
  facility_name: string | null
  inspection_number?: string | null
  inspection_batch_number?: string | null
  batch_asset_count?: number | null
  batch_items?: InspectionInvoiceBatchItem[]
  inventory_part_name?: string | null
  inspector_name?: string | null
  transactions?: InvoiceTransaction[]
  travel_charges?: number | null
  service_charges?: number | null
  /** A batch invoice: the batch's travel cost, billed once as its "Travel Cost" line. */
  travel_cost?: number | string | null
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

export interface InspectionInvoiceBatchItem {
  inspection_id: number
  inspection_number: string
  asset_name: string | null
  asset_tag: string | null
  serial_number: string | null
  subtotal: number
  tax_amount: number
  discount_amount: number
  total_amount: number
}

export interface InvoiceTransaction {
  id: number
  invoice_id: number
  facility_id: number | null
  transaction_type: string
  amount: number
  payment_method: string | null
  reference_number: string | null
  description: string | null
  created_by_id: number | null
  created_by_name: string | null
  created_at: string
}

export interface Inspection {
  /** The PM cost of the tier this asset is billed on; null when no tier applies. */
  tier_pm_fee?: number | null
  /** The asset's own description from its inventory record ("C ARM"). */
  equipment_description?: string | null
  id: number
  inspection_number: string
  batch_id: number | null
  batch_number: string | null
  equipment_id: number | null
  inventory_part_id: number | null
  facility_id: number
  inspector_id: number | null
  form_template_id: number
  form_template_name: string | null
  form_template_schema: Record<string, any> | null
  attached_form_id: number | null
  attached_form_name: string | null
  attached_form_schema: Record<string, any> | null
  status: InspectionStatus
  result: InspectionResult
  scheduled_date: string
  started_at: string | null
  completed_at: string | null
  form_data: Record<string, any> | null
  corrective_actions: string | null
  inspection_scope: string | null
  inspection_frequency: InspectionFrequency | string | null
  compliance_requirement: string | null
  criticality: string | null
  quotation_notes: string | null
  is_instant: boolean
  created_at: string
  updated_at: string
  facility_name: string | null
  inventory_part_name: string | null
  equipment_name: string | null
  asset_name: string | null
  part_number: string | null
  asset_tag: string | null
  serial_number: string | null
  make: string | null
  model: string | null
  tier_name: string | null
  inspector_name: string | null
  invoice: InspectionInvoice | null
}

export interface InspectionListResponse {
  items: Inspection[]
  total: number
  skip: number
  limit: number
}

export interface InspectionBatch {
  id: number
  batch_number: string
  facility_id: number
  inspector_id: number | null
  form_template_id: number
  status: InspectionStatus
  scheduled_date: string
  started_at: string | null
  completed_at: string | null
  inspection_frequency: InspectionFrequency | string | null
  inspection_scope: string | null
  notes: string | null
  is_instant: boolean
  /** The trip to the facility: billed once on the batch invoice. */
  travel_cost?: number | string | null
  created_at: string
  updated_at: string
  facility_name: string | null
  inspector_name: string | null
  asset_count: number
  completed_count: number
  in_progress_count: number
  closed_count?: number
  pending_count: number
  batch_invoice?: InspectionInvoice | null
  assets?: InspectionBatchAsset[]
  /** Upcoming list only: each asset's name, in the batch window's order. */
  asset_names?: string[]
}

/** A batch's asset, with what its inventory record says it is. */
export interface InspectionBatchAsset extends Inspection {
  modality_name?: string | null
  sub_modality_name?: string | null
  equipment_description?: string | null
}

export interface InspectionBatchListResponse {
  items: InspectionBatch[]
  total: number
  skip: number
  limit: number
}

export interface InspectionInvoiceListResponse {
  items: InspectionInvoice[]
  total: number
  skip: number
  limit: number
  summary?: {
    outstanding: number
    paid: number
    total: number
    count: number
  }
}

export interface InspectionSummary {
  upcoming: number
  assets: number
  in_progress: number
  completed: number
  quotations: number
}

export interface InspectionFormOption {
  id: number
  name: string
  description: string | null
  modality_id: number | null
  modality_name: string | null
  schema: Record<string, any>
  created_at: string
  updated_at: string
  /** When this form was taken out of circulation, or null. */
  archived_at?: string | null
  /** How many inspections and batches were run against it. */
  usage_count?: number
  /**
   * Whether it can be removed outright. False once anything has used it:
   * inspections hold the form with a NOT NULL column, so deleting one in
   * use would leave inspections that cannot be opened.
   */
  can_delete?: boolean
  /** The built-in report form, which is recreated on demand. */
  is_default?: boolean
}

export interface InspectionFormPayload {
  name: string
  description?: string | null
  modality_id?: number | null
  schema: Record<string, any>
}

export interface InstantInspectionPayload {
  facility_id: number
  equipment_ids?: number[]
  frequency?: InspectionFrequency
  scheduled_date?: string
  notes?: string
  /** The technician for the batch and every asset in it; the creator if not given. */
  inspector_id?: number
}

export interface InspectionSchedulePayload {
  facility_id: number
  equipment_ids?: number[]
  frequency: InspectionFrequency
  scheduled_date: string
  compliance_requirement?: string
  criticality?: string
  notes?: string
  /** The technician for the batch and every asset in it; the creator if not given. */
  inspector_id?: number
}

export interface InspectionDetailsUpdatePayload {
  scheduled_date?: string
  inspection_frequency?: string
  compliance_requirement?: string | null
  criticality?: string | null
  inspector_id?: number | null
  form_template_id?: number
}

export interface InspectionCompletePayload {
  result: InspectionResult
  form_data: Record<string, any>
  form_template_id?: number | null
  corrective_actions?: string
  labor_hours?: number
  parts_amount?: number
  inspection_charge?: number
  other_charges?: number
  tax_amount?: number
  discount_amount?: number
  notes?: string
}

export interface InspectionReportPayload extends InspectionCompletePayload {
  status: InspectionStatus
}

export interface BatchAssetCreatePayload {
  asset_tag: string
  make: string
  model: string
  serial_number: string
  modality_id: number
  tier_id?: number | null
  inspection_form_id?: number | null
  description?: string
  risk_priority?: string
  risk_name?: string
  location?: string
  pm_scheduling?: string
  last_pm_date?: string | null
  installation_date?: string | null
  inventory_date?: string | null
}

export interface BatchExistingAssetsPayload {
  equipment_ids: number[]
}

export interface InspectionInvoiceUpdatePayload {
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
  payment_terms?: string
  payment_method?: string | null
  notes?: string
  status?: InvoiceStatus
  travel_charges?: number
  service_charges?: number
  line_items?: any[]
  labels?: Record<string, any>
  summary_rows?: Array<{ id?: string; label: string; value: number }>
}

export const fetchInspectionFacilities = async (): Promise<InspectionFacility[]> => {
  const res = await apiClient.get('/inspections/facilities')
  return res.data
}

export const fetchInspectionForms = async (
  modalityId?: number,
  search?: string,
  searchField?: string,
  includeHidden?: boolean,
): Promise<{ items: InspectionFormOption[]; total: number }> => {
  const res = await apiClient.get('/inspections/forms', {
    params: {
      modality_id: modalityId,
      search,
      search_field: searchField,
      // Hidden forms are the archived ones; only the forms screen asks for them.
      include_archived: includeHidden || undefined,
    },
  })
  return res.data
}

export const updateInspectionForm = async (
  id: number,
  data: { name?: string; description?: string | null; modality_id?: number | null; schema?: Record<string, any> }
): Promise<InspectionFormOption> => {
  const res = await apiClient.patch(`/inspections/forms/${id}`, data)
  return res.data
}

/**
 * Delete a form nothing has ever used.
 *
 * Rejected with 409 when an inspection or batch holds it -- the message
 * says how many. Archiving is the answer in that case.
 */
export const deleteInspectionForm = async (id: number): Promise<{
  deleted: boolean
  name: string
  detached_equipment: number
  detached_parts: number
}> => {
  const res = await apiClient.delete(`/inspections/forms/${id}`)
  return res.data
}

/** Take a form out of the picker without touching what was built on it. */
export const archiveInspectionForm = async (id: number): Promise<InspectionFormOption> => {
  const res = await apiClient.post(`/inspections/forms/${id}/archive`)
  return res.data as InspectionFormOption
}

/** Put an archived form back in the picker. */
export const unarchiveInspectionForm = async (id: number): Promise<InspectionFormOption> => {
  const res = await apiClient.post(`/inspections/forms/${id}/unarchive`)
  return res.data as InspectionFormOption
}

/** A new form exactly like this one, named "<name> (Copy)" (or the next free number). */
export const duplicateInspectionForm = async (id: number): Promise<InspectionFormOption> => {
  const res = await apiClient.post(`/inspections/forms/${id}/duplicate`)
  return res.data as InspectionFormOption
}

export const createInspectionForm = async (data: InspectionFormPayload): Promise<InspectionFormOption> => {
  const res = await apiClient.post('/inspections/forms', data)
  return res.data
}

export const fetchInspectionFacilityInventory = async (
  facilityId: number,
  search?: string,
  searchField?: string,
): Promise<InspectionInventoryItem[]> => {
  const res = await apiClient.get(`/inspections/facilities/${facilityId}/inventory`, { params: { search, search_field: searchField } })
  return res.data
}

export const fetchInspectionFacilityEquipment = async (
  facilityId: number,
  search?: string,
  searchField?: string,
): Promise<InspectionEquipmentItem[]> => {
  const res = await apiClient.get(`/inspections/facilities/${facilityId}/equipment`, {
    params: { search, search_field: searchField },
  })
  return res.data
}

export const fetchInspections = async (
  params: {
    status?: InspectionStatus
    facility_id?: number
    unbatched_only?: boolean
    search?: string
    search_field?: string
    /** Exact frequency (monthly, quarterly, semi_annual, annual, instant); blank reads as annual. */
    frequency?: string
    inspector_id?: number
    date_from?: string
    date_to?: string
    skip?: number
    limit?: number
  } = {}
): Promise<InspectionListResponse> => {
  const res = await apiClient.get('/inspections/', { params })
  return res.data
}

export const fetchInspectionBatches = async (
  params: { status?: InspectionStatus; facility_id?: number; search?: string; search_field?: string; frequency?: string; inspector_id?: number; date_from?: string; date_to?: string; skip?: number; limit?: number } = {}
): Promise<InspectionBatchListResponse> => {
  const res = await apiClient.get('/inspections/batches', { params })
  return res.data
}

export const fetchInspectionBatch = async (id: number): Promise<InspectionBatch> => {
  const res = await apiClient.get(`/inspections/batches/${id}`)
  return res.data
}

/** Give a whole batch to a technician: the batch and every asset not yet completed or closed. */
export const changeInspectionBatchTechnician = async (id: number, inspectorId: number | null): Promise<InspectionBatch> => {
  const res = await apiClient.patch(`/inspections/batches/${id}/technician`, { inspector_id: inspectorId })
  return res.data
}

/** Set the batch's travel cost (null or 0 clears it); a batch invoice not yet approved or paid is recalculated. */
export const setInspectionBatchTravelCost = async (id: number, travelCost: number | null): Promise<{ id: number; travel_cost: number | string | null; batch_invoice: InspectionInvoice | null }> => {
  const res = await apiClient.patch(`/inspections/batches/${id}/travel-cost`, { travel_cost: travelCost })
  return res.data
}

/** Delete an upcoming or in-progress batch and its asset inspections; the assets stay in inventory. */
export const deleteInspectionBatch = async (id: number): Promise<{ detail: string; id: number; batch_number: string; deleted_inspections: number }> => {
  const res = await apiClient.delete(`/inspections/batches/${id}`)
  return res.data
}

/** Start every upcoming asset in a batch together. */
export const startInspectionBatch = async (id: number): Promise<InspectionBatch> => {
  const res = await apiClient.put(`/inspections/batches/${id}/start`)
  return res.data
}

/** Move an upcoming batch, and its upcoming assets, to a new date. */
export const rescheduleInspectionBatch = async (id: number, scheduledDate: string): Promise<InspectionBatch> => {
  const res = await apiClient.patch(`/inspections/batches/${id}/schedule`, { scheduled_date: scheduledDate })
  return res.data
}

/** Close every upcoming asset in a batch, without completing or deleting them. */
export const closeInspectionBatch = async (id: number): Promise<InspectionBatch> => {
  const res = await apiClient.put(`/inspections/batches/${id}/close`)
  return res.data
}

export const createInstantInspection = async (
  data: InstantInspectionPayload
): Promise<InspectionBatchListResponse> => {
  const res = await apiClient.post('/inspections/instant', data)
  return res.data
}

export const scheduleInspections = async (
  data: InspectionSchedulePayload
): Promise<InspectionBatchListResponse> => {
  const res = await apiClient.post('/inspections/schedule', data)
  return res.data
}

export const generateUpcomingInspections = async (
  data: { facility_id?: number; days_ahead?: number } = {}
): Promise<InspectionListResponse> => {
  const res = await apiClient.post('/inspections/generate-upcoming', data)
  return res.data
}

export const startInspection = async (id: number): Promise<Inspection> => {
  const res = await apiClient.put(`/inspections/${id}/start`)
  return res.data
}

export const updateInspectionDetails = async (
  id: number,
  data: InspectionDetailsUpdatePayload,
): Promise<Inspection> => {
  const res = await apiClient.patch(`/inspections/${id}`, data)
  return res.data
}

export const closeInspection = async (id: number): Promise<Inspection> => {
  const res = await apiClient.put(`/inspections/${id}/close`)
  return res.data
}

export const reopenInspection = async (
  id: number,
  scheduledDate?: string,
): Promise<Inspection> => {
  const res = await apiClient.put(`/inspections/${id}/reopen`, {
    scheduled_date: scheduledDate || null,
  })
  return res.data
}

export const completeInspection = async (
  id: number,
  data: InspectionCompletePayload
): Promise<Inspection> => {
  const res = await apiClient.put(`/inspections/${id}/complete`, data)
  return res.data
}

export const saveInspectionReport = async (
  id: number,
  data: InspectionReportPayload
): Promise<Inspection> => {
  const res = await apiClient.put(`/inspections/${id}/report`, data)
  return res.data
}

export const generateInspectionInvoice = async (id: number): Promise<InspectionInvoice> => {
  const res = await apiClient.post(`/inspections/${id}/invoice`)
  return res.data
}

export const generateInspectionBatchInvoice = async (batchId: number): Promise<InspectionInvoice> => {
  const res = await apiClient.post(`/inspections/batches/${batchId}/invoice`)
  return res.data
}

export const addInspectionBatchAsset = async (
  batchId: number,
  data: BatchAssetCreatePayload
): Promise<InspectionBatch> => {
  const res = await apiClient.post(`/inspections/batches/${batchId}/assets`, data)
  return res.data
}

export const addInspectionBatchExistingAssets = async (
  batchId: number,
  data: BatchExistingAssetsPayload
): Promise<InspectionBatch> => {
  const res = await apiClient.post(`/inspections/batches/${batchId}/existing-assets`, data)
  return res.data
}

/** Removing a batch's last asset deletes the batch: then this is what comes back. */
export interface DeletedInspectionBatch {
  deleted: true
  id: number
  batch_number: string
  deleted_inspections: number
  detail: string
}

export const isDeletedBatch = (result: InspectionBatch | DeletedInspectionBatch): result is DeletedInspectionBatch =>
  (result as DeletedInspectionBatch).deleted === true

export const removeInspectionBatchAsset = async (
  batchId: number,
  inspectionId: number
): Promise<InspectionBatch | DeletedInspectionBatch> => {
  const res = await apiClient.delete(`/inspections/batches/${batchId}/assets/${inspectionId}`)
  return res.data
}

/** Take the chosen assets out of a batch, all or none. Removing every asset deletes the batch. */
export const removeInspectionBatchAssets = async (
  batchId: number,
  inspectionIds: number[],
): Promise<InspectionBatch | DeletedInspectionBatch> => {
  const res = await apiClient.post(`/inspections/batches/${batchId}/assets/remove`, { inspection_ids: inspectionIds })
  return res.data
}

/** Give the chosen assets to a technician; choosing every asset still to be done gives the whole batch. */
export const changeInspectionBatchAssetsTechnician = async (
  batchId: number,
  inspectionIds: number[],
  inspectorId: number | null,
): Promise<InspectionBatch> => {
  const res = await apiClient.patch(`/inspections/batches/${batchId}/assets/technician`, {
    inspection_ids: inspectionIds,
    inspector_id: inspectorId,
  })
  return res.data
}

export const updateInspectionTechnician = async (
  inspectionId: number,
  inspectorId: number | null
): Promise<Inspection> => {
  const res = await apiClient.patch(`/inspections/${inspectionId}/technician`, { inspector_id: inspectorId })
  return res.data
}

export const fetchInspectionSummary = async (
  params: { date_from?: string; date_to?: string } = {},
): Promise<InspectionSummary> => {
  const res = await apiClient.get('/inspections/summary', { params })
  return res.data
}

export const fetchInspectionQuotations = async (
  params: {
    invoice_id?: number
    search?: string
    search_field?: string
    status_filter?: string
    balance_filter?: 'outstanding' | 'paid'
    skip?: number
    limit?: number
  } = {}
): Promise<InspectionInvoiceListResponse> => {
  const res = await apiClient.get('/inspections/quotations', { params })
  return res.data
}

export const fetchAllInspectionQuotations = async (
  search?: string,
  searchField?: string,
): Promise<InspectionInvoiceListResponse> => {
  const limit = 100
  let skip = 0
  let total = 0
  const items: InspectionInvoice[] = []
  do {
    const page = await fetchInspectionQuotations({ search, search_field: searchField, skip, limit })
    if (page.items.length === 0) break
    items.push(...page.items)
    total = page.total
    skip += page.items.length
  } while (skip < total)
  return { items, total, skip: 0, limit: items.length }
}

export const updateInspectionInvoice = async (
  id: number,
  data: InspectionInvoiceUpdatePayload
): Promise<InspectionInvoice> => {
  const res = await apiClient.put(`/inspections/invoices/${id}`, data)
  return res.data
}
