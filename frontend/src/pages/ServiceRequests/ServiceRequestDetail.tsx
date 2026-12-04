import { useEffect, useMemo, useState } from 'react'
import { useParams, useNavigate } from 'react-router-dom'
import { serviceRequestListPath } from './listReturn'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import {
  Autocomplete,
  Box, Card, Typography, Button, Chip, Avatar, TextField,
  FormControl, InputLabel, Select, MenuItem, IconButton,
  Skeleton, Divider, CircularProgress, Dialog, DialogTitle,
  DialogContent, DialogActions, Checkbox, FormControlLabel, Alert,
} from '@mui/material'
import ArrowBackIcon from '@mui/icons-material/ArrowBack'
import BuildIcon from '@mui/icons-material/Build'
import BusinessIcon from '@mui/icons-material/Business'
import PrecisionManufacturingIcon from '@mui/icons-material/PrecisionManufacturing'
import LocalOfferIcon from '@mui/icons-material/LocalOffer'
import NumbersIcon from '@mui/icons-material/Numbers'
import NotesIcon from '@mui/icons-material/Notes'
import PersonIcon from '@mui/icons-material/Person'
import EngineeringIcon from '@mui/icons-material/Engineering'
import AccessTimeIcon from '@mui/icons-material/AccessTime'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import CheckRoundedIcon from '@mui/icons-material/CheckRounded'
import CancelIcon from '@mui/icons-material/Cancel'
import RequestQuoteIcon from '@mui/icons-material/RequestQuote'
import CreditCardIcon from '@mui/icons-material/CreditCard'
import ReceiptLongIcon from '@mui/icons-material/ReceiptLong'
import PictureAsPdfIcon from '@mui/icons-material/PictureAsPdf'
import DeleteOutlineIcon from '@mui/icons-material/DeleteOutline'
import ThumbUpIcon from '@mui/icons-material/ThumbUp'
import ThumbDownIcon from '@mui/icons-material/ThumbDown'
import AssignmentIndIcon from '@mui/icons-material/AssignmentInd'
import HistoryIcon from '@mui/icons-material/History'
import ImageIcon from '@mui/icons-material/Image'
import AssessmentIcon from '@mui/icons-material/Assessment'
import EditIcon from '@mui/icons-material/Edit'
import { toast } from 'react-toastify'

import {
  addToServiceWorkOrder,
  correctServiceHours,
  createServiceRequestWorkSession,
  fetchServiceRequestImage,
  fetchServiceRequestParts,
  fetchInvoiceWorkEntries,
  fetchServiceRequest,
  type ServiceInvoiceWorkEntry,
  type ServiceHoursCorrection,
  fetchServiceInvoices,
  generateServiceInvoice,
  updateServiceRequest,
  reopenServiceRequest,
  updateServiceInvoice,
  type ServiceRequest,
  type ServiceRequestUpdate,
  type ServiceRequestStatus as SRStatus,
  type ServiceRequestPartOption,
} from '@/api/serviceRequests'
import QuotationPanel from './QuotationPanel'
import { fetchUsers, type UserData } from '@/api/users'
import { resolveUploadUrl } from '@/api/users'
import { fetchActiveTestEquipment, type TestEquipment } from '@/api/testEquipment'
import { useAuthStore } from '@/stores/authStore'
import { actsAsTechnician, hasPermission } from '@/config/permissions'
import { isFacilityServiceUser, isInternalServiceAdmin } from '@/utils/serviceRolePolicy'
import { DEFAULT_SERVICE_TAX_RATE, quotationInvoiceAmount, serviceInvoiceTaxable, serviceTaxOn } from '@/utils/serviceTax'
import { fetchServiceProgressReport } from '@/api/reports'
import ReplayIcon from '@mui/icons-material/Replay'
import { downloadServiceProgressReport } from '@/utils/serviceReportPdf'
import { longestSearchWord, matchesEveryWord, quantityProblem, wholeQuantityInput } from '@/utils/pickerSearch'
import SearchableSelect from '@/components/SearchableSelect'
import { useListContext } from '@/contexts/ListContext'

const PRIORITY_COLORS: Record<string, { bg: string; color: string }> = {
  low:      { bg: '#E0F2FE', color: '#0369A1' },
  medium:   { bg: '#FEF3C7', color: '#B45309' },
  high:     { bg: '#FFE4E6', color: '#BE123C' },
  critical: { bg: '#FEE2E2', color: '#DC2626' },
}

const STATUS_COLORS: Record<string, { bg: string; color: string }> = {
  new:         { bg: '#E0E7FF', color: '#4338CA' },
  assigned:    { bg: '#DBEAFE', color: '#1D4ED8' },
  in_progress: { bg: '#FEF3C7', color: '#B45309' },
  waiting_on_parts: { bg: '#FFE4E6', color: '#BE123C' },
  waiting_for_approval: { bg: '#E0F2FE', color: '#0369A1' },
  waiting_for_depot_repair: { bg: '#F3E8FF', color: '#7E22CE' },
  waiting_for_vendor_repair: { bg: '#FFEDD5', color: '#C2410C' },
  completed:   { bg: '#D1FAE5', color: '#047857' },
  cancelled:   { bg: '#F3F4F6', color: '#6B7280' },
}

const STATUS_LABELS: Record<string, string> = {
  new: 'New',
  assigned: 'Assigned',
  in_progress: 'Service In Progress',
  waiting_on_parts: 'Waiting on Parts',
  waiting_for_approval: 'Waiting for Approval',
  waiting_for_depot_repair: 'Waiting for Depot Repair',
  waiting_for_vendor_repair: 'Waiting for Vendor Repair',
  completed: 'Completed',
  cancelled: 'Cancelled',
}

// Ordered transitions
const NEXT_STATUS: Record<string, string> = {
  new: 'assigned',
  assigned: 'in_progress',
}

const STATUS_STEPS = ['new', 'assigned', 'in_progress', 'completed']
const SERVICE_WORKFLOW_STATUS_OPTIONS: { value: SRStatus; label: string }[] = [
  { value: 'waiting_on_parts', label: 'Waiting on Parts' },
  { value: 'in_progress', label: 'Service In Progress' },
  { value: 'waiting_for_approval', label: 'Waiting for Approval' },
  { value: 'waiting_for_depot_repair', label: 'Waiting for Depot Repair' },
  { value: 'waiting_for_vendor_repair', label: 'Waiting for Vendor Repair' },
  { value: 'completed', label: 'Completed' },
]

const toDateTimeLocalValue = (date = new Date()) => {
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60000)
  return local.toISOString().slice(0, 16)
}

const createWorkSessionId = () => {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  return `session_${Date.now()}_${Math.random().toString(36).slice(2, 12)}`
}

const HISTORY_FIELD_LABELS: Record<string, string> = {
  work_date: 'Work Date',
  start_time: 'Start Time',
  end_time: 'End Time',
  break_minutes: 'Break Time',
  duration_hours: 'Session Duration',
  total_work_hours: 'Manual Total Work Hours',
  total_mileage: 'Total Mileage',
  total_hours: 'Total Saved Time',
  diagnosis: 'Diagnosis',
  work_done: 'Work Done',
  notes: 'Notes',
  status: 'Status',
  assigned_technician_id: 'Assigned Technician',
  cc_auth_requested: 'CC Authorization',
  quotation_number: 'Quotation',
  authorized_by_name: 'Authorized By',
  authorized_by_role: 'Authorizer Role',
  recorded_by_name: 'Recorded By',
  paid_by_name: 'Paid/Recorded By',
  paid_by_role: 'Payer Role',
  payment_channel: 'Payment Channel',
  payment_method: 'Payment Method',
  reference_number: 'Reference',
  remaining_balance: 'Remaining Balance',
  from_hours: 'Hours Before',
  to_hours: 'Hours After',
  reason: 'Reason',
}

const HISTORY_DATE_FIELDS = new Set(['start_time', 'end_time', 'clocked_in_at', 'clocked_out_at'])
const HISTORY_HIDDEN_FIELDS = new Set(['session_id', 'addition_id', 'test_equipment', 'parts', 'clocked_in_at', 'clocked_out_at', 'duration_source', 'raw_hours', 'total_work_hours', 'quotation_id', 'authorization_id', 'authorized_by_id', 'recorded_by_id', 'paid_by_id'])

const historyActionLabel = (action?: string) => {
  if (action === 'technician_work_session' || action === 'technician_clock_out') return 'Technician Work Session'
  if (action === 'technician_clock_in') return 'Work Session Started'
  if (action === 'work_order_addition') return 'Added to Work Order (no time)'
  if (action === 'hours_correction') return 'Hours Corrected'
  if (action === 'status_changed') return 'Status Changed'
  if (action === 'quotation_authorization_requested') return 'Quotation Authorization Requested'
  if (action === 'quotation_authorization_authorized') return 'Quotation Authorized'
  if (action === 'quotation_authorization_declined') return 'Quotation Authorization Declined'
  if (action === 'quotation_authorization_invalidated') return 'Quotation Authorization Invalidated'
  if (action === 'quotation_payment_recorded') return 'Quotation Payment Recorded'
  if (action === 'quotation_included_in_service_invoice') return 'Quotation Included in Service Invoice'
  return String(action || 'updated').replace(/_/g, ' ')
}

const ServiceRequestDetail = () => {
  const { id } = useParams()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { focusRecord } = useListContext()

  const [technicianId, setTechnicianId] = useState<number | ''>('')
  const [sessionDiagnosis, setSessionDiagnosis] = useState('')
  const [sessionWorkDone, setSessionWorkDone] = useState('')
  const [sessionNotes, setSessionNotes] = useState('')
  const [sessionStartTime, setSessionStartTime] = useState(toDateTimeLocalValue())
  const [sessionEndTime, setSessionEndTime] = useState(toDateTimeLocalValue())
  const [sessionBreakMinutes, setSessionBreakMinutes] = useState('0')
  const [sessionTotalWorkHours, setSessionTotalWorkHours] = useState('')
  const [sessionTotalMileage, setSessionTotalMileage] = useState('')
  // The test equipment picked, kept whole: a pick stays picked even when the
  // list it came from is searched or reloaded without it.
  const [selectedTestEquipment, setSelectedTestEquipment] = useState<TestEquipment[]>([])
  const selectedTestEquipmentIds = useMemo(() => selectedTestEquipment.map(item => item.id), [selectedTestEquipment])
  const [testEquipmentInput, setTestEquipmentInput] = useState('')
  const [testEquipmentSearch, setTestEquipmentSearch] = useState('')
  const [workSessionId, setWorkSessionId] = useState(createWorkSessionId)
  const [partSearchInput, setPartSearchInput] = useState('')
  const [partSearch, setPartSearch] = useState('')
  const [selectedServiceParts, setSelectedServiceParts] = useState<ServiceRequestPartOption[]>([])
  const [partQuantities, setPartQuantities] = useState<Record<number, string>>({})
  const [serviceWorkflowStatus, setServiceWorkflowStatus] = useState<SRStatus>('in_progress')
  const [cancelOpen, setCancelOpen] = useState(false)
  const [changeTechOpen, setChangeTechOpen] = useState(false)
  const [imageOpen, setImageOpen] = useState(false)
  const [requestImageUrl, setRequestImageUrl] = useState('')
  const [invoiceOpen, setInvoiceOpen] = useState(false)
  const [reopenOpen, setReopenOpen] = useState(false)
  const [reopenReason, setReopenReason] = useState('')
  const [downloadingProgressReport, setDownloadingProgressReport] = useState(false)
  const [includeQuotations, setIncludeQuotations] = useState(false)
  const [selectedQuotationIds, setSelectedQuotationIds] = useState<number[]>([])
  const [invoiceDueDate, setInvoiceDueDate] = useState('')
  // null: the sales tax worked out from the invoice; a string: the amount the administrator typed.
  const [invoiceTaxOverride, setInvoiceTaxOverride] = useState<string | null>(null)
  const [invoiceDiscountAmount, setInvoiceDiscountAmount] = useState('0')
  const [invoiceNotes, setInvoiceNotes] = useState('')
  const [invoiceTravelMode, setInvoiceTravelMode] = useState<'fixed' | 'mileage'>('fixed')
  const [invoiceTravelCharges, setInvoiceTravelCharges] = useState('0')
  const [invoiceLaborFees, setInvoiceLaborFees] = useState('0')
  const [invoiceServiceCallFee, setInvoiceServiceCallFee] = useState('0')
  // The diagnosis and work done as they will read on the invoice.
  const [invoiceWorkEntries, setInvoiceWorkEntries] = useState<ServiceInvoiceWorkEntry[]>([])
  // The administrator's hours correction, if any: why the visits show the billed hours.
  const [invoiceHoursCorrection, setInvoiceHoursCorrection] = useState<ServiceHoursCorrection | null>(null)
  const [editingTime, setEditingTime] = useState(false)
  const [editTimeValue, setEditTimeValue] = useState('')
  const [editTimeReason, setEditTimeReason] = useState('')
  // A work session logs time; an addition records what was left out of one
  // (a part, a note) without time, so labour billing is unchanged.
  const [workEntryMode, setWorkEntryMode] = useState<'session' | 'addition'>('session')
  const [editInvoiceOpen, setEditInvoiceOpen] = useState(false)
  const [editInvoiceAmountPaid, setEditInvoiceAmountPaid] = useState('0')
  const [editInvoiceStatus, setEditInvoiceStatus] = useState('')
  const [editInvoiceDueDate, setEditInvoiceDueDate] = useState('')
  const [editInvoiceNotes, setEditInvoiceNotes] = useState('')


  const user = useAuthStore(state => state.user)
  const isInternalServiceUser = isInternalServiceAdmin(user)
  const isFacilityCustomerView = isFacilityServiceUser(user)
  const canAddServiceRequests = hasPermission(user, 'service-requests', 'add')
  const canEditServiceRequests = hasPermission(user, 'service-requests', 'edit')
  const canAssignTechnician = isInternalServiceUser && canEditServiceRequests
  const canManageOperationalStatus = isInternalServiceUser && canEditServiceRequests
  const canCreateQuotation = (isInternalServiceUser || actsAsTechnician(user)) && canAddServiceRequests
  const canManageServiceBilling = isInternalServiceUser && hasPermission(user, 'billing', 'edit')
  const canViewServiceBilling = hasPermission(user, 'billing', 'view')
  const canViewServiceReports = hasPermission(user, 'reports', 'view')

  const { data: sr, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['service-request', id],
    queryFn: () => fetchServiceRequest(Number(id)),
    enabled: !!id,
  })

  useEffect(() => {
    let active = true
    let objectUrl = ''
    setRequestImageUrl('')
    if (!sr?.id || !sr.request_image_url) return undefined

    fetchServiceRequestImage(sr.id)
      .then((blob) => {
        if (!active) return
        objectUrl = URL.createObjectURL(blob)
        setRequestImageUrl(objectUrl)
      })
      .catch(() => {
        if (active) setRequestImageUrl('')
      })

    return () => {
      active = false
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [sr?.id, sr?.request_image_url])
  const canLogWorkForRequest = Boolean(
    sr
    && !['completed', 'cancelled'].includes(sr.status)
    && sr.assigned_technician_id
    && canAddServiceRequests
    && (isInternalServiceUser || user?.id === sr.assigned_technician_id),
  )
  // Adding to the work order without time is open while the work goes on and,
  // once completed, until the request is invoiced - never after.
  const canAddWithoutTime = Boolean(
    sr
    && !['new', 'cancelled'].includes(sr.status)
    && (sr.status !== 'completed' || sr.is_invoiced === false || Boolean(sr.invoice_needs_revision))
    && sr.assigned_technician_id
    && canAddServiceRequests
    && (isInternalServiceUser || user?.id === sr.assigned_technician_id),
  )

  useEffect(() => {
    if (sr?.status && SERVICE_WORKFLOW_STATUS_OPTIONS.some(option => option.value === sr.status)) {
      setServiceWorkflowStatus(sr.status)
    }
  }, [sr?.status])

  // Secondary invoice check — fallback for backends that don't yet embed service_invoice in the SR response
  const { data: srInvoicesData } = useQuery({
    queryKey: ['service-invoices-for-sr', id],
    queryFn: () => fetchServiceInvoices({ service_request_id: Number(id) }),
    enabled: !!id && !isError && canViewServiceBilling && !sr?.service_invoice,
    staleTime: 30_000,
  })
  const resolvedInvoice = sr?.service_invoice ?? (srInvoicesData?.items?.find(inv => inv.status !== 'cancelled') ?? null)

  // Fetch technicians for assignment
  const { data: usersData } = useQuery({
    queryKey: ['users-technicians'],
    queryFn: () => fetchUsers({ role: 'technician', limit: 200 }),
    enabled: canAssignTechnician,
  })
  const technicians: UserData[] = usersData?.items ?? []

  const { data: testEquipmentData } = useQuery({
    queryKey: ['test-equipment', 'active-options'],
    queryFn: () => fetchActiveTestEquipment({ limit: 500 }),
    enabled: canLogWorkForRequest || canAddWithoutTime,
  })
  useEffect(() => {
    const timer = window.setTimeout(() => setTestEquipmentSearch(testEquipmentInput.trim()), 300)
    return () => window.clearTimeout(timer)
  }, [testEquipmentInput])
  // All active test equipment is loaded and searched here, on every field. Only
  // when there is more than one load holds is the server asked as well, for
  // the longest word typed, so nothing beyond the first load is out of reach.
  const testEquipmentListIsPartial = Boolean(testEquipmentData && testEquipmentData.total > testEquipmentData.items.length)
  const testEquipmentServerWord = longestSearchWord(testEquipmentSearch)
  const testEquipmentSearchQ = useQuery({
    queryKey: ['test-equipment', 'active-options', testEquipmentServerWord],
    queryFn: () => fetchActiveTestEquipment({ search: testEquipmentServerWord, limit: 500 }),
    enabled: (canLogWorkForRequest || canAddWithoutTime) && testEquipmentListIsPartial && Boolean(testEquipmentServerWord),
    staleTime: 15_000,
  })
  const testEquipmentOptions = useMemo(() => {
    const byId = new Map<number, TestEquipment>()
    ;(testEquipmentData?.items || []).forEach(item => byId.set(item.id, item))
    ;(testEquipmentSearchQ.data?.items || []).forEach(item => { if (!byId.has(item.id)) byId.set(item.id, item) })
    selectedTestEquipment.forEach(item => { if (!byId.has(item.id)) byId.set(item.id, item) })
    return Array.from(byId.values())
  }, [selectedTestEquipment, testEquipmentData?.items, testEquipmentSearchQ.data?.items])

  useEffect(() => {
    const timer = window.setTimeout(() => setPartSearch(partSearchInput.trim()), 300)
    return () => window.clearTimeout(timer)
  }, [partSearchInput])

  const canFetchServiceParts = canAddWithoutTime || Boolean(
    sr
    && !['completed', 'cancelled'].includes(sr.status)
    && sr.assigned_technician_id
    && (isInternalServiceUser || user?.id === sr.assigned_technician_id),
  )
  const servicePartsQ = useQuery({
    queryKey: ['service-request-parts', id, partSearch],
    queryFn: () => fetchServiceRequestParts(Number(id), { search: partSearch || undefined, limit: 50 }),
    enabled: Boolean(id) && canFetchServiceParts,
    staleTime: 15_000,
  })
  // The search results in the server's order, then any picked part they do not
  // include: a part picked never jumps to the top of the list under the pointer.
  const servicePartOptions = useMemo(() => {
    const byId = new Map<number, ServiceRequestPartOption>()
    ;(servicePartsQ.data?.items || []).forEach((part) => byId.set(part.id, part))
    selectedServiceParts.forEach((part) => { if (!byId.has(part.id)) byId.set(part.id, part) })
    return Array.from(byId.values())
  }, [selectedServiceParts, servicePartsQ.data?.items])
  const selectedServicePartValues = useMemo(() => {
    const currentById = new Map(servicePartOptions.map((part) => [part.id, part]))
    return selectedServiceParts.map((part) => currentById.get(part.id) || part)
  }, [selectedServiceParts, servicePartOptions])
  // What is typed has not been searched yet (the search waits for a pause in typing).
  const partSearchPending = partSearchInput.trim() !== partSearch
  const partResultIds = useMemo(
    () => new Set((servicePartsQ.data?.items || []).map((part) => part.id)),
    [servicePartsQ.data?.items],
  )
  // The list shows the first matches only; say so, so a part not listed is searched for, not assumed missing.
  const partsShownOfTotal = !partSearchPending && servicePartsQ.data && servicePartsQ.data.total > servicePartsQ.data.items.length
    ? `Showing the first ${servicePartsQ.data.items.length} of ${servicePartsQ.data.total} parts; type more to narrow it down.`
    : ''

  const updateMutation = useMutation({
    mutationFn: (data: ServiceRequestUpdate) =>
      updateServiceRequest(Number(id), data),
    onSuccess: (updated) => {
      toast.success('Service request updated')
      focusRecord(`service-request-${updated.id}`, updated.request_number, {
        message: 'Service request updated',
        pathname: '/service-requests',
        query: { search: updated.request_number },
      })
      setChangeTechOpen(false)
      queryClient.invalidateQueries({ queryKey: ['service-request', id] })
      queryClient.invalidateQueries({ queryKey: ['service-requests'] })
    },
    onError: (err: any) => {
      toast.error(err.response?.data?.detail || 'Update failed')
    },
  })

  const resetWorkEntry = () => {
    const now = new Date()
    setSessionStartTime(toDateTimeLocalValue(now))
    setSessionEndTime(toDateTimeLocalValue(now))
    setSessionBreakMinutes('0')
    setSessionTotalWorkHours('')
    setSessionTotalMileage('')
    setSessionDiagnosis('')
    setSessionWorkDone('')
    setSessionNotes('')
    setSelectedTestEquipment([])
    setTestEquipmentInput('')
    setTestEquipmentSearch('')
    setWorkSessionId(createWorkSessionId())
    setPartSearchInput('')
    setPartSearch('')
    setSelectedServiceParts([])
    setPartQuantities({})
    queryClient.invalidateQueries({ queryKey: ['service-request', id] })
    queryClient.invalidateQueries({ queryKey: ['service-requests'] })
    queryClient.invalidateQueries({ queryKey: ['service-request-parts', id] })
    queryClient.invalidateQueries({ queryKey: ['inventory-parts'] })
    queryClient.invalidateQueries({ queryKey: ['inventory-summary'] })
  }

  const workSessionMutation = useMutation({
    mutationFn: () => {
      const totalWorkHours = sessionTotalWorkHours.trim() ? Number(sessionTotalWorkHours) : null
      return createServiceRequestWorkSession(Number(id), {
        session_id: workSessionId,
        start_time: totalWorkHours && totalWorkHours > 0 ? undefined : new Date(sessionStartTime).toISOString(),
        end_time: totalWorkHours && totalWorkHours > 0 ? undefined : new Date(sessionEndTime).toISOString(),
        break_minutes: Number(sessionBreakMinutes || 0),
        total_work_hours: totalWorkHours && totalWorkHours > 0 ? totalWorkHours : undefined,
        total_mileage: sessionTotalMileage.trim() === '' ? undefined : Number(sessionTotalMileage || 0),
        diagnosis: sessionDiagnosis.trim(),
        work_done: sessionWorkDone.trim(),
        notes: sessionNotes.trim(),
        test_equipment_ids: selectedTestEquipmentIds,
        part_usages: selectedServicePartValues.map((part) => ({
          part_id: part.id,
          quantity: Number(partQuantities[part.id] ?? '1'),
        })),
        status: serviceWorkflowStatus,
      })
    },
    onSuccess: (updated) => {
      toast.success('Work order updated')
      focusRecord(`service-request-${updated.id}`, updated.request_number, {
        message: 'Work order updated',
        pathname: '/service-requests',
        query: { search: updated.request_number },
      })
      resetWorkEntry()
    },
    onError: (err: any) => {
      toast.error(err.response?.data?.detail || 'Failed to update work order')
      if (err.response?.status === 409) {
        queryClient.invalidateQueries({ queryKey: ['service-request-parts', id] })
      }
    },
  })

  // What was left out of the work order, recorded without time. The entry id
  // makes a retried submission count once (and take its parts once).
  const additionMutation = useMutation({
    mutationFn: () => addToServiceWorkOrder(Number(id), {
      addition_id: workSessionId,
      diagnosis: sessionDiagnosis.trim(),
      work_done: sessionWorkDone.trim(),
      notes: sessionNotes.trim(),
      test_equipment_ids: selectedTestEquipmentIds,
      part_usages: selectedServicePartValues.map((part) => ({
        part_id: part.id,
        quantity: Number(partQuantities[part.id] ?? '1'),
      })),
      // Only a status actually changed is sent; a completed request offers none.
      status: canLogWorkForRequest && sr && serviceWorkflowStatus !== sr.status ? serviceWorkflowStatus : undefined,
    }),
    onSuccess: (updated) => {
      toast.success('Added to the work order')
      focusRecord(`service-request-${updated.id}`, updated.request_number, {
        message: 'Added to the work order (no time)',
        pathname: '/service-requests',
        query: { search: updated.request_number },
      })
      resetWorkEntry()
    },
    onError: (err: any) => {
      toast.error(err.response?.data?.detail || 'Failed to add to the work order')
      if (err.response?.status === 409) {
        queryClient.invalidateQueries({ queryKey: ['service-request-parts', id] })
        queryClient.invalidateQueries({ queryKey: ['service-request', id] })
      }
    },
  })

  const correctHoursMutation = useMutation({
    mutationFn: (data: { total_hours: number; reason: string }) => correctServiceHours(Number(id), data),
    onSuccess: (updated) => {
      toast.success('Hours corrected')
      focusRecord(`service-request-${updated.id}`, updated.request_number, {
        message: 'Hours corrected',
        pathname: '/service-requests',
        query: { search: updated.request_number },
      })
      setEditingTime(false)
      setEditTimeReason('')
      queryClient.invalidateQueries({ queryKey: ['service-request', id] })
      queryClient.invalidateQueries({ queryKey: ['service-requests'] })
    },
    onError: (err: any) => {
      toast.error(err.response?.data?.detail || 'Could not correct hours')
      if (err.response?.status === 409) queryClient.invalidateQueries({ queryKey: ['service-request', id] })
    },
  })

  const reopenMutation = useMutation({
    mutationFn: () => reopenServiceRequest(Number(id), reopenReason.trim()),
    onSuccess: (updated) => {
      toast.success(`${updated.request_number} was reopened`)
      setReopenOpen(false)
      setReopenReason('')
      queryClient.invalidateQueries({ queryKey: ['service-request', id] })
      queryClient.invalidateQueries({ queryKey: ['service-requests'] })
      queryClient.invalidateQueries({ queryKey: ['service-invoices-for-sr', id] })
      queryClient.invalidateQueries({ queryKey: ['billing-service-invoices'] })
    },
    onError: (err: any) => {
      toast.error(err.response?.data?.detail || 'The request could not be reopened')
    },
  })

  const invoiceMutation = useMutation({
    mutationFn: () => generateServiceInvoice(Number(id), {
      include_quotations: includeQuotations,
      quotation_ids: includeQuotations ? selectedQuotationIds : [],
      // Left to the server unless typed in, so it is charged as worked out here.
      tax_amount: invoiceTaxOverride === null ? null : Math.max(Number(invoiceTaxOverride || 0), 0),
      discount_amount: Number(invoiceDiscountAmount || 0),
      due_date: invoiceDueDate || null,
      notes: invoiceNotes || undefined,
      travel_charges: invoiceTravelAmount,
      labor_fee_override: invoiceLaborFees.trim() === '' ? undefined : Number(invoiceLaborFees || 0),
      service_call_fee: invoiceServiceCallAmount,
      work_entries: invoiceWorkEntries.map(({ key, diagnosis, work_done, hidden }) => ({ key, diagnosis, work_done, hidden: Boolean(hidden) })),
    }),
    onSuccess: (invoice) => {
      // Read from the request as it stood: reopened and closed again means the invoice was updated.
      const updated = Boolean(queryClient.getQueryData<ServiceRequest>(['service-request', id])?.invoice_needs_revision)
      toast.success(updated
        ? `Invoice ${invoice.invoice_number} was updated and is pending billing approval`
        : `Invoice ${invoice.invoice_number} was generated and is pending billing approval`)
      setInvoiceOpen(false)
      // Immediately stamp the invoice into cached SR so the button switches without a round-trip
      queryClient.setQueryData(['service-request', id], (old: any) =>
        old ? { ...old, service_invoice: invoice, is_invoiced: true } : old
      )
      // Also seed the secondary invoice cache so resolvedInvoice picks it up instantly
      queryClient.setQueryData(['service-invoices-for-sr', id], { items: [invoice], total: 1 })
      queryClient.invalidateQueries({ queryKey: ['service-request', id] })
      queryClient.invalidateQueries({ queryKey: ['service-requests'] })
      queryClient.invalidateQueries({ queryKey: ['service-invoices'] })
      queryClient.invalidateQueries({ queryKey: ['billing-service-invoices'] })
      queryClient.invalidateQueries({ queryKey: ['billing-service-quotations'] })
    },
    onError: (err: any) => {
      toast.error(err.response?.data?.detail || 'Failed to generate service invoice')
    },
  })

  const openEditInvoice = () => {
    if (!resolvedInvoice) return
    setEditInvoiceAmountPaid(String(resolvedInvoice.amount_paid ?? 0))
    setEditInvoiceStatus(resolvedInvoice.status ?? '')
    setEditInvoiceDueDate(resolvedInvoice.due_date ? resolvedInvoice.due_date.split('T')[0] : '')
    setEditInvoiceNotes(resolvedInvoice.notes ?? '')
    setEditInvoiceOpen(true)
  }

  const editInvoiceMutation = useMutation({
    mutationFn: () => updateServiceInvoice(resolvedInvoice!.id, {
      amount_paid: Number(editInvoiceAmountPaid || 0),
      status: editInvoiceStatus || undefined,
      due_date: editInvoiceDueDate || undefined,
      notes: editInvoiceNotes || undefined,
    }),
    onSuccess: (updated) => {
      toast.success('Invoice updated')
      setEditInvoiceOpen(false)
      queryClient.setQueryData(['service-request', id], (old: any) =>
        old ? { ...old, service_invoice: updated } : old
      )
      queryClient.setQueryData(['service-invoices-for-sr', id], { items: [updated], total: 1 })
      queryClient.invalidateQueries({ queryKey: ['service-invoices'] })
      queryClient.invalidateQueries({ queryKey: ['billing-service-invoices'] })
    },
    onError: (err: any) => {
      toast.error(err.response?.data?.detail || 'Failed to update invoice')
    },
  })

  const handleAdvanceStatus = () => {
    if (!sr) return
    const next = NEXT_STATUS[sr.status]
    if (!next) return

    const payload: ServiceRequestUpdate = { status: next as SRStatus }

    // If moving to assigned, require technician
    if (next === 'assigned') {
      if (!technicianId) {
        toast.warning('Please select a technician before assigning')
        return
      }
      payload.assigned_technician_id = technicianId as number
    }

    updateMutation.mutate(payload)
  }

  const handleStatusOnlyWorkOrderUpdate = () => {
    if (!sr) return
    if (serviceWorkflowStatus === sr.status) {
      toast.info('Select a different status first')
      return
    }
    if (serviceWorkflowStatus === 'completed') {
      if (timeSpentHours <= 0) {
        toast.warning('Save at least one work session before completing')
        return
      }
    }
    updateMutation.mutate({ status: serviceWorkflowStatus })
  }

  const handleUpdateWorkOrder = () => {
    const manualHoursProvided = sessionTotalWorkHours.trim() !== ''
    const manualHours = manualHoursProvided ? Number(sessionTotalWorkHours) : 0
    if (manualHoursProvided) {
      if (Number.isNaN(manualHours) || manualHours <= 0) {
        toast.error('Total working hours must be greater than zero')
        return
      }
    } else {
      if (!sessionStartTime || !sessionEndTime) {
        toast.error('Start/end time or total working hours is required')
        return
      }
      const start = new Date(sessionStartTime)
      const end = new Date(sessionEndTime)
      if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime()) || end <= start) {
        toast.error('End time must be after start time')
        return
      }
    }
    if (Number(sessionBreakMinutes || 0) < 0) {
      toast.error('Break time cannot be negative')
      return
    }
    if (sessionTotalMileage.trim() !== '') {
      const mileage = Number(sessionTotalMileage)
      if (Number.isNaN(mileage) || mileage < 0) {
        toast.error('Total mileage cannot be negative')
        return
      }
    }
    if (!partQuantitiesAreValid()) return
    // Hours logged must say what was found and what was done.
    if (!sessionDiagnosis.trim() || !sessionWorkDone.trim()) {
      toast.error('Enter the diagnosis and the work done for this work session')
      return
    }
    workSessionMutation.mutate()
  }

  const partQuantitiesAreValid = () => {
    for (const part of selectedServicePartValues) {
      const quantity = Number(partQuantities[part.id] ?? '1')
      if (!Number.isInteger(quantity) || quantity <= 0) {
        toast.error(`Enter a whole quantity greater than zero for ${part.part_number}`)
        return false
      }
      if (quantity > part.quantity_on_hand) {
        toast.error(`${part.part_number} only has ${part.quantity_on_hand} unit${part.quantity_on_hand === 1 ? '' : 's'} available`)
        return false
      }
    }
    return true
  }

  const handleAddToWorkOrder = () => {
    if (!partQuantitiesAreValid()) return
    // Without hours nothing is required; with nothing in it, it can still change the status.
    const empty = !sessionDiagnosis.trim() && !sessionWorkDone.trim() && !sessionNotes.trim()
      && selectedTestEquipmentIds.length === 0 && selectedServiceParts.length === 0
    const statusChanges = Boolean(canLogWorkForRequest && sr && serviceWorkflowStatus !== sr.status)
    if (empty && !statusChanges) {
      toast.info('Nothing to save: add something to the work order, or change the service status')
      return
    }
    additionMutation.mutate()
  }

  const handleCancel = () => {
    updateMutation.mutate({ status: 'cancelled' })
    setCancelOpen(false)
  }

  const handleChangeTechnician = () => {
    if (!technicianId) {
      toast.warning('Select a technician first')
      return
    }
    updateMutation.mutate({ assigned_technician_id: technicianId as number })
  }



  const handleUpdateFlag = (payload: Partial<ServiceRequestUpdate>) => {
    updateMutation.mutate(payload)
  }

  const handleSaveTime = () => {
    const newHours = parseFloat(editTimeValue)
    if (isNaN(newHours) || newHours < 0) {
      toast.error('Enter a valid number of hours (e.g. 2.5)')
      return
    }
    if (editTimeReason.trim().length < 3) {
      toast.error('Give the reason for the correction')
      return
    }
    correctHoursMutation.mutate({ total_hours: Math.round(newHours * 100) / 100, reason: editTimeReason.trim() })
  }

  const startHoursCorrection = (hours: number) => {
    setEditTimeValue(hours.toFixed(2))
    setEditTimeReason('')
    setEditingTime(true)
  }

  const billableQuotations = useMemo(
    () => (sr?.quotations || []).filter(q => !['paid', 'partially_paid', 'included_in_invoice', 'cancelled', 'rejected'].includes(String(q.status || '').toLowerCase())),
    [sr?.quotations]
  )
  const paidQuotations = useMemo(
    () => (sr?.quotations || [])
      .filter(q => String(q.status || '').toLowerCase() === 'paid')
      .map(q => ({
        ...q,
        paidAmount: (q.payments || []).reduce((sum, payment) => sum + Number(payment.amount || 0), 0),
      })),
    [sr?.quotations]
  )

  // Times and hours exactly as the printed invoice shows them.
  const invoiceClock = (value: string | null) => {
    if (!value) return ''
    const parsed = new Date(value)
    return Number.isNaN(parsed.getTime()) ? '' : parsed.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' })
  }
  const hoursText = (value: number | null | undefined) => `${Number(value ?? 0).toFixed(2)} hrs`

  const formatDateTime = (d: string | null) => {
    if (!d) return '—'
    const utc = /Z|[+-]\d{2}:/.test(d) ? d : d + 'Z'
    return new Date(utc).toLocaleString('en-US', {
      month: 'short', day: 'numeric', year: 'numeric',
      hour: '2-digit', minute: '2-digit',
    })
  }

  const getHistoryChanges = (changes: unknown): Record<string, unknown> => {
    if (!changes || typeof changes !== 'object' || Array.isArray(changes)) return {}
    return changes as Record<string, unknown>
  }

  const formatHistoryValue = (value: unknown, field?: string) => {
    if (value === null || value === undefined || value === '') return '---'
    // A legacy session's day, kept as the date it is (never shifted by a time zone).
    if (field === 'work_date' && typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value)) {
      const [year, month, day] = value.split('-').map(Number)
      return new Date(year, month - 1, day).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })
    }
    if (field && HISTORY_DATE_FIELDS.has(field) && typeof value === 'string') return formatDateTime(value)
    if (field === 'break_minutes') return `${Number(value || 0)} min`
    if (field === 'total_mileage') return `${Number(value || 0).toFixed(2)} mi`
    if (field === 'duration_hours' || field === 'total_hours') return `${Number(value || 0).toFixed(2)} hrs`
    if (field === 'status' && typeof value === 'string') return STATUS_LABELS[value] || value.replace(/_/g, ' ')
    if (typeof value === 'object') {
      try {
        return JSON.stringify(value)
      } catch {
        return String(value)
      }
    }
    return String(value)
  }

  const renderHistoryChange = (field: string, change: unknown) => {
    if (change && typeof change === 'object' && !Array.isArray(change) && ('from' in change || 'to' in change)) {
      const pair = change as { from?: unknown; to?: unknown }
      return `${formatHistoryValue(pair.from, field)} -> ${formatHistoryValue(pair.to, field)}`
    }
    return formatHistoryValue(change, field)
  }

  const renderTestEquipmentHistory = (value: unknown) => {
    const items = Array.isArray(value) ? value : []
    if (!items.length) return null
    return (
      <Box sx={{ mt: 1, display: 'flex', flexDirection: 'column', gap: 0.75 }}>
        <Typography sx={{ color: '#475569', fontSize: '0.75rem', fontWeight: 900 }}>
          Test Equipment Used
        </Typography>
        <Box sx={{ display: 'grid', gap: 0.75 }}>
          {items.map((raw: any, itemIndex: number) => (
            <Box
              key={`${raw?.id || raw?.serial_number || 'test-equipment'}-${itemIndex}`}
              sx={{
                display: 'flex',
                gap: 1,
                alignItems: 'center',
                p: 1,
                borderRadius: '10px',
                bgcolor: '#FAF5FF',
                border: '1px solid #EDE9FE',
              }}
            >
              <Avatar
                src={resolveUploadUrl(raw?.image_url)}
                variant="rounded"
                sx={{ width: 38, height: 38, bgcolor: '#F5F3FF', color: '#7C3AED', borderRadius: '9px' }}
              >
                <AssessmentIcon fontSize="small" />
              </Avatar>
              <Box sx={{ minWidth: 0 }}>
                <Typography sx={{ color: '#1E1B4B', fontSize: '0.78rem', fontWeight: 900 }}>
                  {raw?.tem || raw?.description || 'Test Equipment'}
                </Typography>
                <Typography sx={{ color: '#64748B', fontSize: '0.72rem' }}>
                  {[raw?.mrf, raw?.model, raw?.serial_number].filter(Boolean).join(' / ') || raw?.asset || 'No details'}
                </Typography>
              </Box>
            </Box>
          ))}
        </Box>
      </Box>
    )
  }

  const renderPartsHistory = (value: unknown) => {
    const items = Array.isArray(value) ? value : []
    if (!items.length) return null
    return (
      <Box sx={{ mt: 1, display: 'flex', flexDirection: 'column', gap: 0.75 }}>
        <Typography sx={{ color: '#475569', fontSize: '0.75rem', fontWeight: 900 }}>
          Parts Used
        </Typography>
        <Box sx={{ display: 'grid', gap: 0.75 }}>
          {items.map((raw: any, itemIndex: number) => (
            <Box
              key={`${raw?.id || raw?.part_number || 'part'}-${itemIndex}`}
              sx={{ display: 'flex', gap: 1, alignItems: 'center', p: 1, borderRadius: '10px', bgcolor: '#F0FDF4', border: '1px solid #BBF7D0' }}
            >
              <Avatar
                src={resolveUploadUrl(raw?.default_picture_url)}
                variant="rounded"
                sx={{ width: 38, height: 38, bgcolor: '#DCFCE7', color: '#059669', borderRadius: '9px' }}
              >
                <BuildIcon fontSize="small" />
              </Avatar>
              <Box sx={{ minWidth: 0, flex: 1 }}>
                <Typography sx={{ color: '#1E1B4B', fontSize: '0.78rem', fontWeight: 900 }}>
                  {raw?.part_number || 'Inventory Part'} - {raw?.description || 'No description'}
                </Typography>
                <Typography sx={{ color: '#64748B', fontSize: '0.72rem' }}>
                  Quantity used: {Number(raw?.quantity_used || 0)} · Stock remaining: {Number(raw?.balance_after || 0)}
                </Typography>
              </Box>
            </Box>
          ))}
        </Box>
      </Box>
    )
  }

  const displayedHistory = useMemo(() => {
    const history = sr?.history || []
    const completedSessionIds = new Set(
      history
        .filter((entry) => entry.action === 'technician_clock_out' || entry.action === 'technician_work_session')
        .map((entry) => getHistoryChanges(entry.changes).session_id)
        .filter(Boolean)
    )

    return history.filter((entry) => {
      if (entry.action !== 'technician_clock_in') return true
      const sessionId = getHistoryChanges(entry.changes).session_id
      return !sessionId || !completedSessionIds.has(sessionId)
    })
  }, [sr?.history])

  if (isLoading) {
    return (
      <Box sx={{ p: 3 }}>
        <Skeleton variant="rectangular" height={200} sx={{ borderRadius: 3, mb: 3 }} />
        <Skeleton variant="rectangular" height={400} sx={{ borderRadius: 3 }} />
      </Box>
    )
  }

  if (isError) {
    const status = (error as any)?.response?.status
    const apiDetail = (error as any)?.response?.data?.detail
    const notFound = status === 404
    return (
      <Box sx={{ p: 3, textAlign: 'center' }}>
        <Typography variant="h6">
          {notFound ? 'Service request not found' : 'Unable to load service request'}
        </Typography>
        <Typography sx={{ mt: 1, color: '#64748B' }}>
          {notFound
            ? 'This service request no longer exists or is unavailable.'
            : (typeof apiDetail === 'string' ? apiDetail : 'The server could not load this request. Please retry.')}
        </Typography>
        <Box sx={{ mt: 2, display: 'flex', justifyContent: 'center', gap: 1.5 }}>
          {!notFound && <Button variant="contained" onClick={() => refetch()}>Retry</Button>}
          <Button onClick={() => navigate(serviceRequestListPath())}>Back to List</Button>
        </Box>
      </Box>
    )
  }

  if (!sr) {
    return (
      <Box sx={{ p: 3, textAlign: 'center' }}>
        <Typography variant="h6">Service request not found</Typography>
        <Button onClick={() => navigate(serviceRequestListPath())} sx={{ mt: 2 }}>
          Back to List
        </Button>
      </Box>
    )
  }

  const pColor = PRIORITY_COLORS[sr.priority] || PRIORITY_COLORS.low
  const sColor = STATUS_COLORS[sr.status] || STATUS_COLORS.new
  const progressStatus = SERVICE_WORKFLOW_STATUS_OPTIONS.some(option => option.value === sr.status) && sr.status !== 'completed'
    ? 'in_progress'
    : sr.status
  const currentStepIndex = STATUS_STEPS.indexOf(progressStatus)
  const isTerminal = sr.status === 'completed' || sr.status === 'cancelled'
  // Until it is completed, a request's report so far can be downloaded; completed, its
  // report is in Reports as before, and a cancelled request has none.
  const canDownloadProgressReport = !isTerminal && canViewServiceReports
  // Reopening is for Admins and Super Admins. A paid or partly paid invoice can be
  // reopened too: new work is added to it; never while a payment is waiting.
  const canReopen = sr.status === 'completed' && ['superadmin', 'admin'].includes(String(user?.role || ''))
  const invoiceHasPayment = Boolean(resolvedInvoice && (
    Number(resolvedInvoice.amount_paid || 0) > 0 || ['paid', 'partially_paid'].includes(String(resolvedInvoice.status))
  ))
  const reopenBlockedReason = resolvedInvoice?.payment_pending_review
    ? `A payment for invoice ${resolvedInvoice.invoice_number} is waiting for review.`
    : null
  // Labour as billed: once invoiced, the invoice's labour line -- the stored
  // cost can predate a change of tier and disagree with what was billed.
  const invoiceLabourLine = resolvedInvoice && !sr.invoice_needs_revision
    ? (resolvedInvoice.line_items || []).find(line => /^service labor/i.test(String(line.description || '')))
    : undefined
  const displayedLabourCost = resolvedInvoice && !sr.invoice_needs_revision
    ? Number(invoiceLabourLine?.total_amount || 0)
    : Number(sr.total_cost || 0)
  // Reopened and closed again: generating updates the same invoice, paid or not.
  const revisingInvoice = Boolean(sr.invoice_needs_revision && resolvedInvoice)
  const downloadProgressReport = async () => {
    if (downloadingProgressReport) return
    setDownloadingProgressReport(true)
    try {
      await downloadServiceProgressReport(await fetchServiceProgressReport(sr.id))
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'The progress report could not be downloaded. Please try again.')
      if (err?.response?.status === 409) queryClient.invalidateQueries({ queryKey: ['service-request', id] })
    } finally {
      setDownloadingProgressReport(false)
    }
  }
  const nextStatus = NEXT_STATUS[sr.status]
  const canLogWork = canLogWorkForRequest
  // Once completed, adding without time is the only kind of entry left.
  const addingWithoutTime = !canLogWork || workEntryMode === 'addition'
  // An administrator corrects total hours, with a reason, until invoiced.
  const canCorrectHours = canManageServiceBilling && (sr.is_invoiced === false || Boolean(sr.invoice_needs_revision)) && !['new', 'cancelled'].includes(sr.status)
  // Total hours show in the work card and in the summary; the correction is
  // offered in the work card when it is shown, so only one editor ever opens.
  const hoursCorrectedInWorkCard = canLogWork || canAddWithoutTime
  const hoursCorrectionEditor = (
    <Box sx={{ display: 'grid', gap: 0.75, mt: 0.75 }}>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, flexWrap: 'wrap' }}>
        <TextField
          size="small"
          type="number"
          label="Corrected total"
          value={editTimeValue}
          onChange={(e) => setEditTimeValue(e.target.value)}
          inputProps={{ min: 0, step: 0.01 }}
          sx={{ width: 130 }}
          autoFocus
          onKeyDown={(e) => { if (e.key === 'Escape') setEditingTime(false) }}
        />
        <Typography sx={{ color: '#64748B', fontSize: '0.82rem' }}>hrs</Typography>
      </Box>
      <TextField
        size="small"
        label="Reason for the correction"
        value={editTimeReason}
        onChange={(e) => setEditTimeReason(e.target.value)}
        inputProps={{ maxLength: 500 }}
        fullWidth
        onKeyDown={(e) => { if (e.key === 'Enter') handleSaveTime(); if (e.key === 'Escape') setEditingTime(false) }}
      />
      <Box sx={{ display: 'flex', gap: 0.75 }}>
        <Button
          size="small"
          variant="contained"
          onClick={handleSaveTime}
          disabled={correctHoursMutation.isPending}
          sx={{ minWidth: 0, px: 1.5, py: 0.4, fontSize: '0.75rem', bgcolor: '#7C3AED', '&:hover': { bgcolor: '#6D28D9' } }}
        >
          Save
        </Button>
        <Button size="small" onClick={() => setEditingTime(false)} sx={{ minWidth: 0, px: 1, py: 0.4, fontSize: '0.75rem' }}>
          Cancel
        </Button>
      </Box>
    </Box>
  )
  const canCustomerCancelRequest = isFacilityCustomerView && canEditServiceRequests && sr.status === 'new' && sr.requester_id === user?.id
  const timeSpentHours = Number(sr.time_spent_hours || 0)
  const tierLaborRate = Number(sr.tier_labor_rate_per_hour || 0)
  const tierMileageRate = Number(sr.tier_mileage_rate || 0)
  const tierServiceCallFee = Number(sr.tier_service_call_fee || 0)
  const calculatedServiceCost = Number(sr.calculated_service_cost ?? (timeSpentHours * tierLaborRate))
  const totalSessionMileage = (sr.history || [])
    .filter(entry => entry.action === 'technician_clock_out' || entry.action === 'technician_work_session')
    .reduce((sum, entry) => sum + Number(getHistoryChanges(entry.changes).total_mileage || 0), 0)
  const calculatedMileageTravelCharge = totalSessionMileage * tierMileageRate
  const selectedQuotations = includeQuotations
    ? billableQuotations.filter(q => selectedQuotationIds.includes(q.id))
    : []
  // Included at their amount before their own tax: the invoice is taxed as a whole.
  // Each quotation at its full amount, its own tax included, as the customer accepted it.
  const selectedQuotationTotal = selectedQuotations.reduce((sum, q) => sum + quotationInvoiceAmount(q), 0)
  const invoiceLaborAmount = invoiceLaborFees.trim() === '' ? calculatedServiceCost : Number(invoiceLaborFees || 0)
  // What is seen here is what is charged: empty or below zero bills no fee.
  const invoiceServiceCallAmount = Math.max(Number(invoiceServiceCallFee || 0), 0)
  const invoiceTravelAmount = invoiceTravelMode === 'mileage'
    ? calculatedMileageTravelCharge
    : Number(invoiceTravelCharges || 0)
  const serviceTaxRate = Number(sr.service_tax_rate ?? DEFAULT_SERVICE_TAX_RATE)
  // Taxed only with a quotation included, then on all of it but travel.
  const invoiceTaxableAmount = serviceInvoiceTaxable(
    invoiceServiceCallAmount, invoiceLaborAmount, selectedQuotationTotal, selectedQuotations.length > 0,
  )
  const calculatedInvoiceTax = serviceTaxOn(invoiceTaxableAmount, serviceTaxRate)
  const invoiceTaxAmount = invoiceTaxOverride === null ? calculatedInvoiceTax : Math.max(Number(invoiceTaxOverride || 0), 0)
  const invoicePreviewTotal = Math.max(
    invoiceServiceCallAmount + invoiceLaborAmount + invoiceTravelAmount + selectedQuotationTotal + invoiceTaxAmount - Number(invoiceDiscountAmount || 0),
    0
  )

  const openInvoiceDialog = () => {
    setIncludeQuotations(false)
    setSelectedQuotationIds(billableQuotations.map(q => q.id))
    setInvoiceDueDate('')
    setInvoiceTaxOverride(null)
    setInvoiceDiscountAmount('0')
    setInvoiceNotes(`Service invoice for ${sr.request_number}.`)
    setInvoiceLaborFees(calculatedServiceCost.toFixed(2))
    setInvoiceServiceCallFee(tierServiceCallFee.toFixed(2))
    setInvoiceWorkEntries([])
    setInvoiceHoursCorrection(null)
    void fetchInvoiceWorkEntries(sr.id)
      .then(preview => {
        setInvoiceWorkEntries(preview.items)
        setInvoiceHoursCorrection(preview.hours_correction)
      })
      .catch(() => toast.warning('The work details could not be loaded; the invoice will use them as recorded'))
    setInvoiceTravelMode('fixed')
    setInvoiceTravelCharges('0')
    if (revisingInvoice && resolvedInvoice) {
      // An update starts from what the invoice carried; labour and the Service
      // Fee come from the request's hours and its current tier, as for any invoice.
      setInvoiceDiscountAmount(String(Number(resolvedInvoice.discount_amount || 0)))
      setInvoiceTravelCharges(String(Number(resolvedInvoice.travel_charges || 0)))
      if (resolvedInvoice.notes) setInvoiceNotes(resolvedInvoice.notes)
    }
    setInvoiceOpen(true)
  }

  return (
    <Box className="page-enter">
      {/* Back Button, and the report so far while the request is open */}
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 1, flexWrap: 'wrap', mb: 2 }}>
        <Button
          startIcon={<ArrowBackIcon />}
          onClick={() => navigate(serviceRequestListPath())}
          sx={{
            color: '#7C3AED', fontWeight: 600,
            '&:hover': { backgroundColor: '#F5F3FF' },
          }}
        >
          Back to Service Requests
        </Button>
        {canReopen && (
          <Box component="span" title={reopenBlockedReason || ''}>
            <Button
              variant="outlined"
              data-reopen-request
              startIcon={<ReplayIcon />}
              disabled={Boolean(reopenBlockedReason)}
              onClick={() => setReopenOpen(true)}
              sx={{ borderRadius: '12px', fontWeight: 800, textTransform: 'none', borderColor: '#FCD34D', color: '#92400E', '&:hover': { borderColor: '#F59E0B', backgroundColor: '#FFFBEB' } }}
            >
              Reopen Request
            </Button>
          </Box>
        )}
        {canDownloadProgressReport && (
          <Button
            variant="outlined"
            data-progress-report
            startIcon={downloadingProgressReport ? <CircularProgress size={16} /> : <PictureAsPdfIcon />}
            disabled={downloadingProgressReport}
            onClick={() => { void downloadProgressReport() }}
            sx={{ borderRadius: '12px', fontWeight: 800, textTransform: 'none', borderColor: '#C4B5FD', color: '#6D28D9', '&:hover': { borderColor: '#7C3AED', backgroundColor: '#F5F3FF' } }}
          >
            {downloadingProgressReport ? 'Preparing PDF…' : 'Download Progress Report'}
          </Button>
        )}
      </Box>

      {revisingInvoice && resolvedInvoice && (
        <Alert severity="warning" data-revision-notice sx={{ mb: 2, borderRadius: '14px', fontWeight: 600 }}>
          {invoiceHasPayment
            ? sr.status === 'completed'
              ? `Reopened and closed again: update invoice ${resolvedInvoice.invoice_number} to add the new work to it. What was paid stays paid; the new work becomes its balance, to be approved by Billing.`
              : `Reopened: new work will be added to invoice ${resolvedInvoice.invoice_number} when this request is closed again. What was paid stays paid.`
            : sr.status === 'completed'
              ? `Reopened and closed again: update invoice ${resolvedInvoice.invoice_number} to put the current work and rates on it. It keeps its number, and cannot be paid until it is updated and approved.`
              : `Reopened: invoice ${resolvedInvoice.invoice_number} will be updated when this request is closed again. It cannot be paid until then.`}
        </Alert>
      )}

      {/* Header Card */}
      <Card
        sx={{
          mb: 3, overflow: 'hidden', position: 'relative', color: '#fff',
          borderRadius: '24px',
          border: '1px solid rgba(255,255,255,0.14)',
          background: 'linear-gradient(135deg, #7C3AED 0%, #8A46C2 52%, #9A55B0 100%)',
          boxShadow: '0 26px 60px -20px rgba(124,58,237,0.55)',
          '@keyframes srPulse': {
            '0%': { boxShadow: '0 0 0 0 rgba(255,255,255,0.5)' },
            '70%': { boxShadow: '0 0 0 12px rgba(255,255,255,0)' },
            '100%': { boxShadow: '0 0 0 0 rgba(255,255,255,0)' },
          },
        }}
      >
        <Box aria-hidden sx={{ position: 'absolute', inset: 0, pointerEvents: 'none', background: 'radial-gradient(130% 130% at 0% 0%, rgba(255,255,255,0.24), rgba(255,255,255,0) 46%)' }} />
        <Box aria-hidden sx={{ position: 'absolute', right: -26, top: -34, opacity: 0.1, transform: 'rotate(-8deg)', pointerEvents: 'none' }}>
          <BuildIcon sx={{ fontSize: '13rem' }} />
        </Box>
        <Box sx={{ p: { xs: 2.5, md: 3.5 }, position: 'relative', zIndex: 1 }}>
          <Box sx={{ display: 'flex', flexWrap: 'wrap', alignItems: 'flex-start', justifyContent: 'space-between', gap: 2, mb: { xs: 3, md: 3.5 } }}>
            <Box sx={{ minWidth: 0 }}>
              <Box sx={{ display: 'inline-flex', alignItems: 'center', gap: 0.75, mb: 1.25, px: 1.25, py: 0.5, borderRadius: '999px', backgroundColor: 'rgba(255,255,255,0.14)', border: '1px solid rgba(255,255,255,0.22)', backdropFilter: 'blur(8px)' }}>
                <BuildIcon sx={{ fontSize: '0.85rem', opacity: 0.9 }} />
                <Typography sx={{ fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace', fontSize: '0.72rem', fontWeight: 800, letterSpacing: '0.08em', color: 'rgba(255,255,255,0.95)' }}>
                  {sr.request_number}
                </Typography>
              </Box>
              <Typography sx={{ fontWeight: 900, letterSpacing: '-0.02em', lineHeight: 1.05, fontSize: { xs: '1.55rem', md: '1.95rem' }, color: '#fff' }}>
                Service Request
              </Typography>
              {(sr.facility_name || sr.equipment_name || sr.created_at) && (
                <Box sx={{ mt: 1, display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 0.85, fontSize: '0.8rem', fontWeight: 600, color: 'rgba(255,255,255,0.85)' }}>
                  {sr.facility_name && (
                    <Box component="span" sx={{ display: 'inline-flex', alignItems: 'center', gap: 0.5 }}>
                      <BusinessIcon sx={{ fontSize: '0.95rem', opacity: 0.85 }} />{sr.facility_name}
                    </Box>
                  )}
                  {sr.equipment_name && (<><Box component="span" sx={{ opacity: 0.45 }}>•</Box><Box component="span">{sr.equipment_name}</Box></>)}
                  {sr.created_at && (<><Box component="span" sx={{ opacity: 0.45 }}>•</Box><Box component="span" sx={{ display: 'inline-flex', alignItems: 'center', gap: 0.5 }}><AccessTimeIcon sx={{ fontSize: '0.9rem', opacity: 0.85 }} />Opened {new Date(sr.created_at).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })}</Box></>)}
                </Box>
              )}
            </Box>
            <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1, justifyContent: 'flex-end' }}>
              {isFacilityCustomerView && (
                <Chip label="Facility Portal" size="small" sx={{ height: 30, fontWeight: 800, fontSize: '0.72rem', color: '#fff', backgroundColor: 'rgba(255,255,255,0.16)', border: '1px solid rgba(255,255,255,0.24)', backdropFilter: 'blur(10px)' }} />
              )}
              <Box sx={{ display: 'inline-flex', alignItems: 'center', gap: 0.85, px: 1.4, height: 30, borderRadius: '999px', backgroundColor: 'rgba(255,255,255,0.14)', border: '1px solid rgba(255,255,255,0.24)', backdropFilter: 'blur(10px)' }}>
                <Box sx={{ width: 8, height: 8, borderRadius: '50%', backgroundColor: pColor.color, boxShadow: '0 0 0 3px rgba(255,255,255,0.16)' }} />
                <Typography sx={{ fontSize: '0.72rem', fontWeight: 800, color: '#fff' }}><Box component="span" sx={{ opacity: 0.72, mr: 0.5, fontWeight: 700 }}>Priority</Box>{sr.priority.charAt(0).toUpperCase() + sr.priority.slice(1)}</Typography>
              </Box>
              <Box sx={{ display: 'inline-flex', alignItems: 'center', gap: 0.85, px: 1.4, height: 30, borderRadius: '999px', backgroundColor: 'rgba(255,255,255,0.2)', border: '1px solid rgba(255,255,255,0.3)', backdropFilter: 'blur(10px)' }}>
                <Box sx={{ width: 8, height: 8, borderRadius: '50%', backgroundColor: sColor.color, boxShadow: '0 0 0 3px rgba(255,255,255,0.16)' }} />
                <Typography sx={{ fontSize: '0.72rem', fontWeight: 800, color: '#fff' }}>{STATUS_LABELS[sr.status] || sr.status}</Typography>
              </Box>
            </Box>
          </Box>

          {/* Status Progress Tracker */}
          <Box sx={{ position: 'relative', display: 'flex', alignItems: 'flex-start' }}>
            {STATUS_STEPS.map((step, i) => {
              const isCancelled = sr.status === 'cancelled'
              const isCompletedReq = sr.status === 'completed'
              const isActive = i <= currentStepIndex && !isCancelled
              const isDone = isActive && (i < currentStepIndex || isCompletedReq)
              const isCurrent = !isCompletedReq && !isCancelled && step === progressStatus
              const fillNext = (i < currentStepIndex && !isCancelled) || isCompletedReq
              return (
                <Box key={step} sx={{ flex: 1, minWidth: 0, position: 'relative', display: 'flex', flexDirection: 'column', alignItems: 'center' }}>
                  {i < STATUS_STEPS.length - 1 && (
                    <Box aria-hidden sx={{ position: 'absolute', top: 16, left: '50%', width: '100%', height: 4, borderRadius: '999px', backgroundColor: 'rgba(255,255,255,0.18)', overflow: 'hidden', zIndex: 0 }}>
                      <Box sx={{ height: '100%', borderRadius: '999px', backgroundColor: '#fff', transition: 'width .5s ease', width: fillNext ? '100%' : '0%' }} />
                    </Box>
                  )}
                  <Box
                    sx={{
                      zIndex: 1, width: 36, height: 36, borderRadius: '50%',
                      display: 'flex', alignItems: 'center', justifyContent: 'center',
                      fontWeight: 800, fontSize: '0.82rem',
                      backgroundColor: isActive ? '#fff' : 'rgba(255,255,255,0.12)',
                      color: isActive ? '#6D28D9' : 'rgba(255,255,255,0.7)',
                      border: isActive ? 'none' : '1.5px solid rgba(255,255,255,0.4)',
                      boxShadow: isActive ? '0 8px 20px -8px rgba(15,23,42,0.5)' : 'none',
                      transition: 'all .3s ease',
                      animation: isCurrent ? 'srPulse 2.2s ease-out infinite' : 'none',
                      '@media (prefers-reduced-motion: reduce)': { animation: 'none' },
                    }}
                  >
                    {isDone ? <CheckRoundedIcon sx={{ fontSize: '1.15rem' }} /> : i + 1}
                  </Box>
                  <Typography
                    sx={{
                      mt: 1.25, px: 0.5, textAlign: 'center', lineHeight: 1.25,
                      fontSize: { xs: '0.56rem', sm: '0.66rem' }, fontWeight: 800,
                      letterSpacing: '0.04em', textTransform: 'uppercase',
                      color: isCurrent ? '#fff' : isActive ? 'rgba(255,255,255,0.92)' : 'rgba(255,255,255,0.62)',
                      textShadow: '0 1px 8px rgba(15,23,42,0.28)',
                    }}
                  >
                    {STATUS_LABELS[step]}
                  </Typography>
                </Box>
              )
            })}
          </Box>
        </Box>
      </Card>

      <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' }, gap: 3 }}>
        {/* Left Column — Info */}
        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
          {/* Problem Description */}
          <Card sx={{ p: 3 }}>
            <Typography sx={{ fontWeight: 700, color: '#1E1B4B', mb: 2, fontSize: '1rem' }}>
              Service Required
            </Typography>
            <Typography
              sx={{
                color: '#374151', lineHeight: 1.7, fontSize: '0.9rem',
                backgroundColor: '#F9FAFB', p: 2, borderRadius: '12px',
                border: '1px solid #F3F4F6',
              }}
            >
              {sr.service_required || sr.problem_description}
            </Typography>
          </Card>

          {/* Details Cards */}
          <Card sx={{ p: 3 }}>
            <Typography sx={{ fontWeight: 700, color: '#1E1B4B', mb: 2, fontSize: '1rem' }}>
              Details
            </Typography>
            <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
              {/* Facility */}
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, p: 1.5, borderRadius: '12px', backgroundColor: '#F5F3FF' }}>
                <Avatar sx={{ backgroundColor: '#EDE9FE', color: '#7C3AED', width: 36, height: 36 }}>
                  <BusinessIcon sx={{ fontSize: '1.1rem' }} />
                </Avatar>
                <Box>
                  <Typography sx={{ fontSize: '0.7rem', fontWeight: 600, color: '#9CA3AF', textTransform: 'uppercase' }}>
                    Facility
                  </Typography>
                  <Typography sx={{ fontWeight: 600, color: '#1E1B4B', fontSize: '0.9rem' }}>
                    {sr.facility_name || '—'}
                  </Typography>
                </Box>
              </Box>

              {/* Equipment */}
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, p: 1.5, borderRadius: '12px', backgroundColor: '#EFF6FF' }}>
                <Avatar sx={{ backgroundColor: '#DBEAFE', color: '#1D4ED8', width: 36, height: 36 }}>
                  <PrecisionManufacturingIcon sx={{ fontSize: '1.1rem' }} />
                </Avatar>
                <Box>
                  <Typography sx={{ fontSize: '0.7rem', fontWeight: 600, color: '#9CA3AF', textTransform: 'uppercase' }}>
                    Equipment
                  </Typography>
                  <Typography sx={{ fontWeight: 600, color: '#1E1B4B', fontSize: '0.9rem' }}>
                    {sr.equipment_name || '—'}
                  </Typography>
                </Box>
              </Box>

              {/* Asset # -- the asset_tag entered as "Asset #" in Facilities; how the unit is identified on site */}
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, p: 1.5, borderRadius: '12px', backgroundColor: '#ECFEFF' }}>
                <Avatar sx={{ backgroundColor: '#CFFAFE', color: '#0E7490', width: 36, height: 36 }}>
                  <LocalOfferIcon sx={{ fontSize: '1.1rem' }} />
                </Avatar>
                <Box>
                  <Typography sx={{ fontSize: '0.7rem', fontWeight: 600, color: '#9CA3AF', textTransform: 'uppercase' }}>
                    Asset #
                  </Typography>
                  <Typography sx={{ fontWeight: 600, color: '#1E1B4B', fontSize: '0.9rem' }}>
                    {sr.equipment_asset_tag || '—'}
                  </Typography>
                </Box>
              </Box>

              {/* Serial # -- entered as "Serial" when the equipment is added in Facilities */}
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, p: 1.5, borderRadius: '12px', backgroundColor: '#EEF2FF' }}>
                <Avatar sx={{ backgroundColor: '#E0E7FF', color: '#4338CA', width: 36, height: 36 }}>
                  <NumbersIcon sx={{ fontSize: '1.1rem' }} />
                </Avatar>
                <Box>
                  <Typography sx={{ fontSize: '0.7rem', fontWeight: 600, color: '#9CA3AF', textTransform: 'uppercase' }}>
                    Serial #
                  </Typography>
                  <Typography sx={{ fontWeight: 600, color: '#1E1B4B', fontSize: '0.9rem' }}>
                    {sr.equipment_serial_number || '—'}
                  </Typography>
                </Box>
              </Box>

              {/* Description of the asset, as entered in Facilities. Can be long, so it wraps. */}
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, p: 1.5, borderRadius: '12px', backgroundColor: '#F0F9FF' }}>
                <Avatar sx={{ backgroundColor: '#E0F2FE', color: '#0369A1', width: 36, height: 36 }}>
                  <NotesIcon sx={{ fontSize: '1.1rem' }} />
                </Avatar>
                <Box sx={{ minWidth: 0 }}>
                  <Typography sx={{ fontSize: '0.7rem', fontWeight: 600, color: '#9CA3AF', textTransform: 'uppercase' }}>
                    Description
                  </Typography>
                  <Typography sx={{ fontWeight: 600, color: '#1E1B4B', fontSize: '0.9rem', whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>
                    {sr.equipment_description || '—'}
                  </Typography>
                </Box>
              </Box>

              {/* Requester */}
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, p: 1.5, borderRadius: '12px', backgroundColor: '#FDF4FF' }}>
                <Avatar sx={{ backgroundColor: '#F5D0FE', color: '#A21CAF', width: 36, height: 36 }}>
                  <PersonIcon sx={{ fontSize: '1.1rem' }} />
                </Avatar>
                <Box>
                  <Typography sx={{ fontSize: '0.7rem', fontWeight: 600, color: '#9CA3AF', textTransform: 'uppercase' }}>
                    Requested By
                  </Typography>
                  <Typography sx={{ fontWeight: 600, color: '#1E1B4B', fontSize: '0.9rem' }}>
                    {sr.requested_by_name || sr.requester_name || '---'}
                  </Typography>
                </Box>
              </Box>

              <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, p: 1.5, borderRadius: '12px', backgroundColor: '#FFF7ED' }}>
                <Avatar sx={{ backgroundColor: '#FFEDD5', color: '#C2410C', width: 36, height: 36 }}>
                  <AccessTimeIcon sx={{ fontSize: '1.1rem' }} />
                </Avatar>
                <Box>
                  <Typography sx={{ fontSize: '0.7rem', fontWeight: 600, color: '#9CA3AF', textTransform: 'uppercase' }}>
                    Preferred Date / Time
                  </Typography>
                  <Typography sx={{ fontWeight: 600, color: '#1E1B4B', fontSize: '0.9rem' }}>
                    {formatDateTime(sr.preferred_datetime)}
                  </Typography>
                </Box>
              </Box>

              <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, p: 1.5, borderRadius: '12px', backgroundColor: '#F8FAFC' }}>
                <Avatar sx={{ backgroundColor: '#E2E8F0', color: '#475569', width: 36, height: 36 }}>
                  <ReceiptLongIcon sx={{ fontSize: '1.1rem' }} />
                </Avatar>
                <Box>
                  <Typography sx={{ fontSize: '0.7rem', fontWeight: 600, color: '#9CA3AF', textTransform: 'uppercase' }}>
                    Reference #
                  </Typography>
                  <Typography sx={{ fontWeight: 600, color: '#1E1B4B', fontSize: '0.9rem' }}>
                    {sr.reference_number || '---'}
                  </Typography>
                </Box>
              </Box>

              {sr.request_image_url && (
                <Button
                  variant="outlined"
                  startIcon={<ImageIcon />}
                  onClick={() => setImageOpen(true)}
                  disabled={!requestImageUrl}
                  sx={{ borderRadius: '12px', fontWeight: 700, justifyContent: 'flex-start' }}
                >
                  View Attached Image
                </Button>
              )}

              {/* Technician */}
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, p: 1.5, borderRadius: '12px', backgroundColor: '#F0FDF4' }}>
                <Avatar sx={{ backgroundColor: '#D1FAE5', color: '#047857', width: 36, height: 36 }}>
                  <EngineeringIcon sx={{ fontSize: '1.1rem' }} />
                </Avatar>
                <Box>
                  <Typography sx={{ fontSize: '0.7rem', fontWeight: 600, color: '#9CA3AF', textTransform: 'uppercase' }}>
                    Assigned Technician
                  </Typography>
                  <Typography sx={{ fontWeight: 600, color: '#1E1B4B', fontSize: '0.9rem' }}>
                    {sr.technician_name || 'Not assigned'}
                  </Typography>
                </Box>
              </Box>
            </Box>
          </Card>

          <Card sx={{ p: 3 }}>
            <Typography sx={{ fontWeight: 700, color: '#1E1B4B', mb: 2, fontSize: '1rem' }}>
              Service Request History
            </Typography>
            <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1.5, maxHeight: 340, overflowY: 'auto', pr: 0.5 }}>
              {displayedHistory.length === 0 ? (
                <Typography sx={{ color: '#94A3B8', fontSize: '0.875rem' }}>No history recorded yet.</Typography>
              ) : (
                [...displayedHistory].reverse().map((entry, index) => {
                  const changes = getHistoryChanges(entry.changes)
                  const visibleChanges = Object.entries(changes)
                    .filter(([field]) => !HISTORY_HIDDEN_FIELDS.has(field))
                    .slice(0, 8)
                  return (
                    <Box key={`${entry.timestamp}-${index}`} sx={{ display: 'flex', gap: 1.5, p: 1.5, borderRadius: '12px', backgroundColor: '#F8FAFC', border: '1px solid #EEF2F7' }}>
                      <Avatar sx={{ width: 32, height: 32, backgroundColor: '#EDE9FE', color: '#7C3AED' }}>
                        <HistoryIcon sx={{ fontSize: '1rem' }} />
                      </Avatar>
                      <Box sx={{ flex: 1, minWidth: 0 }}>
                        <Typography sx={{ fontWeight: 800, color: '#1E1B4B', fontSize: '0.85rem' }}>
                          {historyActionLabel(entry.action)}
                        </Typography>
                        <Typography sx={{ color: '#64748B', fontSize: '0.78rem' }}>
                          {entry.user || 'System'} - {formatDateTime(entry.timestamp)}
                        </Typography>
                        {(visibleChanges.length > 0 || Array.isArray(changes.test_equipment) || Array.isArray(changes.parts)) && (
                          <Box sx={{ mt: 0.75, display: 'flex', flexDirection: 'column', gap: 0.4 }}>
                            {visibleChanges.map(([field, change]) => (
                              <Typography key={field} sx={{ color: '#475569', fontSize: '0.75rem' }}>
                                <strong>{HISTORY_FIELD_LABELS[field] || field.replace(/_/g, ' ')}:</strong> {renderHistoryChange(field, change)}
                              </Typography>
                            ))}
                            {renderTestEquipmentHistory(changes.test_equipment)}
                            {renderPartsHistory(changes.parts)}
                          </Box>
                        )}
                      </Box>
                    </Box>
                  )
                })
              )}
            </Box>
          </Card>

          {/* Timestamps */}
          <Card sx={{ p: 3 }}>
            <Typography sx={{ fontWeight: 700, color: '#1E1B4B', mb: 2, fontSize: '1rem' }}>
              Timeline
            </Typography>
            <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1.5 }}>
              {[
                { label: 'Created', value: sr.created_at, icon: <AccessTimeIcon /> },
                { label: 'Assigned', value: sr.assigned_at, icon: <PersonIcon /> },
                { label: 'Started', value: sr.started_at, icon: <BuildIcon /> },
                { label: 'Completed', value: sr.completed_at, icon: <CheckCircleIcon /> },
              ].map((item) => (
                <Box
                  key={item.label}
                  sx={{
                    display: 'flex', alignItems: 'center', gap: 1.5,
                    opacity: item.value ? 1 : 0.4,
                  }}
                >
                  <Box sx={{ color: '#7C3AED', '& svg': { fontSize: '1rem' } }}>
                    {item.icon}
                  </Box>
                  <Typography sx={{ fontWeight: 600, fontSize: '0.8rem', color: '#6B7280', minWidth: 80 }}>
                    {item.label}
                  </Typography>
                  <Typography sx={{ fontSize: '0.85rem', color: '#1E1B4B', fontWeight: 500 }}>
                    {formatDateTime(item.value)}
                  </Typography>
                </Box>
              ))}
            </Box>
          </Card>
        </Box>

        {/* Right Column — Actions */}
        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
          {(canLogWork || canAddWithoutTime) && (
            <Card sx={{ p: 3, border: '1px solid #D1FAE5' }}>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, mb: 2 }}>
                <Avatar sx={{ bgcolor: '#D1FAE5', color: '#047857' }}>
                  {addingWithoutTime ? <BuildIcon /> : <AccessTimeIcon />}
                </Avatar>
                <Box>
                  <Typography sx={{ fontWeight: 800, color: '#1E1B4B', fontSize: '1rem' }}>
                    {addingWithoutTime ? 'Add to Work Order' : 'Technician Work Session'}
                  </Typography>
                  <Typography sx={{ color: '#64748B', fontWeight: 700, fontSize: '0.82rem' }}>
                    {addingWithoutTime
                      ? 'Record a part, note or test equipment left out of a session. No hours are added, so labour billing is unchanged.'
                      : 'Enter start/end time or directly enter total working hours for the session.'}
                  </Typography>
                </Box>
              </Box>
              {canLogWork && (
                <Box sx={{ display: 'flex', borderRadius: '12px', border: '1px solid #A7F3D0', overflow: 'hidden', mb: 2, width: 'fit-content', maxWidth: '100%' }} role="group" aria-label="Kind of work order entry">
                  {([['session', 'Work session (with hours)'], ['addition', 'Add without hours']] as const).map(([mode, label]) => (
                    <Button
                      key={mode}
                      onClick={() => setWorkEntryMode(mode)}
                      aria-pressed={workEntryMode === mode}
                      sx={{
                        borderRadius: 0, px: 2, textTransform: 'none', fontWeight: 900,
                        bgcolor: workEntryMode === mode ? '#059669' : 'transparent',
                        color: workEntryMode === mode ? '#fff' : '#047857',
                        '&:hover': { bgcolor: workEntryMode === mode ? '#047857' : '#ECFDF5' },
                      }}
                    >
                      {label}
                    </Button>
                  ))}
                </Box>
              )}

              <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' }, gap: 1.5, mb: 2 }}>
                <Box sx={{ p: 1.5, borderRadius: '14px', bgcolor: '#F8FAFC', border: '1px solid #EEF2F7' }}>
                  <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                    <Typography sx={{ fontSize: '0.72rem', fontWeight: 900, color: '#64748B', textTransform: 'uppercase' }}>
                      Saved Total Time
                    </Typography>
                    {canCorrectHours && !editingTime && (
                      <IconButton
                        size="small"
                        aria-label="Correct total hours"
                        title="Correct total hours (with a reason)"
                        onClick={() => startHoursCorrection(timeSpentHours)}
                        sx={{ p: 0.25, color: '#94A3B8', '&:hover': { color: '#7C3AED' } }}
                      >
                        <EditIcon sx={{ fontSize: '0.85rem' }} />
                      </IconButton>
                    )}
                  </Box>
                  {editingTime ? hoursCorrectionEditor : (
                    <>
                      <Typography sx={{ fontWeight: 950, color: '#1E1B4B', fontSize: '1.25rem' }}>
                        {timeSpentHours.toFixed(2)} hrs
                      </Typography>
                      <Typography sx={{ color: '#94A3B8', fontSize: '0.72rem', fontWeight: 700 }}>
                        Completed work sessions
                      </Typography>
                    </>
                  )}
                </Box>
                <Box sx={{ p: 1.5, borderRadius: '14px', bgcolor: '#F0FDF4', border: '1px solid #EEF2F7' }}>
                  <Typography sx={{ fontSize: '0.72rem', fontWeight: 900, color: '#64748B', textTransform: 'uppercase' }}>
                    {addingWithoutTime ? 'Addition Without Time' : 'Manual Work Session'}
                  </Typography>
                  <Typography sx={{ fontWeight: 950, color: '#047857', fontSize: '1.25rem' }}>
                    {addingWithoutTime ? 'No hours added' : 'Start / End or Total Hours'}
                  </Typography>
                  <Typography sx={{ color: '#94A3B8', fontSize: '0.72rem', fontWeight: 700 }}>
                    {addingWithoutTime
                      ? sr.status === 'completed' ? 'Possible until the request is invoiced.' : 'Labour billing stays as logged.'
                      : 'Save one clean ledger entry per work session.'}
                  </Typography>
                </Box>
              </Box>

              <Box sx={{ p: 2, borderRadius: '16px', bgcolor: '#F8FAFC', border: '1px solid #E2E8F0', mb: 2 }}>
                <Typography sx={{ fontWeight: 900, color: '#1E1B4B', mb: 1 }}>
                  Billing Calculation
                </Typography>
                <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr 1fr', sm: 'repeat(5, 1fr)' }, gap: 1.25 }} data-billing-calculation>
                  <Box>
                    <Typography sx={{ fontSize: '0.7rem', fontWeight: 900, color: '#64748B', textTransform: 'uppercase' }}>
                      Asset Tier
                    </Typography>
                    <Typography sx={{ fontWeight: 900, color: '#1E1B4B' }}>
                      {sr.tier_name || 'Not assigned'}
                    </Typography>
                  </Box>
                  <Box>
                    <Typography sx={{ fontSize: '0.7rem', fontWeight: 900, color: '#64748B', textTransform: 'uppercase' }}>
                      Labor Rate
                    </Typography>
                    <Typography sx={{ fontWeight: 900, color: '#047857' }}>
                      ${tierLaborRate.toFixed(2)} / hr
                    </Typography>
                  </Box>
                  <Box>
                    <Typography sx={{ fontSize: '0.7rem', fontWeight: 900, color: '#64748B', textTransform: 'uppercase' }}>
                      Service Fee
                    </Typography>
                    <Typography sx={{ fontWeight: 950, color: '#1E1B4B' }} data-billing-service-fee>
                      ${tierServiceCallFee.toFixed(2)}
                    </Typography>
                    <Typography sx={{ fontSize: '0.68rem', fontWeight: 700, color: '#94A3B8' }}>Charged once</Typography>
                  </Box>
                  <Box>
                    <Typography sx={{ fontSize: '0.7rem', fontWeight: 900, color: '#64748B', textTransform: 'uppercase' }}>
                      Labor Cost
                    </Typography>
                    <Typography sx={{ fontWeight: 950, color: '#1E1B4B' }} data-billing-labor>
                      ${calculatedServiceCost.toFixed(2)}
                    </Typography>
                    <Typography sx={{ fontSize: '0.68rem', fontWeight: 700, color: '#94A3B8' }}>{timeSpentHours.toFixed(2)} hrs x ${tierLaborRate.toFixed(2)}</Typography>
                  </Box>
                  <Box>
                    <Typography sx={{ fontSize: '0.7rem', fontWeight: 900, color: '#64748B', textTransform: 'uppercase' }}>
                      Mileage
                    </Typography>
                    <Typography sx={{ fontWeight: 900, color: '#1E1B4B' }}>
                      {totalSessionMileage.toFixed(2)} mi
                    </Typography>
                    <Typography sx={{ fontSize: '0.68rem', fontWeight: 700, color: '#94A3B8' }}>x ${tierMileageRate.toFixed(2)} / mi</Typography>
                  </Box>
                </Box>
                {paidQuotations.length > 0 && (
                  <Box sx={{ mt: 1.5, pt: 1.5, borderTop: '1px solid #D1FAE5' }}>
                    <Typography sx={{ fontSize: '0.7rem', fontWeight: 950, color: '#047857', textTransform: 'uppercase', mb: 0.75 }}>
                      Paid separately — excluded from final service total
                    </Typography>
                    <Box sx={{ display: 'grid', gap: 0.7 }}>
                      {paidQuotations.map(quotation => (
                        <Box key={quotation.id} sx={{ display: 'flex', justifyContent: 'space-between', gap: 2, p: 1, borderRadius: '10px', bgcolor: '#ECFDF5', border: '1px solid #A7F3D0' }}>
                          <Box sx={{ minWidth: 0 }}>
                            <Typography sx={{ color: '#065F46', fontWeight: 900, fontSize: 13 }}>{quotation.quotation_number}</Typography>
                            <Typography noWrap title={quotation.description} sx={{ color: '#64748B', fontSize: 12 }}>{quotation.description}</Typography>
                          </Box>
                          <Typography sx={{ color: '#047857', fontWeight: 950, whiteSpace: 'nowrap' }}>
                            ${quotation.paidAmount.toFixed(2)} Paid
                          </Typography>
                        </Box>
                      ))}
                    </Box>
                  </Box>
                )}
              </Box>

              <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1.5 }}>
                {!addingWithoutTime && (<>
                <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr 140px' }, gap: 1.25 }}>
                  <TextField
                    label="Start Time"
                    type="datetime-local"
                    value={sessionStartTime}
                    onChange={(e) => setSessionStartTime(e.target.value)}
                    InputLabelProps={{ shrink: true }}
                  />
                  <TextField
                    label="End Time"
                    type="datetime-local"
                    value={sessionEndTime}
                    onChange={(e) => setSessionEndTime(e.target.value)}
                    InputLabelProps={{ shrink: true }}
                  />
                  <TextField
                    label="Break Time"
                    type="number"
                    value={sessionBreakMinutes}
                    onChange={(e) => setSessionBreakMinutes(e.target.value)}
                    inputProps={{ min: 0, step: 1 }}
                    helperText="minutes"
                  />
                </Box>
                <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' }, gap: 1.25 }}>
                  <TextField
                    label="Total Working Hours"
                    type="number"
                    value={sessionTotalWorkHours}
                    onChange={(e) => setSessionTotalWorkHours(e.target.value)}
                    inputProps={{ min: 0, step: 0.01 }}
                    helperText="Optional. If entered, this total is used for billing instead of calculating from start/end time."
                  />
                  <TextField
                    label="Total Mileage"
                    type="number"
                    value={sessionTotalMileage}
                    onChange={(e) => setSessionTotalMileage(e.target.value)}
                    inputProps={{ min: 0, step: 0.01 }}
                    helperText="Optional. Saved with this session and used for mileage-based travel billing."
                  />
                </Box>
                </>)}
                <TextField
                  label={addingWithoutTime ? 'Diagnosis (optional)' : 'Diagnosis'}
                  required={!addingWithoutTime}
                  multiline
                  minRows={2}
                  fullWidth
                  value={sessionDiagnosis}
                  onChange={(e) => setSessionDiagnosis(e.target.value)}
                  placeholder="What was diagnosed during this session?"
                />
                <TextField
                  label={addingWithoutTime ? 'Work Done (optional)' : 'Work Done'}
                  required={!addingWithoutTime}
                  multiline
                  minRows={2}
                  fullWidth
                  value={sessionWorkDone}
                  onChange={(e) => setSessionWorkDone(e.target.value)}
                  placeholder="What work was completed during this session?"
                />
                <TextField
                  label="Additional Notes"
                  multiline
                  minRows={2}
                  fullWidth
                  value={sessionNotes}
                  onChange={(e) => setSessionNotes(e.target.value)}
                  placeholder="Parts used, follow-up needed, customer notes, etc."
                />
                <Autocomplete
                  multiple
                  disableCloseOnSelect
                  options={testEquipmentOptions}
                  value={selectedTestEquipment}
                  onChange={(_, value) => setSelectedTestEquipment(value)}
                  inputValue={testEquipmentInput}
                  onInputChange={(event, value, reason) => {
                    // Picking keeps the search, so several matches can be ticked in a row; leaving the box clears it.
                    if (reason === 'reset' && event?.type !== 'blur') return
                    setTestEquipmentInput(value)
                  }}
                  // Every word typed, in any order, on any field shown: name, maker, model, serial, asset, description.
                  filterOptions={(options, state) => options.filter(option => matchesEveryWord(
                    [option.tem, option.mrf, option.model, option.serial_number, option.asset, option.description],
                    state.inputValue,
                  ))}
                  loading={testEquipmentSearchQ.isFetching}
                  loadingText="Searching test equipment..."
                  noOptionsText={testEquipmentInput.trim() ? 'No active test equipment matches this search' : 'No active test equipment available'}
                  getOptionLabel={(option) => `${option.tem}${option.serial_number ? ` - ${option.serial_number}` : ''}`}
                  isOptionEqualToValue={(option, value) => option.id === value.id}
                  renderOption={(props, option, { selected }) => {
                    // Keyed by id: two units with the same name are still two rows.
                    const { key: _labelKey, ...optionProps } = props as typeof props & { key?: string }
                    return (
                      <Box component="li" key={option.id} {...optionProps} sx={{ display: 'flex', alignItems: 'center', gap: 1.5 }}>
                        <Checkbox size="small" checked={selected} sx={{ p: 0.25, mr: 0.25 }} />
                        <Avatar src={resolveUploadUrl(option.image_url)} variant="rounded" sx={{ width: 34, height: 34, bgcolor: '#F5F3FF', color: '#7C3AED' }}>
                          <AssessmentIcon fontSize="small" />
                        </Avatar>
                        <Box sx={{ minWidth: 0 }}>
                          <Typography sx={{ fontWeight: 800 }}>{option.tem}</Typography>
                          <Typography variant="caption" sx={{ color: '#6B7280' }}>
                            {[option.mrf, option.model, option.serial_number, option.asset].filter(Boolean).join(' / ') || 'No details'}
                          </Typography>
                        </Box>
                      </Box>
                    )
                  }}
                  renderInput={(params) => (
                    <TextField
                      {...params}
                      label="Test Equipment Used"
                      placeholder={selectedTestEquipment.length ? 'Search to add more' : 'Search by name, maker, model or serial'}
                    />
                  )}
                />
                <Autocomplete
                  multiple
                  disableCloseOnSelect
                  options={servicePartOptions}
                  value={selectedServicePartValues}
                  loading={partSearchPending || servicePartsQ.isFetching}
                  loadingText="Searching parts..."
                  // The server has searched already. Until it answers for what is typed now,
                  // nothing is listed, so an earlier search's results are never offered as this one's.
                  filterOptions={(options) => (partSearchPending
                    ? []
                    : options.filter(option => partResultIds.has(option.id) || matchesEveryWord(
                      [option.part_number, option.description, option.make, option.model, option.serial_number, option.batch_number],
                      partSearch,
                    )))}
                  inputValue={partSearchInput}
                  onInputChange={(event, value, reason) => {
                    // Picking keeps the search, so several matches can be ticked in a row; leaving the box clears it.
                    if (reason === 'reset' && event?.type !== 'blur') return
                    setPartSearchInput(value)
                  }}
                  // The picked parts are listed below with their quantities, not repeated as chips here;
                  // so Backspace in an empty box must not silently drop the last one.
                  renderTags={() => null}
                  onKeyDown={(event) => {
                    if (event.key === 'Backspace' && !partSearchInput) {
                      (event as typeof event & { defaultMuiPrevented?: boolean }).defaultMuiPrevented = true
                    }
                  }}
                  onChange={(_, value) => {
                    setSelectedServiceParts(value)
                    setPartQuantities((previous) => {
                      const next: Record<number, string> = {}
                      value.forEach((part) => { next[part.id] = previous[part.id] || '1' })
                      return next
                    })
                  }}
                  getOptionLabel={(option) => [option.part_number, option.description].filter(Boolean).join(' - ')}
                  isOptionEqualToValue={(option, value) => option.id === value.id}
                  noOptionsText={partSearch ? 'No in-stock parts match this search' : 'No in-stock parts available'}
                  renderOption={(props, option, { selected }) => {
                    // Keyed by id: the same part number and description in two places are still two rows.
                    const { key: _labelKey, ...optionProps } = props as typeof props & { key?: string }
                    return (
                      <Box component="li" key={option.id} {...optionProps} sx={{ display: 'flex', alignItems: 'center', gap: 1.5 }}>
                        <Checkbox size="small" checked={selected} sx={{ p: 0.25, mr: 0.25 }} />
                        <Avatar src={resolveUploadUrl(option.default_picture_url)} variant="rounded" sx={{ width: 36, height: 36, bgcolor: '#ECFDF5', color: '#059669' }}>
                          <BuildIcon fontSize="small" />
                        </Avatar>
                        <Box sx={{ minWidth: 0, flex: 1 }}>
                          <Typography sx={{ fontWeight: 900 }}>{[option.part_number, option.description].filter(Boolean).join(' - ')}</Typography>
                          <Typography variant="caption" sx={{ color: '#6B7280' }}>
                            {[option.make, option.model, option.serial_number].filter(Boolean).join(' / ') || option.part_type} · {option.quantity_on_hand} in stock
                          </Typography>
                        </Box>
                      </Box>
                    )
                  }}
                  renderInput={(params) => (
                    <TextField
                      {...params}
                      label="Parts Used"
                      placeholder={selectedServicePartValues.length
                        ? 'Search to add more parts'
                        : 'Search by part number, description, make, model or serial'}
                      helperText={[
                        partsShownOfTotal,
                        addingWithoutTime
                          ? 'Stock is deducted only when this addition is saved. Parts are billed only through a quotation.'
                          : 'Stock is deducted only when this work session is successfully saved.',
                      ].filter(Boolean).join(' ')}
                    />
                  )}
                />
                {selectedServicePartValues.length > 0 && (
                  <Box sx={{ display: 'grid', gap: 1 }}>
                    {selectedServicePartValues.map((part) => (
                      <Card
                        key={part.id}
                        variant="outlined"
                        sx={{ p: 1.25, display: 'grid', gridTemplateColumns: { xs: '1fr auto', sm: 'minmax(0, 1fr) 140px auto' }, gap: 1.25, alignItems: 'center', borderRadius: '14px', borderColor: '#BBF7D0', bgcolor: '#F8FFFB' }}
                      >
                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.25, minWidth: 0 }}>
                          <Avatar src={resolveUploadUrl(part.default_picture_url)} variant="rounded" sx={{ width: 42, height: 42, bgcolor: '#DCFCE7', color: '#059669' }}>
                            <BuildIcon fontSize="small" />
                          </Avatar>
                          <Box sx={{ minWidth: 0 }}>
                            <Typography noWrap sx={{ color: '#1E1B4B', fontWeight: 900 }}>{part.part_number}</Typography>
                            <Typography noWrap sx={{ color: '#64748B', fontSize: 12 }}>{part.description}</Typography>
                            <Typography sx={{ color: part.quantity_on_hand <= part.reorder_level ? '#DC2626' : '#059669', fontSize: 11, fontWeight: 900 }}>
                              {part.quantity_on_hand} available
                            </Typography>
                          </Box>
                        </Box>
                        {(() => {
                          // A whole number typed as text: a number box changes its value when the
                          // page is scrolled over it, and takes 1.5 or "e" without saying why it is refused.
                          const quantity = partQuantities[part.id] ?? '1'
                          const problem = quantityProblem(quantity, part.quantity_on_hand)
                          return (
                            <TextField
                              size="small"
                              label="Quantity used"
                              value={quantity}
                              onChange={(event) => setPartQuantities((previous) => ({ ...previous, [part.id]: wholeQuantityInput(event.target.value) }))}
                              onFocus={(event) => event.target.select()}
                              inputProps={{ inputMode: 'numeric', pattern: '[0-9]*', 'aria-label': `Quantity of ${part.part_number} used` }}
                              error={Boolean(problem)}
                              helperText={problem || `of ${part.quantity_on_hand} available`}
                              sx={{ gridColumn: { xs: '1 / -1', sm: 'auto' } }}
                            />
                          )
                        })()}
                        <IconButton
                          aria-label={`Remove ${part.part_number}`}
                          onClick={() => {
                            setSelectedServiceParts((previous) => previous.filter((item) => item.id !== part.id))
                            setPartQuantities((previous) => {
                              const next = { ...previous }
                              delete next[part.id]
                              return next
                            })
                          }}
                          sx={{ color: '#DC2626' }}
                        >
                          <DeleteOutlineIcon />
                        </IconButton>
                      </Card>
                    ))}
                  </Box>
                )}
                {/* With a work session or an addition; a completed request has no status left to change. */}
                {canLogWork && (
                <FormControl fullWidth>
                  <InputLabel>Service Status</InputLabel>
                  <Select
                    value={serviceWorkflowStatus}
                    label="Service Status"
                    onChange={(e) => setServiceWorkflowStatus(e.target.value as SRStatus)}
                  >
                    {SERVICE_WORKFLOW_STATUS_OPTIONS.map((option) => (
                      <MenuItem key={option.value} value={option.value}>
                        {option.label}
                      </MenuItem>
                    ))}
                  </Select>
                </FormControl>
                )}
                {/* Closing with no hours is allowed here; say what it means for the bill. */}
                {canLogWork && addingWithoutTime && serviceWorkflowStatus === 'completed' && timeSpentHours <= 0 && (
                  <Typography sx={{ color: '#B45309', fontWeight: 700, fontSize: '0.82rem' }}>
                    {tierServiceCallFee > 0
                      ? `This closes the request with no hours logged, so only the $${tierServiceCallFee.toFixed(2)} Service Fee is billed. An administrator can correct the hours until it is invoiced.`
                      : 'This closes the request with no hours logged, so no labour is billed. An administrator can correct the hours until it is invoiced.'}
                  </Typography>
                )}
                {addingWithoutTime ? (
                  <Button
                    variant="contained"
                    startIcon={additionMutation.isPending ? <CircularProgress size={18} sx={{ color: '#fff' }} /> : <CheckCircleIcon />}
                    onClick={handleAddToWorkOrder}
                    disabled={additionMutation.isPending}
                    sx={{ alignSelf: 'flex-start', borderRadius: '12px', fontWeight: 900, bgcolor: '#059669', '&:hover': { bgcolor: '#047857' } }}
                  >
                    Add to Work Order
                  </Button>
                ) : (
                <Button
                  variant="contained"
                  startIcon={workSessionMutation.isPending ? <CircularProgress size={18} sx={{ color: '#fff' }} /> : <CheckCircleIcon />}
                  onClick={handleUpdateWorkOrder}
                  disabled={workSessionMutation.isPending}
                  sx={{ alignSelf: 'flex-start', borderRadius: '12px', fontWeight: 900, bgcolor: '#059669', '&:hover': { bgcolor: '#047857' } }}
                >
                  Update Work Order
                </Button>
                )}
              </Box>
            </Card>
          )}

          {/* Status Actions */}
          {!isTerminal && canManageOperationalStatus && (
            <Card sx={{ p: 3 }}>
              <Typography sx={{ fontWeight: 700, color: '#1E1B4B', mb: 2, fontSize: '1rem' }}>
                Work Order Actions
              </Typography>

              {/* Assign Technician (for new → assigned) */}
              {sr.status === 'new' && (
                <SearchableSelect<number>
                  label="Assign Technician"
                  value={technicianId}
                  options={technicians.map(technician => ({
                    value: technician.id,
                    label: technician.full_name,
                    secondary: technician.email,
                    keywords: `${technician.role || ''} ${technician.phone || ''}`,
                  }))}
                  onChange={value => setTechnicianId(value ? Number(value) : '')}
                  noOptionsText="No matching technicians"
                  sx={{ mb: 2 }}
                />
              )}

              {sr.status !== 'new' && !canLogWork && (
                <FormControl fullWidth sx={{ mb: 2 }}>
                  <InputLabel>Service Status</InputLabel>
                  <Select
                    value={serviceWorkflowStatus}
                    label="Service Status"
                    onChange={(e) => setServiceWorkflowStatus(e.target.value as SRStatus)}
                  >
                    {SERVICE_WORKFLOW_STATUS_OPTIONS.map((option) => (
                      <MenuItem key={option.value} value={option.value}>
                        {option.label}
                      </MenuItem>
                    ))}
                  </Select>
                </FormControl>
              )}

              {sr.status !== 'new' && !canLogWork && (
                <Box sx={{ p: 2, borderRadius: '16px', bgcolor: '#F8FAFC', border: '1px solid #E2E8F0', mb: 2 }}>
                  <Typography sx={{ fontWeight: 900, color: '#1E1B4B' }}>
                    Service workflow
                  </Typography>
                  <Typography sx={{ color: '#64748B', fontSize: '0.84rem', fontWeight: 700, mt: 0.5 }}>
                    Update the request to waiting on parts, service in progress, approval, depot repair, vendor repair, or completed. Completion requires at least one saved work session.
                  </Typography>
                </Box>
              )}

              <Box sx={{ display: 'flex', gap: 1.5, flexWrap: 'wrap' }}>
                {sr.status === 'new' && nextStatus && (
                  <Button
                    variant="contained"
                    onClick={handleAdvanceStatus}
                    disabled={updateMutation.isPending}
                    endIcon={updateMutation.isPending ? <CircularProgress size={18} sx={{ color: '#fff' }} /> : undefined}
                    sx={{
                      flex: 1, minWidth: 150,
                      background: 'linear-gradient(135deg, #7C3AED 0%, #F472B6 100%)',
                      boxShadow: '0 8px 24px rgba(124,58,237,0.25)',
                      borderRadius: '12px', fontWeight: 800,
                      '&:hover': {
                        background: 'linear-gradient(135deg, #6D28D9 0%, #EC4899 100%)',
                      },
                    }}
                  >
                    Assign
                  </Button>
                )}
                {sr.status !== 'new' && !canLogWork && (
                  <Button
                    variant="contained"
                    onClick={handleStatusOnlyWorkOrderUpdate}
                    disabled={updateMutation.isPending || serviceWorkflowStatus === sr.status}
                    startIcon={updateMutation.isPending ? <CircularProgress size={18} sx={{ color: '#fff' }} /> : <CheckCircleIcon />}
                    sx={{
                      flex: 1, minWidth: 180,
                      background: 'linear-gradient(135deg, #7C3AED 0%, #F472B6 100%)',
                      boxShadow: '0 8px 24px rgba(124,58,237,0.25)',
                      borderRadius: '12px', fontWeight: 800,
                      '&:hover': {
                        background: 'linear-gradient(135deg, #6D28D9 0%, #EC4899 100%)',
                      },
                    }}
                  >
                    Update Work Order
                  </Button>
                )}
                {sr.status !== 'new' && (
                  <>
                    <Button
                      variant="outlined"
                      startIcon={<AssignmentIndIcon />}
                      onClick={() => {
                        setTechnicianId(sr.assigned_technician_id || '')
                        setChangeTechOpen(true)
                      }}
                      sx={{ borderRadius: '12px', fontWeight: 600, borderColor: '#7C3AED', color: '#7C3AED' }}
                    >
                      Change Technician
                    </Button>
                    <Button
                      variant="outlined"
                      startIcon={<CreditCardIcon />}
                      onClick={() => handleUpdateFlag({ cc_auth_requested: true })}
                      disabled={updateMutation.isPending || sr.cc_auth_requested}
                      sx={{ borderRadius: '12px', fontWeight: 600, borderColor: '#3B82F6', color: '#3B82F6' }}
                    >
                      {sr.cc_auth_requested ? 'CC Auth Requested' : 'Request CC Auth'}
                    </Button>
                  </>
                )}
                <Button
                  variant="outlined"
                  onClick={() => setCancelOpen(true)}
                  startIcon={<CancelIcon />}
                  sx={{
                    borderColor: '#FCA5A5', color: '#EF4444', minWidth: 120,
                    borderRadius: '12px', fontWeight: 600,
                    '&:hover': { backgroundColor: '#FEF2F2', borderColor: '#EF4444' },
                  }}
                >
                  Cancel
                </Button>
              </Box>
            </Card>
          )}

          {!isTerminal && isFacilityCustomerView && (
            <Card sx={{ p: 3, border: '1px solid #DDD6FE', background: 'linear-gradient(145deg, #FFFFFF 0%, #FAF8FF 100%)' }}>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, mb: 2 }}>
                <Avatar sx={{ bgcolor: '#EDE9FE', color: '#7C3AED' }}>
                  <HistoryIcon />
                </Avatar>
                <Box>
                  <Typography sx={{ fontWeight: 850, color: '#1E1B4B', fontSize: '1rem' }}>
                    Request Progress
                  </Typography>
                  <Typography sx={{ color: '#64748B', fontWeight: 650, fontSize: '0.82rem' }}>
                    Track the service team without changing operational work-order data.
                  </Typography>
                </Box>
              </Box>
              <Box sx={{ p: 2, borderRadius: '14px', bgcolor: sColor.bg, border: `1px solid ${sColor.color}22` }}>
                <Typography sx={{ fontSize: '0.72rem', fontWeight: 900, color: sColor.color, textTransform: 'uppercase' }}>
                  Current Status
                </Typography>
                <Typography sx={{ mt: 0.35, fontWeight: 900, color: '#1E1B4B' }}>
                  {STATUS_LABELS[sr.status] || sr.status.replace(/_/g, ' ')}
                </Typography>
                <Typography sx={{ mt: 0.75, color: '#64748B', fontSize: '0.82rem', lineHeight: 1.6 }}>
                  Assignment, technician work sessions, service status, and invoice preparation are managed by the service team. Quotations requiring your action remain available below.
                </Typography>
              </Box>
              {canCustomerCancelRequest && (
                <Button
                  variant="outlined"
                  color="error"
                  startIcon={<CancelIcon />}
                  onClick={() => setCancelOpen(true)}
                  sx={{ mt: 2, borderRadius: '12px', fontWeight: 750 }}
                >
                  Cancel Submitted Request
                </Button>
              )}
            </Card>
          )}

          {/* Resolution Info (if completed) */}
          {sr.status === 'completed' && (
            <Card sx={{ p: 3, border: '1px solid #D1FAE5' }}>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 2 }}>
                <CheckCircleIcon sx={{ color: '#10B981' }} />
                <Typography sx={{ fontWeight: 700, color: '#047857', fontSize: '1rem' }}>
                  Resolved
                </Typography>
              </Box>
              {sr.resolution_description && (
                <Typography sx={{ color: '#374151', fontSize: '0.9rem', mb: 2, lineHeight: 1.7 }}>
                  {sr.resolution_description}
                </Typography>
              )}
              <Box sx={{ display: 'flex', gap: 3 }}>
                {sr.time_spent_hours != null && (
                  <Box>
                    <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                      <Typography sx={{ fontSize: '0.7rem', fontWeight: 600, color: '#9CA3AF', textTransform: 'uppercase' }}>
                        Time Spent
                      </Typography>
                      {canCorrectHours && !editingTime && !hoursCorrectedInWorkCard && (
                        <IconButton
                          size="small"
                          aria-label="Correct total hours"
                          title="Correct total hours (with a reason)"
                          onClick={() => startHoursCorrection(Number(sr.time_spent_hours || 0))}
                          sx={{ p: 0.25, color: '#9CA3AF', '&:hover': { color: '#7C3AED' } }}
                        >
                          <EditIcon sx={{ fontSize: '0.78rem' }} />
                        </IconButton>
                      )}
                    </Box>
                    {editingTime && !hoursCorrectedInWorkCard ? hoursCorrectionEditor : (
                      <Typography sx={{ fontWeight: 700, color: '#1E1B4B' }}>
                        {sr.time_spent_hours} hrs
                      </Typography>
                    )}
                  </Box>
                )}
                {(resolvedInvoice && !sr.invoice_needs_revision ? Boolean(invoiceLabourLine) : Boolean(sr.total_cost)) && (
                  <Box data-total-cost>
                    <Typography sx={{ fontSize: '0.7rem', fontWeight: 600, color: '#9CA3AF', textTransform: 'uppercase' }}>
                      Total Cost
                    </Typography>
                    <Typography sx={{ fontWeight: 700, color: '#1E1B4B' }}>
                      ${Number(displayedLabourCost).toFixed(2)}
                    </Typography>
                  </Box>
                )}
                {paidQuotations.length > 0 && (
                  <Box sx={{ minWidth: 220 }}>
                    <Typography sx={{ fontSize: '0.7rem', fontWeight: 700, color: '#047857', textTransform: 'uppercase' }}>
                      Paid Quotations · Separate
                    </Typography>
                    <Typography sx={{ fontWeight: 900, color: '#047857' }}>
                      ${paidQuotations.reduce((sum, quotation) => sum + quotation.paidAmount, 0).toFixed(2)}
                    </Typography>
                    <Typography sx={{ color: '#64748B', fontSize: 11 }}>
                      {paidQuotations.map(quotation => quotation.quotation_number).join(', ')} · not included in service total
                    </Typography>
                  </Box>
                )}
              </Box>
            </Card>
          )}

          {/* Billing & Reporting Actions (if completed — admin/superadmin only) */}
          {sr.status === 'completed' && canManageServiceBilling && (
            <Card sx={{ p: 3 }}>
              <Box sx={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 1, mb: 2.5 }}>
                <Typography sx={{ fontWeight: 800, color: '#1E1B4B', fontSize: '1rem' }}>
                  Billing & Reports Actions
                </Typography>
                {resolvedInvoice && !sr.invoice_deleted && (
                  <Box sx={{ display: 'inline-flex', alignItems: 'center', gap: 0.85, pl: 1.25, pr: 1.4, py: 0.5, borderRadius: '999px', border: '1px solid #E2E8F0', backgroundColor: '#F8FAFC' }}>
                    <ReceiptLongIcon sx={{ fontSize: '0.95rem', color: '#64748B' }} />
                    <Typography sx={{ fontSize: '0.72rem', fontWeight: 800, color: '#475569', fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace' }}>{resolvedInvoice.invoice_number}</Typography>
                    <Box sx={{ width: 6, height: 6, borderRadius: '50%', ml: 0.25, backgroundColor: sr.billing_status === 'approved' ? '#059669' : sr.billing_status === 'not_approved' ? '#DC2626' : '#F59E0B' }} />
                    <Typography sx={{ fontSize: '0.66rem', fontWeight: 800, color: '#64748B', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
                      {sr.billing_status === 'approved' ? 'Approved' : sr.billing_status === 'not_approved' ? 'Not approved' : 'Pending'}
                    </Typography>
                  </Box>
                )}
              </Box>

              {/* Primary invoice action */}
              {revisingInvoice && resolvedInvoice ? (
                <Button
                  fullWidth variant="contained" startIcon={<ReceiptLongIcon />} onClick={openInvoiceDialog}
                  data-update-invoice
                  disabled={invoiceMutation.isPending}
                  sx={{ borderRadius: '14px', fontWeight: 800, textTransform: 'none', py: 1.25, background: 'linear-gradient(135deg, #D97706 0%, #F59E0B 100%)' }}
                >
                  Update Invoice ({resolvedInvoice.invoice_number})
                </Button>
              ) : resolvedInvoice && !sr.invoice_deleted ? (
                <Button
                  fullWidth variant="contained" startIcon={<EditIcon />} onClick={openEditInvoice}
                  sx={{ borderRadius: '14px', fontWeight: 800, textTransform: 'none', py: 1.25, boxShadow: '0 12px 26px -14px rgba(124,58,237,0.65)', background: 'linear-gradient(135deg, #7C3AED 0%, #9A55B0 100%)', '&:hover': { background: 'linear-gradient(135deg, #6D28D9 0%, #8A46C2 100%)', boxShadow: '0 14px 30px -14px rgba(124,58,237,0.75)' } }}
                >
                  Edit Invoice ({resolvedInvoice.invoice_number})
                </Button>
              ) : (
                <Button
                  fullWidth variant="contained" startIcon={<ReceiptLongIcon />} onClick={openInvoiceDialog}
                  disabled={invoiceMutation.isPending}
                  sx={{ borderRadius: '14px', fontWeight: 800, textTransform: 'none', py: 1.25, boxShadow: '0 12px 26px -14px rgba(124,58,237,0.65)', background: 'linear-gradient(135deg, #7C3AED 0%, #9A55B0 100%)', '&:hover': { background: 'linear-gradient(135deg, #6D28D9 0%, #8A46C2 100%)' } }}
                >
                  Generate Invoice
                </Button>
              )}

              {/* Billing approval — decision pair */}
              <Typography sx={{ mt: 2.5, mb: 1, fontSize: '0.7rem', fontWeight: 800, letterSpacing: '0.06em', textTransform: 'uppercase', color: '#94A3B8' }}>Billing approval</Typography>
              <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' }, gap: 1.25 }}>
                <Button
                  fullWidth variant={sr.billing_status === 'approved' ? 'contained' : 'outlined'}
                  startIcon={sr.billing_status === 'approved' ? <CheckCircleIcon /> : <ThumbUpIcon />}
                  onClick={() => handleUpdateFlag({ billing_status: 'approved' })}
                  disabled={updateMutation.isPending || sr.billing_status === 'approved' || !resolvedInvoice}
                  sx={sr.billing_status === 'approved'
                    ? { borderRadius: '14px', fontWeight: 800, textTransform: 'none', py: 1.1, boxShadow: 'none', backgroundColor: '#059669', color: '#fff', '&.Mui-disabled': { backgroundColor: '#059669', color: '#fff', opacity: 0.92 } }
                    : { borderRadius: '14px', fontWeight: 700, textTransform: 'none', py: 1.1, color: '#047857', borderColor: '#A7F3D0', backgroundColor: '#F0FDF4', '&:hover': { borderColor: '#059669', backgroundColor: '#DCFCE7' } }}
                >
                  {sr.billing_status === 'approved'
                    ? 'Approved for Billing'
                    : resolvedInvoice
                      ? 'Approve for Billing'
                      : 'Generate Invoice First'}
                </Button>
                <Button
                  fullWidth variant={sr.billing_status === 'not_approved' ? 'contained' : 'outlined'}
                  startIcon={<ThumbDownIcon />}
                  onClick={() => handleUpdateFlag({ billing_status: 'not_approved' })}
                  disabled={updateMutation.isPending || sr.billing_status === 'not_approved'}
                  sx={sr.billing_status === 'not_approved'
                    ? { borderRadius: '14px', fontWeight: 800, textTransform: 'none', py: 1.1, boxShadow: 'none', backgroundColor: '#FEE2E2', color: '#B91C1C', '&.Mui-disabled': { backgroundColor: '#FEE2E2', color: '#B91C1C', opacity: 0.95 } }
                    : { borderRadius: '14px', fontWeight: 700, textTransform: 'none', py: 1.1, color: '#64748B', borderColor: '#E2E8F0', backgroundColor: '#fff', '&:hover': { borderColor: '#FCA5A5', backgroundColor: '#FEF2F2', color: '#DC2626' } }}
                >
                  {sr.billing_status === 'not_approved' ? 'Not Approved' : 'Not Approved for Billing'}
                </Button>
              </Box>

              {/* Reports & payment */}
              <Typography sx={{ mt: 2.5, mb: 1, fontSize: '0.7rem', fontWeight: 800, letterSpacing: '0.06em', textTransform: 'uppercase', color: '#94A3B8' }}>Reports & payment</Typography>
              <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' }, gap: 1.25 }}>
                <Button
                  fullWidth variant="outlined" startIcon={<AssessmentIcon />}
                  onClick={() => navigate(`/reports?serviceRequest=${sr.id}`)}
                  sx={{ borderRadius: '14px', fontWeight: 700, textTransform: 'none', py: 1.1, color: '#475569', borderColor: '#E2E8F0', backgroundColor: '#fff', '&:hover': { borderColor: '#CBD5E1', backgroundColor: '#F8FAFC' } }}
                >
                  View Report
                </Button>
                <Button
                  fullWidth variant="outlined" startIcon={<CreditCardIcon />}
                  onClick={() => handleUpdateFlag({ cc_auth_requested: true })}
                  disabled={updateMutation.isPending || sr.cc_auth_requested}
                  sx={sr.cc_auth_requested
                    ? { borderRadius: '14px', fontWeight: 700, textTransform: 'none', py: 1.1, color: '#047857', borderColor: '#A7F3D0', backgroundColor: '#F0FDF4', '&.Mui-disabled': { color: '#047857', borderColor: '#A7F3D0', opacity: 0.95 } }
                    : { borderRadius: '14px', fontWeight: 700, textTransform: 'none', py: 1.1, color: '#475569', borderColor: '#E2E8F0', backgroundColor: '#fff', '&:hover': { borderColor: '#CBD5E1', backgroundColor: '#F8FAFC' } }}
                >
                  {sr.cc_auth_requested ? 'CC Auth Requested' : 'Request CC Auth'}
                </Button>
              </Box>

              {/* Danger zone */}
              <Box sx={{ mt: 2.5, pt: 2, borderTop: '1px solid #F1F5F9', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 1.5, flexWrap: 'wrap' }}>
                <Box sx={{ minWidth: 0 }}>
                  <Typography sx={{ fontSize: '0.82rem', fontWeight: 800, color: '#334155' }}>Delete this invoice</Typography>
                  <Typography sx={{ fontSize: '0.72rem', color: '#94A3B8' }}>Removes the invoice from billing — this can't be undone.</Typography>
                </Box>
                <Button
                  variant="outlined" startIcon={<DeleteOutlineIcon />}
                  onClick={() => handleUpdateFlag({ invoice_deleted: true })}
                  disabled={updateMutation.isPending || sr.invoice_deleted}
                  sx={{ borderRadius: '12px', fontWeight: 700, textTransform: 'none', py: 0.9, color: '#DC2626', borderColor: '#FECACA', backgroundColor: '#fff', '&:hover': { borderColor: '#EF4444', backgroundColor: '#FEF2F2' } }}
                >
                  {sr.invoice_deleted ? 'Invoice Deleted' : 'Delete Invoice'}
                </Button>
              </Box>
            </Card>
          )}

          {sr.status === 'completed' && isFacilityCustomerView && (
            <Card sx={{ p: 3, border: '1px solid #D1FAE5', background: 'linear-gradient(145deg, #FFFFFF 0%, #F7FFFB 100%)' }}>
              <Typography sx={{ fontWeight: 800, color: '#1E1B4B', mb: 0.75, fontSize: '1rem' }}>
                Service Documents
              </Typography>
              <Typography sx={{ color: '#64748B', fontSize: '0.84rem', lineHeight: 1.6, mb: 2 }}>
                The service work is complete. View the documents available to your account without changing operational or invoice records.
              </Typography>
              <Box sx={{ display: 'flex', gap: 1.25, flexWrap: 'wrap' }}>
                {canViewServiceReports && (
                  <Button
                    variant="outlined"
                    startIcon={<AssessmentIcon />}
                    onClick={() => navigate(`/reports?serviceRequest=${sr.id}`)}
                    sx={{ borderRadius: '12px', fontWeight: 700 }}
                  >
                    View Service Report
                  </Button>
                )}
                {resolvedInvoice && canViewServiceBilling && (
                  <Button
                    variant="contained"
                    startIcon={<ReceiptLongIcon />}
                    onClick={() => navigate(`/billing?search=${encodeURIComponent(resolvedInvoice.invoice_number)}`)}
                    sx={{ borderRadius: '12px', fontWeight: 800, background: 'linear-gradient(135deg, #7C3AED 0%, #EC4899 100%)' }}
                  >
                    View Invoice in Billing
                  </Button>
                )}
                {!resolvedInvoice && (
                  <Chip label="Invoice preparation pending" sx={{ bgcolor: '#F1F5F9', color: '#475569', fontWeight: 750 }} />
                )}
              </Box>
            </Card>
          )}

          {/* Cancelled info */}
          {sr.status === 'cancelled' && (
            <Card sx={{ p: 3, border: '1px solid #E5E7EB' }}>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                <CancelIcon sx={{ color: '#9CA3AF' }} />
                <Typography sx={{ fontWeight: 700, color: '#6B7280', fontSize: '1rem' }}>
                  This request has been cancelled
                </Typography>
              </Box>
            </Card>
          )}

          {false && !isTerminal && sr?.status !== 'new' && (
            <Card sx={{ p: 3 }}>
              <Typography sx={{ fontWeight: 700, color: '#1E1B4B', mb: 2, fontSize: '1rem' }}>
                Change Technician
              </Typography>
              <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
                <FormControl fullWidth>
                  <InputLabel>Reassign Technician</InputLabel>
                  <Select
                    value={technicianId || sr?.assigned_technician_id || ''}
                    label="Reassign Technician"
                    onChange={(e) => setTechnicianId(e.target.value as number)}
                  >
                    {technicians.map((u) => (
                      <MenuItem key={u.id} value={u.id}>
                        {u.full_name} — {u.email}
                      </MenuItem>
                    ))}
                  </Select>
                </FormControl>
                <Box sx={{ p: 1.5, borderRadius: '12px', bgcolor: '#F8FAFC', border: '1px solid #EEF2F7' }}>
                  <Typography sx={{ fontSize: '0.75rem', fontWeight: 900, color: '#64748B', textTransform: 'uppercase' }}>
                    Calculated Service Time
                  </Typography>
                  <Typography sx={{ fontWeight: 900, color: '#1E1B4B' }}>
                    {Number(sr?.time_spent_hours || 0).toFixed(2)} hrs
                  </Typography>
                </Box>
                <Button
                  variant="outlined"
                  onClick={handleChangeTechnician}
                  disabled={updateMutation.isPending}
                  sx={{
                    borderColor: '#7C3AED', color: '#7C3AED',
                    borderRadius: '12px', fontWeight: 700,
                    '&:hover': { backgroundColor: '#F5F3FF' },
                  }}
                >
                  {updateMutation.isPending ? <CircularProgress size={20} /> : 'Save Technician'}
                </Button>
              </Box>
            </Card>
          )}

          {/* Quotation Panel */}
          <QuotationPanel
            serviceRequestId={sr.id}
            quotations={sr.quotations || []}
            isCompleted={sr.status === 'completed'}
            isCancelled={sr.status === 'cancelled'}
            canEdit={canCreateQuotation}
            queryKey={['service-request', id]}
            taxRate={sr.service_tax_rate}
          />
        </Box>
      </Box>

      <Dialog
        open={changeTechOpen}
        onClose={() => setChangeTechOpen(false)}
        maxWidth="sm"
        fullWidth
        PaperProps={{ sx: { borderRadius: '20px', p: 1 } }}
      >
        <DialogTitle sx={{ fontWeight: 800, color: '#1E1B4B' }}>
          Change Technician
        </DialogTitle>
        <DialogContent>
          <Typography sx={{ color: '#64748B', fontWeight: 700, mb: 2 }}>
            Reassign this service request without changing the service history, hours, or billing calculation.
          </Typography>
          <SearchableSelect<number>
            label="Technician"
            value={technicianId || sr.assigned_technician_id || ''}
            options={technicians.map(technician => ({
              value: technician.id,
              label: technician.full_name,
              secondary: technician.email,
              keywords: `${technician.role || ''} ${technician.phone || ''}`,
            }))}
            onChange={value => setTechnicianId(value ? Number(value) : '')}
            noOptionsText="No matching technicians"
          />
        </DialogContent>
        <DialogActions sx={{ px: 3, pb: 2.5, gap: 1 }}>
          <Button onClick={() => setChangeTechOpen(false)} variant="outlined">
            Close
          </Button>
          <Button
            onClick={handleChangeTechnician}
            variant="contained"
            disabled={updateMutation.isPending}
            sx={{
              background: 'linear-gradient(135deg, #7C3AED 0%, #EC4899 100%)',
              borderRadius: '12px',
              fontWeight: 800,
            }}
          >
            {updateMutation.isPending ? <CircularProgress size={20} sx={{ color: '#fff' }} /> : 'Save Technician'}
          </Button>
        </DialogActions>
      </Dialog>

      <Dialog
        open={invoiceOpen}
        onClose={() => setInvoiceOpen(false)}
        maxWidth="md"
        fullWidth
        PaperProps={{ sx: { borderRadius: '22px', overflow: 'hidden' } }}
      >
        <DialogTitle sx={{ fontWeight: 900, color: '#1E1B4B' }}>
          {revisingInvoice ? `Update Invoice ${resolvedInvoice?.invoice_number}` : 'Generate Service Invoice'}
          <Typography sx={{ color: '#64748B', fontWeight: 700, fontSize: 13, mt: 0.5 }}>
            Choose whether service quotations should be included in this invoice or billed separately.
          </Typography>
        </DialogTitle>
        <DialogContent dividers>
          {revisingInvoice && (
            <Box sx={{ display: 'grid', gap: 1, mb: 2 }}>
              <Alert severity="info" sx={{ borderRadius: '12px' }}>
                Invoice {resolvedInvoice?.invoice_number} keeps its number. Its figures are worked out again from this
                request now, at the equipment's current tier rates. Quotations already on it stay on it.
              </Alert>
              {invoiceHasPayment && (
                <Alert severity="warning" data-paid-revision sx={{ borderRadius: '12px' }}>
                  ${Number(resolvedInvoice?.amount_paid || 0).toFixed(2)} already paid stays paid. The invoice cannot go below
                  ${(Number(resolvedInvoice?.total_amount || 0) - Number(resolvedInvoice?.card_fee_amount || 0)).toFixed(2)}
                  ; the new work becomes its balance, approved by Billing before it can be paid.
                </Alert>
              )}
              {resolvedInvoice?.edited_in_billing && (
                <Alert severity="warning" sx={{ borderRadius: '12px' }}>
                  Billing hand-edited this invoice's lines. Updating it replaces those edits with the figures below.
                </Alert>
              )}
            </Box>
          )}
          <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', md: '1.2fr 0.8fr' }, gap: 2.5 }}>
            <Box sx={{ display: 'grid', gap: 1.5 }}>
              {timeSpentHours > 0 && (
              <Box sx={{ p: 2, borderRadius: '16px', bgcolor: '#F8FAFC', border: '1px solid #E2E8F0' }}>
                <Typography sx={{ fontWeight: 950, color: '#1E1B4B', mb: 0.75 }}>Service Labor</Typography>
                <Box sx={{ display: 'flex', justifyContent: 'space-between', gap: 2 }}>
                  <Typography sx={{ color: '#64748B', fontWeight: 700 }}>
                    {timeSpentHours.toFixed(2)} hrs x ${tierLaborRate.toFixed(2)} / hr
                  </Typography>
                  <Typography sx={{ fontWeight: 950, color: '#047857' }}>
                    ${calculatedServiceCost.toFixed(2)}
                  </Typography>
                </Box>
              </Box>
              )}

              {invoiceWorkEntries.length > 0 && (
                <Box sx={{ p: 2, borderRadius: '16px', bgcolor: '#F8FAFC', border: '1px solid #E2E8F0', display: 'grid', gap: 1.5 }}>
                  <Box>
                    <Typography sx={{ fontWeight: 950, color: '#1E1B4B' }}>Work shown on the invoice</Typography>
                    <Typography sx={{ color: '#64748B', fontWeight: 700, fontSize: 12 }}>
                      The customer reads this. Correct it here if needed; the work order itself stays as recorded.
                    </Typography>
                  </Box>
                  {invoiceHoursCorrection && (
                    <Alert severity="info" sx={{ borderRadius: '12px', '& .MuiAlert-message': { fontWeight: 700 } }}>
                      Hours were corrected from {hoursText(invoiceHoursCorrection.from_hours)} to {hoursText(invoiceHoursCorrection.to_hours)}
                      {invoiceHoursCorrection.user ? ` by ${invoiceHoursCorrection.user}` : ''}
                      {invoiceHoursCorrection.reason ? ` ("${invoiceHoursCorrection.reason}")` : ''}.
                      {' '}The invoice shows the visits at the {timeSpentHours.toFixed(2)} hrs billed; the technician&apos;s logged time stays on the work order.
                    </Alert>
                  )}
                  {invoiceWorkEntries.length > 0 && invoiceWorkEntries.every(entry => entry.hidden) && (
                    <Alert severity="info" sx={{ borderRadius: '12px' }}>No work rows will be shown on the invoice.</Alert>
                  )}
                  {invoiceWorkEntries.map((entry, index) => (
                    <Box key={entry.key} sx={{ display: 'grid', gap: 1, ...(entry.hidden ? { p: 1, borderRadius: '10px', bgcolor: '#F1F5F9' } : {}) }} data-invoice-work-row={entry.key}>
                      <Box sx={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 1 }}>
                      <Box>
                        <Typography sx={{ color: entry.hidden ? '#94A3B8' : '#475569', fontWeight: 800, fontSize: 12, textDecoration: entry.hidden ? 'line-through' : 'none' }}>
                          {[
                            entry.date,
                            entry.check_in || entry.check_out ? `${invoiceClock(entry.check_in) || '—'} – ${invoiceClock(entry.check_out) || '—'}` : '',
                            entry.hours != null ? hoursText(entry.hours) : '',
                          ].filter(Boolean).join(' · ')}
                        </Typography>
                        {entry.logged_hours != null && !entry.hidden && (
                          <Typography sx={{ color: '#B45309', fontWeight: 700, fontSize: 12 }}>
                            Technician logged {hoursText(entry.logged_hours)}; shown as {hoursText(entry.hours)} to match the hours billed.
                          </Typography>
                        )}
                        {entry.hidden && (
                          <Typography sx={{ color: '#64748B', fontWeight: 700, fontSize: 12 }}>
                            Removed from the invoice. The work order keeps it; the hours billed do not change.
                          </Typography>
                        )}
                      </Box>
                      <Button
                        size="small"
                        startIcon={entry.hidden ? undefined : <DeleteOutlineIcon fontSize="small" />}
                        onClick={() => setInvoiceWorkEntries(rows => rows.map((row, at) => (at === index ? { ...row, hidden: !row.hidden } : row)))}
                        sx={{ fontWeight: 800, textTransform: 'none', flexShrink: 0, color: entry.hidden ? '#7C3AED' : '#B91C1C' }}
                        data-invoice-work-toggle={entry.key}
                      >
                        {entry.hidden ? 'Undo' : 'Remove'}
                      </Button>
                      </Box>
                      {!entry.hidden && (['diagnosis', 'work_done'] as const).map(field => (
                        <TextField
                          key={field}
                          label={field === 'diagnosis' ? 'Diagnose' : 'Action Taken'}
                          value={entry[field]}
                          onChange={(e) => setInvoiceWorkEntries(rows => rows.map((row, at) => (at === index ? { ...row, [field]: e.target.value } : row)))}
                          multiline
                          minRows={field === 'diagnosis' ? 1 : 2}
                          fullWidth
                          size="small"
                          inputProps={{ maxLength: 5000 }}
                        />
                      ))}
                    </Box>
                  ))}
                </Box>
              )}

              <TextField
                label="Service Fee ($)"
                type="number"
                value={invoiceServiceCallFee}
                onChange={(e) => setInvoiceServiceCallFee(e.target.value)}
                fullWidth
                inputProps={{ min: 0, step: 0.01 }}
                helperText="Pre-filled from the tier, charged once on top of labor. Set to 0 to leave it off."
              />

              <TextField
                label="Labor Fees ($)"
                type="number"
                value={invoiceLaborFees}
                onChange={(e) => setInvoiceLaborFees(e.target.value)}
                fullWidth
                inputProps={{ min: 0, step: 0.01 }}
                helperText="Pre-filled from tier labor rate × hours. Edit to override."
              />

              <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: invoiceTravelMode === 'fixed' ? '1fr 1fr' : '1fr' }, gap: 1.25 }}>
                <FormControl fullWidth>
                  <InputLabel>Travel Charges</InputLabel>
                  <Select
                    label="Travel Charges"
                    value={invoiceTravelMode}
                    onChange={(e) => setInvoiceTravelMode(e.target.value as 'fixed' | 'mileage')}
                  >
                    <MenuItem value="fixed">Fixed</MenuItem>
                    <MenuItem value="mileage">Mileage</MenuItem>
                  </Select>
                </FormControl>
                {invoiceTravelMode === 'fixed' && (
                  <TextField
                    label="Fixed Travel Charges ($)"
                    type="number"
                    value={invoiceTravelCharges}
                    onChange={(e) => setInvoiceTravelCharges(e.target.value)}
                    fullWidth
                    inputProps={{ min: 0, step: 0.01 }}
                  />
                )}
              </Box>
              {invoiceTravelMode === 'mileage' && (
                <Box sx={{ p: 1.5, borderRadius: '14px', bgcolor: '#EFF6FF', border: '1px solid #BFDBFE' }}>
                  <Typography sx={{ color: '#1E40AF', fontWeight: 900 }}>
                    Mileage travel: {totalSessionMileage.toFixed(2)} mi x ${tierMileageRate.toFixed(2)} / mi = ${calculatedMileageTravelCharge.toFixed(2)}
                  </Typography>
                  <Typography sx={{ color: '#64748B', fontSize: 12, fontWeight: 700, mt: 0.5 }}>
                    Mileage is pulled from all saved technician work sessions for this service request.
                  </Typography>
                </Box>
              )}

              <Box sx={{ p: 2, borderRadius: '16px', bgcolor: '#F5F3FF', border: '1px solid #DDD6FE' }}>
                <FormControlLabel
                  control={
                    <Checkbox
                      checked={includeQuotations}
                      onChange={(e) => {
                        setIncludeQuotations(e.target.checked)
                        if (e.target.checked && selectedQuotationIds.length === 0) {
                          setSelectedQuotationIds(billableQuotations.map(q => q.id))
                        }
                      }}
                    />
                  }
                  label={
                    <Box>
                      <Typography sx={{ fontWeight: 950, color: '#1E1B4B' }}>Include service quotations in this invoice</Typography>
                      <Typography sx={{ color: '#64748B', fontWeight: 700, fontSize: 12 }}>
                        Leave off to bill quotations separately in Billing.
                      </Typography>
                    </Box>
                  }
                />
                {includeQuotations && (
                  <Box sx={{ mt: 1.5, display: 'grid', gap: 1 }}>
                    {billableQuotations.length === 0 ? (
                      <Typography sx={{ color: '#94A3B8', fontWeight: 700 }}>No open quotations available to include.</Typography>
                    ) : billableQuotations.map(q => (
                      <Box key={q.id} sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 1.5, p: 1.25, borderRadius: '12px', bgcolor: '#fff', border: '1px solid #EDE9FE' }}>
                        <FormControlLabel
                          control={
                            <Checkbox
                              checked={selectedQuotationIds.includes(q.id)}
                              onChange={(e) => {
                                setSelectedQuotationIds(prev => (
                                  e.target.checked ? [...new Set([...prev, q.id])] : prev.filter(id => id !== q.id)
                                ))
                              }}
                            />
                          }
                          label={
                            <Box>
                              <Typography sx={{ fontWeight: 900, color: '#1E1B4B' }}>{q.quotation_number}</Typography>
                              <Typography sx={{ color: '#64748B', fontSize: 12 }}>{q.description || 'Service quotation'}</Typography>
                            </Box>
                          }
                        />
                        <Box sx={{ textAlign: 'right' }}>
                          <Typography sx={{ fontWeight: 950, color: '#047857' }}>${quotationInvoiceAmount(q).toFixed(2)}</Typography>
                          {Number(q.tax_amount || 0) > 0 && (
                            <Typography sx={{ fontSize: 11.5, fontWeight: 700, color: '#64748B' }}>incl. ${Number(q.tax_amount).toFixed(2)} tax</Typography>
                          )}
                        </Box>
                      </Box>
                    ))}
                  </Box>
                )}
              </Box>

              <TextField
                label="Invoice Notes"
                multiline
                minRows={2}
                value={invoiceNotes}
                onChange={(e) => setInvoiceNotes(e.target.value)}
                fullWidth
              />
            </Box>

            <Box sx={{ p: 2, borderRadius: '18px', bgcolor: '#fff', border: '1px solid #E5E7EB', boxShadow: '0 14px 35px rgba(15,23,42,0.08)', height: 'fit-content' }}>
              <Typography sx={{ fontWeight: 950, color: '#1E1B4B', mb: 1.5 }}>Invoice Summary</Typography>
              <TextField
                label="Due Date"
                type="date"
                value={invoiceDueDate}
                onChange={(e) => setInvoiceDueDate(e.target.value)}
                InputLabelProps={{ shrink: true }}
                fullWidth
                sx={{ mb: 1.5 }}
              />
              <TextField
                label="Tax Amount ($)"
                type="number"
                value={invoiceTaxOverride ?? calculatedInvoiceTax.toFixed(2)}
                onChange={(e) => setInvoiceTaxOverride(e.target.value)}
                fullWidth
                sx={{ mb: 1.5 }}
                inputProps={{ min: 0, step: 0.01, 'data-invoice-tax': '' }}
                helperText={
                  <Box component="span" sx={{ display: 'flex', justifyContent: 'space-between', gap: 1, flexWrap: 'wrap' }}>
                    <span data-invoice-tax-basis>
                      {invoiceTaxOverride !== null
                        ? 'Entered by hand'
                        : 'No extra tax: the Service Fee and labor are not taxed, and quotations are included with their own tax. Enter an amount to charge tax.'}
                    </span>
                    {invoiceTaxOverride !== null && (
                      <Box component="span" role="button" tabIndex={0} onClick={() => setInvoiceTaxOverride(null)}
                        onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') setInvoiceTaxOverride(null) }}
                        sx={{ color: '#7C3AED', fontWeight: 800, cursor: 'pointer' }}>
                        No tax
                      </Box>
                    )}
                  </Box>
                }
              />
              <TextField
                label="Discount Amount ($)"
                type="number"
                value={invoiceDiscountAmount}
                onChange={(e) => setInvoiceDiscountAmount(e.target.value)}
                fullWidth
                sx={{ mb: 2 }}
                inputProps={{ min: 0, step: 0.01 }}
              />
              {([
                ['Service Fee', invoiceServiceCallAmount],
                ['Labor Fees', Number(invoiceLaborFees || 0)],
                [invoiceTravelMode === 'mileage' ? 'Travel Charges (Mileage)' : 'Travel Charges', invoiceTravelAmount],
                ['Included quotations', selectedQuotationTotal],
                ['Tax', invoiceTaxAmount],
                ['Discount', -Number(invoiceDiscountAmount || 0)],
              ] as [string, number][]).filter(([label, value]) => (
                // Only what is charged: no fee line without a fee, no labor line without labor.
                (label !== 'Service Fee' && label !== 'Labor Fees') || value > 0
              )).map(([label, value]) => (
                <Box key={String(label)} sx={{ display: 'flex', justifyContent: 'space-between', py: 0.75, borderBottom: '1px solid #F1F5F9' }}>
                  <Typography sx={{ color: '#64748B', fontWeight: 800 }}>{label}</Typography>
                  <Typography sx={{ color: Number(value) < 0 ? '#DC2626' : '#1E1B4B', fontWeight: 900 }}>
                    ${Number(value).toFixed(2)}
                  </Typography>
                </Box>
              ))}
              <Box sx={{ display: 'flex', justifyContent: 'space-between', mt: 1.5, p: 1.5, borderRadius: '14px', bgcolor: '#F0FDF4' }}>
                <Typography sx={{ color: '#047857', fontWeight: 950 }}>Total</Typography>
                <Typography sx={{ color: '#047857', fontWeight: 950, fontSize: 20 }}>${invoicePreviewTotal.toFixed(2)}</Typography>
              </Box>
            </Box>
          </Box>
        </DialogContent>
        <DialogActions sx={{ px: 3, py: 2, gap: 1 }}>
          <Button onClick={() => setInvoiceOpen(false)} variant="outlined">
            Close
          </Button>
          <Button
            onClick={() => invoiceMutation.mutate()}
            variant="contained"
            disabled={invoiceMutation.isPending}
            startIcon={invoiceMutation.isPending ? <CircularProgress size={18} sx={{ color: '#fff' }} /> : <ReceiptLongIcon />}
            sx={{ borderRadius: '12px', fontWeight: 900, background: 'linear-gradient(135deg, #7C3AED 0%, #EC4899 100%)' }}
          >
            {revisingInvoice ? 'Update Invoice' : 'Generate Invoice'}
          </Button>
        </DialogActions>
      </Dialog>

      {/* Reopen a completed request: Admins and Super Admins, with the reason */}
      <Dialog open={reopenOpen} onClose={() => !reopenMutation.isPending && setReopenOpen(false)} maxWidth="sm" fullWidth
        PaperProps={{ sx: { borderRadius: '20px' } }}>
        <DialogTitle sx={{ fontWeight: 900, color: '#1E1B4B' }}>Reopen {sr.request_number}</DialogTitle>
        <DialogContent dividers>
          <Typography sx={{ color: '#475569', fontSize: 14, mb: 1.5, lineHeight: 1.6 }}>
            The request goes back to In Progress so its work can be changed, then closed again.
            {resolvedInvoice && invoiceHasPayment
              ? ` Invoice ${resolvedInvoice.invoice_number} has $${Number(resolvedInvoice.amount_paid || 0).toFixed(2)} paid, which stays paid. When the request is closed again, the invoice is updated: new work is added as its balance, and it can never go below its current total.`
              : resolvedInvoice
                ? ` Invoice ${resolvedInvoice.invoice_number} keeps its number. It is taken out of billing approval and cannot be paid until the request is closed again and the invoice is updated.`
                : ''}
            {' '}The facility is not notified.
          </Typography>
          <TextField
            autoFocus fullWidth multiline minRows={2}
            label="Reason for reopening"
            value={reopenReason}
            onChange={(e) => setReopenReason(e.target.value)}
            inputProps={{ maxLength: 500, 'data-reopen-reason': '' }}
            helperText="Recorded in the request's history"
          />
        </DialogContent>
        <DialogActions sx={{ px: 3, py: 2 }}>
          <Button onClick={() => setReopenOpen(false)} disabled={reopenMutation.isPending}>Cancel</Button>
          <Button
            variant="contained"
            onClick={() => reopenMutation.mutate()}
            disabled={reopenMutation.isPending || reopenReason.trim().length < 3}
            startIcon={reopenMutation.isPending ? <CircularProgress size={18} sx={{ color: '#fff' }} /> : <ReplayIcon />}
            sx={{ borderRadius: '12px', fontWeight: 900, background: 'linear-gradient(135deg, #D97706 0%, #F59E0B 100%)' }}
          >
            Reopen Request
          </Button>
        </DialogActions>
      </Dialog>

      {/* Edit Invoice Dialog */}
      <Dialog open={editInvoiceOpen} onClose={() => setEditInvoiceOpen(false)} maxWidth="sm" fullWidth PaperProps={{ sx: { borderRadius: '22px' } }}>
        <DialogTitle sx={{ fontWeight: 900, color: '#1E1B4B' }}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <EditIcon sx={{ color: '#059669' }} />
            Edit Invoice
          </Box>
          {resolvedInvoice && (
            <Typography sx={{ fontSize: 13, color: '#6B7280', mt: 0.5 }}>
              {resolvedInvoice.invoice_number} · Total <strong>${Number(resolvedInvoice.total_amount || 0).toFixed(2)}</strong>
            </Typography>
          )}
        </DialogTitle>
        <DialogContent dividers sx={{ display: 'flex', flexDirection: 'column', gap: 2, pt: 2 }}>
          <FormControl fullWidth size="small">
            <InputLabel>Status</InputLabel>
            <Select value={editInvoiceStatus} label="Status" onChange={e => setEditInvoiceStatus(e.target.value)}>
              <MenuItem value="pending">Pending</MenuItem>
              <MenuItem value="paid">Paid</MenuItem>
              <MenuItem value="partially_paid">Partially Paid</MenuItem>
              <MenuItem value="overdue">Overdue</MenuItem>
              <MenuItem value="cancelled">Cancelled</MenuItem>
            </Select>
          </FormControl>
          <TextField
            label="Amount Paid ($)"
            type="number"
            fullWidth
            size="small"
            value={editInvoiceAmountPaid}
            onChange={e => setEditInvoiceAmountPaid(e.target.value)}
            inputProps={{ min: 0, step: 0.01 }}
          />
          <TextField
            label="Due Date"
            type="date"
            fullWidth
            size="small"
            value={editInvoiceDueDate}
            onChange={e => setEditInvoiceDueDate(e.target.value)}
            InputLabelProps={{ shrink: true }}
          />
          <TextField
            label="Notes"
            multiline
            rows={3}
            fullWidth
            size="small"
            value={editInvoiceNotes}
            onChange={e => setEditInvoiceNotes(e.target.value)}
          />
        </DialogContent>
        <DialogActions sx={{ px: 3, py: 2 }}>
          <Button onClick={() => setEditInvoiceOpen(false)} sx={{ fontWeight: 700 }}>Cancel</Button>
          <Button
            onClick={() => editInvoiceMutation.mutate()}
            variant="contained"
            disabled={editInvoiceMutation.isPending}
            startIcon={editInvoiceMutation.isPending ? <CircularProgress size={18} sx={{ color: '#fff' }} /> : <EditIcon />}
            sx={{ borderRadius: '12px', fontWeight: 900, background: 'linear-gradient(135deg, #059669 0%, #0891B2 100%)' }}
          >
            Save Changes
          </Button>
        </DialogActions>
      </Dialog>

      {/* Cancel Confirmation Dialog */}
      <Dialog
        open={cancelOpen}
        onClose={() => setCancelOpen(false)}
        PaperProps={{ sx: { borderRadius: '20px', p: 1 } }}
      >
        <DialogTitle sx={{ fontWeight: 700, color: '#1E1B4B' }}>
          Cancel Service Request?
        </DialogTitle>
        <DialogContent>
          <Typography color="text.secondary">
            Are you sure you want to cancel <strong>{sr?.request_number}</strong>?
            This action cannot be undone.
          </Typography>
        </DialogContent>
        <DialogActions sx={{ px: 3, pb: 2.5, gap: 1 }}>
          <Button
            onClick={() => setCancelOpen(false)}
            variant="outlined"
            sx={{ borderColor: '#E5E7EB', color: '#6B7280' }}
          >
            Keep Open
          </Button>
          <Button
            onClick={handleCancel}
            variant="contained"
            color="error"
            disabled={updateMutation.isPending}
            sx={{ boxShadow: '0 4px 12px rgba(239,68,68,0.25)' }}
          >
            Cancel Request
          </Button>
        </DialogActions>
      </Dialog>

      <Dialog
        open={imageOpen}
        onClose={() => setImageOpen(false)}
        maxWidth="md"
        fullWidth
        PaperProps={{ sx: { borderRadius: '20px', overflow: 'hidden' } }}
      >
        <DialogTitle sx={{ fontWeight: 700, color: '#1E1B4B' }}>
          Attached Image
        </DialogTitle>
        <DialogContent sx={{ p: 0, backgroundColor: '#0F172A' }}>
          <Box
            component="img"
            src={requestImageUrl}
            alt="Service request attachment"
            sx={{ width: '100%', maxHeight: '72vh', objectFit: 'contain', display: 'block' }}
          />
        </DialogContent>
        <DialogActions sx={{ px: 3, py: 2 }}>
          <Button onClick={() => setImageOpen(false)} variant="outlined">
            Close
          </Button>
          {!requestImageUrl.startsWith('data:') && (
            <Button href={requestImageUrl} target="_blank" rel="noreferrer" variant="contained">
              Open Original
            </Button>
          )}
        </DialogActions>
      </Dialog>
    </Box>
  )
}

export default ServiceRequestDetail
