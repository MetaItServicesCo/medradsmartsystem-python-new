import { PageHeader } from '@/components/ui'
import { invoiceStatus, netPaid, refundedAmount, refundLines, type InvoiceRefunds } from '@/utils/invoiceRefunds'
import { Fragment, memo, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { useNavigate, useSearchParams } from 'react-router-dom'
import {
  Alert, Avatar, Box, Button, Card, Chip, CircularProgress, Collapse, Dialog,
  DialogActions, DialogContent, DialogTitle, Divider, FormControl,
  FormControlLabel, FormLabel, IconButton, InputLabel, ListItemIcon, Menu, MenuItem, Radio, RadioGroup, Select, Skeleton,
  Tab, Table, TableBody, TableCell, TableContainer, TableHead, TablePagination, TableRow,
  Tabs, TextField, Tooltip, Typography,
} from '@mui/material'
import AccountBalanceIcon from '@mui/icons-material/AccountBalance'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import CreditCardIcon from '@mui/icons-material/CreditCard'
import AttachFileIcon from '@mui/icons-material/AttachFile'
import EditOutlinedIcon from '@mui/icons-material/EditOutlined'
import EmailOutlinedIcon from '@mui/icons-material/EmailOutlined'
import LinkIcon from '@mui/icons-material/Link'
import MoveToInboxRoundedIcon from '@mui/icons-material/MoveToInboxRounded'
import ExpandLessIcon from '@mui/icons-material/ExpandLess'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import FilterListIcon from '@mui/icons-material/FilterList'
import MoreVertIcon from '@mui/icons-material/MoreVert'
import PaymentIcon from '@mui/icons-material/Payment'
import PrintIcon from '@mui/icons-material/Print'
import ReceiptLongIcon from '@mui/icons-material/ReceiptLong'
import RestartAltIcon from '@mui/icons-material/RestartAlt'
import TaskAltIcon from '@mui/icons-material/TaskAlt'
import PriceCheckIcon from '@mui/icons-material/PriceCheck'
import VisibilityOutlinedIcon from '@mui/icons-material/VisibilityOutlined'
import HistoryIcon from '@mui/icons-material/History'
import UndoIcon from '@mui/icons-material/Undo'
import { refundGoesToCard } from '@/utils/refundDestination'
import { toast } from 'react-toastify'

import { fetchAllInspectionQuotations, fetchInspectionQuotations, updateInspectionInvoice, type InspectionInvoice } from '@/api/inspections'
import { fetchRentalInvoices, refundRentalInvoice, updateRentalInvoice, type RentalInvoice } from '@/api/rentals'
import {
  fetchClientSalesQuotations,
  fetchSalesInvoices,
  refundSalesInvoice,
  updateSalesInvoice,
  type SalesInvoice,
} from '@/api/sales'
import {
  approveQuotationPaymentProof,
  rejectQuotationPaymentProof,
  submitQuotationPaymentProof,
  requestQuotationAuthorization,
  decideQuotationAuthorization,
  fetchQuotationAuthorizationCandidates,
  fetchAllQuotations,
  fetchAllServiceInvoices,
  fetchServiceRequest,
  updateServiceInvoice,
  type ServiceInvoice,
  type ServiceRequestQuotationList,
} from '@/api/serviceRequests'
import InvoicePrintDialog, {
  type PrintDocumentType,
  type PrintableInvoiceEditPayload,
  type PrintableLedgerTransaction,
  type PrintableLineItem,
  type PrintablePaidQuotation,
} from '@/components/Billing/InvoicePrintDialog'
import SearchFieldSelect from '@/components/SearchFieldSelect'
import DebouncedSearchField from '@/components/DebouncedSearchField'
import ContextTableRow from '@/components/ContextTableRow'
import SearchableSelect from '@/components/SearchableSelect'
import { useListContext } from '@/contexts/ListContext'
import { useAuthStore } from '@/stores/authStore'
import { hasPermission } from '@/config/permissions'
import { buildServiceReportSheet } from '@/utils/serviceReportHtml'
import { useServiceInvoiceHtml } from './useServiceInvoiceHtml'
import { rentalTaxForLines } from '@/utils/rentalTax'
import ServiceInvoiceShareDialog, { type ServiceInvoiceShareTarget } from './ServiceInvoiceShareDialog'
import CardPaymentPanel from '@/components/Billing/CardPaymentPanel'
import MbmtsAchForm from '@/components/Billing/MbmtsAchForm'
import BulkInvoicesDialog from '@/components/Billing/BulkInvoicesDialog'
import { fetchBulkMemberships, type BulkMembership } from '@/api/bulkInvoices'
import {
  approveInvoiceForBilling,
  approveInvoicePaymentProof,
  fetchInvoicePaymentEvidence,
  fetchInvoiceRevisions,
  refundBillingInvoice,
  type InvoiceRevision,
  fetchPaymentProofQueue,
  openPaymentProofFile,
  markInvoicePaid,
  rejectInvoicePaymentProof,
  retryPaymentProofOcr,
  submitInvoicePaymentProof,
  type PaymentProof,
  type InvoicePaymentEvidenceItem,
} from '@/api/billing'

type BillingSource = 'service' | 'inspection' | 'sales' | 'rental'
type BillingStatus = 'draft' | 'sent' | 'authorization_requested' | 'authorized' | 'approved' | 'pending' | 'partially_paid' | 'paid' | 'overdue' | 'rejected' | 'cancelled'
type PayMethod = 'credit_card' | 'ach' | 'cheque'
type AchChoice = 'ach' | 'mbmts_ach'

const BILLING_SEARCH_FIELDS = [
  { value: 'all', label: 'All fields' },
  { value: 'billing_number', label: 'Billing #' },
  { value: 'related_number', label: 'Related #' },
  { value: 'facility_customer', label: 'Facility / Customer' },
  { value: 'total', label: 'Total' },
  { value: 'paid', label: 'Paid' },
  { value: 'balance', label: 'Balance' },
  { value: 'status', label: 'Status' },
  { value: 'due', label: 'Due date' },
]

interface BillingItem {
  key: string
  source: BillingSource
  billingKind?: 'service_invoice' | 'service_quotation'
  id: number
  facilityId?: number | null
  number: string
  relatedNumber: string
  facility: string
  customer: string
  customerEmail?: string | null
  description: string
  amount: number
  paid: number
  refunded?: number
  balance: number
  status: BillingStatus | string
  date: string | null
  dueDate?: string | null
  paymentMethod?: string | null
  billingApprovalStatus?: 'pending' | 'approved'
  approvedForBillingByName?: string | null
  approvedForBillingAt?: string | null
  transactions?: BillingTransaction[]
  raw: ServiceRequestQuotationList | ServiceInvoice | InspectionInvoice | SalesInvoice | RentalInvoice
}

interface BillingTransaction {
  id?: number
  invoice_id?: number
  transaction_type: string
  amount: number
  payment_method?: string | null
  reference_number?: string | null
  description?: string | null
  created_by_name?: string | null
  created_at?: string | null
}

const SOURCE_LABEL: Record<BillingSource, string> = {
  service: 'Service',
  inspection: 'Inspection',
  sales: 'Sales',
  rental: 'Rental',
}

const STATUS_CHIP: Record<string, { bg: string; color: string }> = {
  draft: { bg: '#FEF3C7', color: '#B45309' },
  sent: { bg: '#DBEAFE', color: '#1D4ED8' },
  authorization_requested: { bg: '#FEF3C7', color: '#B45309' },
  authorized: { bg: '#D1FAE5', color: '#047857' },
  approved: { bg: '#D1FAE5', color: '#047857' },
  pending: { bg: '#EEF2FF', color: '#4338CA' },
  partially_paid: { bg: '#FEF3C7', color: '#B45309' },
  paid: { bg: '#D1FAE5', color: '#047857' },
  partially_refunded: { bg: '#FFEDD5', color: '#C2410C' },
  refunded: { bg: '#FCE7F3', color: '#BE185D' },
  overdue: { bg: '#FEE2E2', color: '#DC2626' },
  rejected: { bg: '#FEE2E2', color: '#DC2626' },
  cancelled: { bg: '#F3F4F6', color: '#6B7280' },
}

const SOURCE_COLOR: Record<BillingSource, string> = {
  service: '#6550BD',
  inspection: '#2563EB',
  sales: '#059669',
  rental: '#D97706',
}

const money = (value: number | string | null | undefined) => `$${Number(value || 0).toFixed(2)}`

/** What a row is called when it has no description of its own. */
const PLACEHOLDER_DESCRIPTIONS = new Set(['Service invoice', 'Service quotation', 'Inspection invoice', 'Sales invoice', 'Rental invoice'])

const formatDate = (value: string | null | undefined) => {
  if (!value) return '-'
  return new Date(value).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })
}

const methodLabel = (value?: string | null) => {
  if (!value) return '-'
  return value.replace(/_/g, ' ').replace(/\b\w/g, char => char.toUpperCase())
}

// Full card numbers and security codes never enter this system (PCI): a card
// payment is recorded by brand and last four digits only.

const billingTypeLabel = (item: BillingItem) => {
  if (item.source === 'service') {
    return item.billingKind === 'service_invoice' ? 'Service Invoice' : 'Service Quote'
  }
  if (item.source === 'inspection') {
    return (item.raw as InspectionInvoice).inspection_batch_id ? 'Inspection Batch Invoice' : 'Inspection Invoice'
  }
  return SOURCE_LABEL[item.source]
}

const requiresBillingApproval = (item: BillingItem) => (
  item.source === 'inspection'
  || (item.source === 'service' && item.billingKind === 'service_invoice')
)

const ValueBox = ({
  value,
  maxWidth,
  color = '#1E1B4B',
  fontWeight = 800,
  fontSize,
  fontFamily,
  bgcolor = '#F7F4FF',
  borderColor = '#E4D7FF',
  minHeight = 38,
  align = 'left',
  onClick,
}: {
  value?: string | number | null
  maxWidth: number | string
  color?: string
  fontWeight?: number
  fontSize?: number
  fontFamily?: string
  bgcolor?: string
  borderColor?: string
  minHeight?: number
  align?: 'left' | 'right' | 'center'
  onClick?: () => void
}) => {
  const text = value === null || value === undefined || value === '' ? '-' : String(value)
  const clickable = Boolean(onClick && text !== '-')

  return (
    <Tooltip title={text} arrow placement="top">
      <Box
        onClick={clickable ? onClick : undefined}
        role={clickable ? 'button' : undefined}
        tabIndex={clickable ? 0 : undefined}
        onKeyDown={clickable ? (event) => {
          if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault()
            onClick?.()
          }
        } : undefined}
        sx={{
          display: 'flex',
          alignItems: 'center',
          maxWidth,
          minHeight,
          ml: align === 'right' ? 'auto' : undefined,
          mx: align === 'center' ? 'auto' : undefined,
          px: 1.5,
          py: 0.75,
          borderRadius: '12px',
          border: `1px solid ${borderColor}`,
          bgcolor,
          boxSizing: 'border-box',
          cursor: clickable ? 'pointer' : undefined,
          transition: clickable ? 'all 0.15s ease' : undefined,
          '&:hover': clickable ? {
            borderColor: '#8B7AD6',
            bgcolor: '#F7F6FC',
            transform: 'translateY(-1px)',
          } : undefined,
        }}
      >
        <Typography
          component="span"
          sx={{
            display: 'block',
            width: '100%',
            minWidth: 0,
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
            color,
            fontWeight,
            fontSize,
            fontFamily,
            lineHeight: 1.35,
            textAlign: align,
            textDecoration: clickable ? 'underline' : undefined,
            textUnderlineOffset: '3px',
          }}
        >
          {text}
        </Typography>
      </Box>
    </Tooltip>
  )
}

const normalizeDisplayText = (value?: string | number | null) => (
  value === null || value === undefined ? '' : String(value).trim().toLowerCase().replace(/\s+/g, ' ')
)

const EntityValueBox = ({
  primary,
  secondary,
  maxWidth,
  onClick,
}: {
  primary?: string | number | null
  secondary?: string | number | null
  maxWidth: number | string
  onClick?: () => void
}) => {
  const primaryText = primary === null || primary === undefined || primary === '' ? '-' : String(primary)
  const secondaryText = secondary === null || secondary === undefined || secondary === '' ? '' : String(secondary)
  const normalizedPrimary = normalizeDisplayText(primaryText)
  const normalizedSecondary = normalizeDisplayText(secondaryText)
  const hasDistinctSecondary = Boolean(
    normalizedSecondary &&
    normalizedSecondary !== normalizedPrimary &&
    !normalizedPrimary.includes(normalizedSecondary) &&
    !normalizedSecondary.includes(normalizedPrimary)
  )
  const displayText = primaryText !== '-' ? primaryText : (secondaryText || '-')
  const tooltip = hasDistinctSecondary ? `${primaryText}\n${secondaryText}` : displayText
  const clickable = Boolean(onClick && displayText !== '-')

  return (
    <Tooltip title={<Box sx={{ whiteSpace: 'pre-line' }}>{tooltip}</Box>} arrow placement="top">
      <Box
        onClick={clickable ? onClick : undefined}
        role={clickable ? 'button' : undefined}
        tabIndex={clickable ? 0 : undefined}
        onKeyDown={clickable ? (event) => {
          if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault()
            onClick?.()
          }
        } : undefined}
        sx={{
          maxWidth,
          minHeight: 44,
          px: 1.5,
          py: 0.85,
          borderRadius: '14px',
          border: '1px solid #E5E7EB',
          bgcolor: '#F8FAFC',
          boxSizing: 'border-box',
          cursor: clickable ? 'pointer' : undefined,
          transition: clickable ? 'all 0.15s ease' : undefined,
          '&:hover': clickable ? {
            borderColor: '#8B7AD6',
            bgcolor: '#F7F6FC',
            transform: 'translateY(-1px)',
          } : undefined,
        }}
      >
        <Typography
          component="span"
          sx={{
            display: 'block',
            width: '100%',
            minWidth: 0,
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
            color: '#1E1B4B',
            fontWeight: 700,
            lineHeight: 1.35,
            textDecoration: clickable ? 'underline' : undefined,
            textUnderlineOffset: '3px',
          }}
        >
          {displayText}
        </Typography>
      </Box>
    </Tooltip>
  )
}

/** What was kept of the payments, what was refunded, and the status that says so. */
const paidAndRefunded = (invoice: InvoiceRefunds & { amount_paid: number; status: string }) => ({
  paid: netPaid(invoice),
  refunded: refundedAmount(invoice),
  status: invoiceStatus(invoice),
})

/** Paid beyond what the invoice now charges, after an edit lowered it: to give back. */
const refundDue = (item: BillingItem) => (
  item.billingKind === 'service_quotation' ? 0 : Math.max(0, Number((item.paid - item.amount).toFixed(2)))
)

/** The ledger as the server sends it, with which entries Square made: decides where a refund goes. */
const refundTransactions = (item: BillingItem) => (
  ((item.raw as { transactions?: { transaction_type: string; amount: number; is_square?: boolean }[] }).transactions) || []
)

/** Changed after payment: its paid versions are kept. */
const hasPaidVersions = (item: BillingItem) => (item.transactions || []).some(t => t.transaction_type === 'edited_after_payment')

const invoiceTransactions = (invoice: SalesInvoice | RentalInvoice | InspectionInvoice | ServiceInvoice): BillingTransaction[] => (
  (invoice.transactions || []).map(transaction => ({
    id: transaction.id,
    invoice_id: transaction.invoice_id,
    transaction_type: transaction.transaction_type,
    amount: Number(transaction.amount || 0),
    payment_method: transaction.payment_method,
    reference_number: transaction.reference_number,
    description: transaction.description,
    created_by_name: transaction.created_by_name,
    created_at: transaction.created_at,
  }))
)

const serviceTransactions = (quotation: ServiceRequestQuotationList): BillingTransaction[] => {
  if (quotation.ledger_entries?.length) {
    return quotation.ledger_entries.map(entry => {
      const details = entry.details || {}
      const actor = `${entry.actor_name} (${entry.actor_role.replace(/_/g, ' ')})`
      const authorizer = details.authorized_by_name
        ? ` Authorized by ${details.authorized_by_name} (${String(details.authorized_by_role || '').replace(/_/g, ' ')}).`
        : ''
      return {
        id: entry.id,
        transaction_type: entry.event_type === 'payment_recorded' ? 'payment' : entry.event_type,
        amount: Number(entry.amount || 0),
        payment_method: details.payment_method || null,
        reference_number: entry.reference_number,
        description: `${entry.event_type.replace(/_/g, ' ')} by ${actor}${entry.channel ? ` via ${entry.channel.replace(/_/g, ' ')}` : ''}.${authorizer}`,
        created_by_name: entry.actor_name,
        created_at: entry.created_at,
      }
    })
  }
  return [
    {
      transaction_type: 'invoice_created',
      amount: Number(quotation.amount || 0),
      description: `Service quotation ${quotation.quotation_number || quotation.id} created`,
      created_at: quotation.created_at,
    },
    ...((quotation.payments || []).map(payment => ({
      id: payment.id,
      transaction_type: 'payment',
      amount: Number(payment.amount || 0),
      payment_method: payment.payment_method,
      reference_number: payment.reference_number,
      description: `${payment.notes || 'Payment recorded'}${payment.paid_by_name ? ` by ${payment.paid_by_name} (${String(payment.payer_role || '').replace(/_/g, ' ')})` : ''}`,
      created_by_name: payment.paid_by_name,
      created_at: payment.paid_at,
    }))),
  ]
}

// Keep account grouping on unique identifiers only. This mirrors the existing
// account-isolation rules while allowing the list to build each ledger once.
const billingAccountKey = (item: BillingItem) => {
  if (item.facilityId != null) return `facility:${item.facilityId}`
  const email = item.customerEmail?.trim().toLowerCase()
  if (email) return `email:${email}`
  return `record:${item.key}`
}

const ACTION_MENU_PAPER = {
  sx: {
    borderRadius: '16px',
    minWidth: 190,
    boxShadow: '0 18px 45px rgba(30,27,75,0.16)',
    border: '1px solid #EEF0F6',
  },
}

const ACTION_MENU_ITEM = {
  py: 1.15,
  px: 1.5,
  mx: 0.75,
  borderRadius: '10px',
  fontWeight: 600,
}

const Billing = () => {
  const [searchParams, setSearchParams] = useSearchParams()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { focusRecord } = useListContext()
  const user = useAuthStore(s => s.user)
  const isInternalBillingAdmin = user?.role === 'superadmin' || (user?.role === 'admin' && !user.facility_id)
  const isFacilityBillingUser = ['facility_admin', 'facility_manager', 'client'].includes(user?.role || '')
    || (user?.role === 'admin' && Boolean(user.facility_id))
  // Billing payment is available to allowed payer roles when their Billing edit permission is enabled.
  const canPay = (user?.role === 'superadmin' || isFacilityBillingUser) && hasPermission(user, 'billing', 'edit')
  const canEditInvoices = isInternalBillingAdmin && hasPermission(user, 'billing', 'edit')
  const canApproveBilling = isInternalBillingAdmin && hasPermission(user, 'billing', 'edit')
  // A Super Admin can mark any invoice paid; the server applies the same rule.
  const canMarkPaid = user?.role === 'superadmin'
  const canManageQuotationAuthorization = isInternalBillingAdmin && hasPermission(user, 'billing', 'edit')
  const canSelfAuthorizeQuotation = ['facility_admin', 'facility_manager', 'client'].includes(user?.role || '') && hasPermission(user, 'billing', 'edit')

  const [sourceFilter, setSourceFilter] = useState<'all' | BillingSource>('all')
  const [statusFilter, setStatusFilter] = useState<string>('all')
  const [expandedKey, setExpandedKey] = useState<string | null>(null)
  const [payOpen, setPayOpen] = useState<BillingItem | null>(null)
  const [viewItem, setViewItem] = useState<BillingItem | null>(null)
  const [printItem, setPrintItem] = useState<BillingItem | null>(null)
  const [shareTarget, setShareTarget] = useState<ServiceInvoiceShareTarget | null>(null)
  const [printDocumentType, setPrintDocumentType] = useState<PrintDocumentType>('invoice')
  const [editItem, setEditItem] = useState<BillingItem | null>(null)
  const [refundItem, setRefundItem] = useState<BillingItem | null>(null)
  const [refundForm, setRefundForm] = useState({ amount: '', payment_method: '', notes: '' })
  const [versionsItem, setVersionsItem] = useState<BillingItem | null>(null)
  const [versionItem, setVersionItem] = useState<BillingItem | null>(null)
  const [actionAnchor, setActionAnchor] = useState<HTMLElement | null>(null)
  const [actionItem, setActionItem] = useState<BillingItem | null>(null)
  const [markPaidItem, setMarkPaidItem] = useState<BillingItem | null>(null)
  const [markPaidMethod, setMarkPaidMethod] = useState('cheque')
  const [markPaidReference, setMarkPaidReference] = useState('')
  const [markPaidNotes, setMarkPaidNotes] = useState('')
  const [authorizationItem, setAuthorizationItem] = useState<BillingItem | null>(null)
  const [authorizationChannel, setAuthorizationChannel] = useState<'self_service' | 'phone'>('self_service')
  const [authorizationDecision, setAuthorizationDecision] = useState<'authorized' | 'declined'>('authorized')
  const [phoneAuthorizerId, setPhoneAuthorizerId] = useState<number | ''>('')
  const [authorizationNotes, setAuthorizationNotes] = useState('')
  const [tab, setTab] = useState(0)
  const [page, setPage] = useState(0)
  const rowsPerPage = 25
  const search = searchParams.get('search') || ''
  const searchField = searchParams.get('search_field') || 'all'
  const focusedBillingRecord = searchParams.get('focus') || ''
  const activeSearch = search.trim()
  const querySearch = activeSearch || undefined
  const querySearchField = searchField === 'all' ? undefined : searchField
  const clientQuotationTab = isFacilityBillingUser && tab === 3
  const shouldFetchService = !clientQuotationTab && (sourceFilter === 'all' || sourceFilter === 'service')
  const shouldFetchInspection = !clientQuotationTab && (sourceFilter === 'all' || sourceFilter === 'inspection')
  const shouldFetchSales = !clientQuotationTab && (sourceFilter === 'all' || sourceFilter === 'sales')
  const shouldFetchRental = !clientQuotationTab && (sourceFilter === 'all' || sourceFilter === 'rental')
  const inspectionServerPage = sourceFilter === 'inspection'

  const [payMethod, setPayMethod] = useState<PayMethod>('credit_card')
  const [achChoice, setAchChoice] = useState<AchChoice>('ach')
  const [payAmount, setPayAmount] = useState('')
  const [payNotes, setPayNotes] = useState('')
  const [payBankName, setPayBankName] = useState('')
  const [payAcctLast4, setPayAcctLast4] = useState('')
  const [payRoutingLast4, setPayRoutingLast4] = useState('')
  const [payProofFile, setPayProofFile] = useState<File | null>(null)
  const [proofQueueOpen, setProofQueueOpen] = useState(false)
  const [proofQueueStatus, setProofQueueStatus] = useState<'pending_verification' | 'approved' | 'rejected'>('pending_verification')
  const [proofReviewNotes, setProofReviewNotes] = useState<Record<number, string>>({})
  const [expandedProofOcr, setExpandedProofOcr] = useState<Record<number, boolean>>({})
  // Bulk invoices: their list and screens, opened here or from a notification's link (?bulk=INV-BULK-...).
  const bulkParam = searchParams.get('bulk') || ''
  const [bulkDialog, setBulkDialog] = useState<{ startNew?: boolean; openNumber?: string | null } | null>(null)
  useEffect(() => {
    if (bulkParam && canApproveBilling) setBulkDialog({ openNumber: bulkParam })
  }, [bulkParam, canApproveBilling])

  const publishBillingActivity = (item: BillingItem, message: string) => {
    focusRecord(`billing-${item.key}`, item.number, {
      message,
      announce: true,
      pathname: '/billing',
      query: {
        search: item.number,
        search_field: 'billing_number',
      },
    })
  }

  const openLedgerPrint = useCallback((item: BillingItem) => {
    setPrintDocumentType('ledger')
    setPrintItem(item)
  }, [])

  // A deliberate "Show" from Recent activity must not leave the requested
  // record hidden behind a previously selected source/status/summary tab.
  // This only resets list presentation; it never changes billing data.
  useEffect(() => {
    if (!focusedBillingRecord.startsWith('billing-')) return
    setSourceFilter('all')
    setStatusFilter('all')
    setTab(0)
    setPage(0)
  }, [focusedBillingRecord])

  // The search input debounces itself and pushes the term into the URL, so
  // typing no longer re-renders the whole Billing page on every keystroke.
  // Re-seed the input (via `billingSearchSeed`) only when the URL search
  // changes from the outside (e.g. a Recent-activity "Show"), never from our
  // own push — otherwise the field would remount mid-type and lose focus.
  const lastPushedSearch = useRef(search)
  const [billingSearchSeed, setBillingSearchSeed] = useState(0)
  useEffect(() => {
    if (search !== lastPushedSearch.current) {
      lastPushedSearch.current = search
      setBillingSearchSeed((seed) => seed + 1)
    }
  }, [search])
  const applyBillingSearch = (value: string) => {
    const trimmed = value.trim()
    if (trimmed === search) return
    lastPushedSearch.current = trimmed
    const next = new URLSearchParams(searchParams)
    if (trimmed) next.set('search', trimmed)
    else next.delete('search')
    setSearchParams(next, { replace: true })
  }

  const serviceQ = useQuery({
    queryKey: ['billing-service-quotations', querySearch, querySearchField],
    queryFn: () => fetchAllQuotations(querySearch, querySearchField),
    enabled: shouldFetchService,
    staleTime: 30_000,
    placeholderData: previousData => previousData,
  })
  const serviceInvoicesQ = useQuery({
    queryKey: ['billing-service-invoices', querySearch, querySearchField],
    queryFn: () => fetchAllServiceInvoices(querySearch, querySearchField),
    enabled: shouldFetchService,
    staleTime: 30_000,
    placeholderData: previousData => previousData,
  })
  const facilityAuthorizersQ = useQuery({
    queryKey: ['quotation-authorization-candidates', authorizationItem?.id],
    queryFn: () => fetchQuotationAuthorizationCandidates(Number(authorizationItem?.id)),
    enabled: Boolean(authorizationItem && authorizationChannel === 'phone' && canManageQuotationAuthorization),
    staleTime: 60_000,
  })
  const paymentProofQueueQ = useQuery({
    queryKey: ['billing-payment-proof-queue', proofQueueStatus],
    queryFn: () => fetchPaymentProofQueue(proofQueueStatus),
    enabled: canApproveBilling && proofQueueOpen,
    staleTime: 15_000,
    refetchInterval: proofQueueOpen && proofQueueStatus === 'pending_verification' ? 3_000 : 15_000,
  })
  // Invoices in a bulk invoice say so, and are paid only through it (the server holds them to that).
  const bulkMembershipsQ = useQuery({
    queryKey: ['bulk-invoice-memberships'],
    queryFn: fetchBulkMemberships,
    enabled: (canApproveBilling || isFacilityBillingUser) && hasPermission(user, 'billing'),
    staleTime: 15_000,
  })
  const bulkByInvoice = useMemo(
    () => new Map((bulkMembershipsQ.data || []).map(row => [row.invoice_id, row])),
    [bulkMembershipsQ.data],
  )
  const bulkOf = (item: BillingItem | null): BulkMembership | undefined => (
    !item || (item.source === 'service' && item.billingKind !== 'service_invoice') ? undefined : bulkByInvoice.get(item.id)
  )
  const inBulk = (item: BillingItem | null) => Boolean(bulkOf(item)?.locked)
  /** Sales and rental invoices have no billing-approval step. */
  const noBillingApproval = (item: BillingItem) => item.source === 'sales' || item.source === 'rental'

  const viewInvoiceId = viewItem && !(viewItem.source === 'service' && viewItem.billingKind !== 'service_invoice')
    ? viewItem.id
    : null
  const printInvoiceId = printItem && !(printItem.source === 'service' && printItem.billingKind !== 'service_invoice')
    ? printItem.id
    : null
  const viewPaymentEvidenceQ = useQuery({
    queryKey: ['invoice-payment-evidence', viewInvoiceId],
    queryFn: () => fetchInvoicePaymentEvidence(viewInvoiceId!),
    enabled: Boolean(viewInvoiceId),
    staleTime: 15_000,
  })
  const printPaymentEvidenceQ = useQuery({
    queryKey: ['invoice-payment-evidence', printInvoiceId],
    queryFn: () => fetchInvoicePaymentEvidence(printInvoiceId!),
    enabled: Boolean(printInvoiceId),
    staleTime: 15_000,
  })

  const serviceInvoiceId = (item: BillingItem | null) => (
    item?.source === 'service' && item.billingKind === 'service_invoice' ? item.id : null
  )
  // A reported payment waiting for staff: no other payment until it is checked.
  const paymentInReview = (item: BillingItem | null) => (
    serviceInvoiceId(item) != null && Boolean((item!.raw as ServiceInvoice).payment_pending_review)
  )
  const viewDocument = useServiceInvoiceHtml(serviceInvoiceId(viewItem))
  const printDocument = useServiceInvoiceHtml(printDocumentType === 'ledger' ? null : serviceInvoiceId(printItem))

  // Fetch full SR data (with history) when printing a service invoice — needed to append the service report
  const printSrId = printItem?.source === 'service' && printItem?.billingKind === 'service_invoice'
    ? (printItem.raw as ServiceInvoice).service_request_id
    : null
  const { data: printSrData } = useQuery({
    queryKey: ['service-request', printSrId],
    queryFn: () => fetchServiceRequest(printSrId!),
    enabled: !!printSrId,
    staleTime: 60_000,
  })
  const inspectionQ = useQuery({
    queryKey: [
      'billing-inspection-invoices',
      querySearch,
      querySearchField,
      inspectionServerPage ? page : 'all',
      inspectionServerPage ? statusFilter : 'all',
      inspectionServerPage ? tab : 0,
    ],
    queryFn: () => inspectionServerPage
      ? fetchInspectionQuotations({
          search: querySearch,
          search_field: querySearchField,
          status_filter: statusFilter === 'all' ? undefined : statusFilter,
          balance_filter: tab === 1 ? 'outstanding' : tab === 2 ? 'paid' : undefined,
          skip: page * rowsPerPage,
          limit: rowsPerPage,
        })
      : fetchAllInspectionQuotations(querySearch, querySearchField),
    enabled: shouldFetchInspection,
    staleTime: 30_000,
    placeholderData: previousData => previousData,
    retry: 1,
  })
  const salesQ = useQuery({
    queryKey: ['billing-sales-invoices', querySearch, querySearchField],
    queryFn: () => fetchSalesInvoices({ search: querySearch, search_field: querySearchField }),
    enabled: shouldFetchSales,
    staleTime: 30_000,
    placeholderData: previousData => previousData,
  })
  const rentalsQ = useQuery({
    queryKey: ['billing-rental-invoices', querySearch, querySearchField],
    queryFn: () => fetchRentalInvoices({ search: querySearch, search_field: querySearchField }),
    enabled: shouldFetchRental,
    staleTime: 30_000,
    placeholderData: previousData => previousData,
  })
  const clientQuotationsQ = useQuery({
    queryKey: ['client-sales-quotations', querySearch, page, rowsPerPage],
    queryFn: () => fetchClientSalesQuotations({
      search: querySearch,
      skip: page * rowsPerPage,
      limit: rowsPerPage,
    }),
    enabled: clientQuotationTab,
    staleTime: 30_000,
    placeholderData: previousData => previousData,
  })

  const activeBillingQueries = [
    { enabled: shouldFetchService, isLoading: serviceQ.isLoading, isFetching: serviceQ.isFetching },
    { enabled: shouldFetchService, isLoading: serviceInvoicesQ.isLoading, isFetching: serviceInvoicesQ.isFetching },
    { enabled: shouldFetchInspection, isLoading: inspectionQ.isLoading, isFetching: inspectionQ.isFetching },
    { enabled: shouldFetchSales, isLoading: salesQ.isLoading, isFetching: salesQ.isFetching },
    { enabled: shouldFetchRental, isLoading: rentalsQ.isLoading, isFetching: rentalsQ.isFetching },
    { enabled: clientQuotationTab, isLoading: clientQuotationsQ.isLoading, isFetching: clientQuotationsQ.isFetching },
  ].filter(query => query.enabled)
  const allBillingSourcesLoading = activeBillingQueries.length > 0 && activeBillingQueries.every(query => query.isLoading)
  const anyBillingSourceFetching = activeBillingQueries.some(query => query.isFetching)

  const items = useMemo<BillingItem[]>(() => {
    const serviceInvoiceItems = shouldFetchService ? (serviceInvoicesQ.data?.items || []).map((invoice): BillingItem => ({
      key: `service-invoice-${invoice.id}`,
      source: 'service',
      billingKind: 'service_invoice',
      id: invoice.id,
      facilityId: invoice.facility_id,
      number: invoice.invoice_number,
      relatedNumber: invoice.request_number || '-',
      facility: invoice.facility_name || '-',
      customer: invoice.customer_name,
      customerEmail: invoice.customer_email,
      description: invoice.notes || 'Service invoice',
      amount: Number(invoice.total_amount || 0),
      ...paidAndRefunded(invoice),
      balance: Number(invoice.balance_due || 0),
      date: invoice.issue_date || invoice.created_at,
      dueDate: invoice.due_date,
      paymentMethod: invoice.payment_method,
      billingApprovalStatus: invoice.billing_approval_status,
      approvedForBillingByName: invoice.approved_for_billing_by_name,
      approvedForBillingAt: invoice.approved_for_billing_at,
      transactions: invoiceTransactions(invoice),
      raw: invoice,
    })) : []

    const serviceItems = shouldFetchService ? (serviceQ.data || [])
      .filter(q => q.status !== 'included_in_invoice')
      .map((q): BillingItem => {
      const amount = Number(q.amount || 0)
      const paid = (q.payments || []).reduce((sum, payment) => sum + Number(payment.amount || 0), 0)
      return {
        key: `service-${q.id}`,
        source: 'service',
        billingKind: 'service_quotation',
        id: q.id,
        facilityId: (q as any).facility_id || null,
        number: q.quotation_number || `Q-${q.id}`,
        relatedNumber: q.request_number || '-',
        facility: q.facility_name || '-',
        customer: q.facility_name || '-',
        customerEmail: null,
        description: q.description || 'Service quotation',
        amount,
        paid,
        balance: Math.max(0, amount - paid),
        status: q.status,
        date: q.created_at,
        transactions: serviceTransactions(q),
        raw: q,
      }
    }) : []

    const inspectionItems = shouldFetchInspection ? (inspectionQ.data?.items || []).map((invoice): BillingItem => ({
      key: `inspection-${invoice.id}`,
      source: 'inspection',
      id: invoice.id,
      facilityId: invoice.facility_id,
      number: invoice.invoice_number,
      relatedNumber: invoice.inspection_batch_number || invoice.inspection_number || '-',
      facility: invoice.facility_name || '-',
      customer: invoice.customer_name,
      customerEmail: invoice.customer_email,
      description: invoice.inspection_batch_id
        ? `${invoice.batch_asset_count || invoice.batch_items?.length || 0} asset inspection batch`
        : invoice.inventory_part_name || 'Inspection invoice',
      amount: Number(invoice.total_amount || 0),
      ...paidAndRefunded(invoice),
      balance: Number(invoice.balance_due || 0),
      date: invoice.issue_date || invoice.created_at,
      dueDate: invoice.due_date,
      paymentMethod: invoice.payment_method,
      billingApprovalStatus: invoice.billing_approval_status,
      approvedForBillingByName: invoice.approved_for_billing_by_name,
      approvedForBillingAt: invoice.approved_for_billing_at,
      transactions: invoiceTransactions(invoice),
      raw: invoice,
    })) : []

    const salesItems = shouldFetchSales ? (salesQ.data?.items || []).map((invoice): BillingItem => ({
      key: `sales-${invoice.id}`,
      source: 'sales',
      id: invoice.id,
      facilityId: invoice.facility_id,
      number: invoice.invoice_number,
      relatedNumber: invoice.work_order || invoice.sales_quotation_number || '-',
      facility: invoice.facility_name || '-',
      customer: invoice.customer_name,
      customerEmail: invoice.customer_email,
      description: 'Sales invoice',
      amount: Number(invoice.total_amount || 0),
      ...paidAndRefunded(invoice),
      balance: Number(invoice.balance_due || 0),
      date: invoice.issue_date || invoice.created_at,
      dueDate: invoice.due_date,
      paymentMethod: invoice.payment_method,
      billingApprovalStatus: invoice.billing_approval_status,
      approvedForBillingByName: invoice.approved_for_billing_by_name,
      approvedForBillingAt: invoice.approved_for_billing_at,
      transactions: invoiceTransactions(invoice),
      raw: invoice,
    })) : []

    const rentalItems = shouldFetchRental ? (rentalsQ.data?.items || []).map((invoice): BillingItem => ({
      key: `rental-${invoice.id}`,
      source: 'rental',
      id: invoice.id,
      facilityId: invoice.facility_id,
      number: invoice.invoice_number,
      relatedNumber: invoice.rental_number || '-',
      facility: invoice.facility_name || '-',
      customer: invoice.customer_name,
      customerEmail: invoice.customer_email,
      description: 'Rental invoice',
      amount: Number(invoice.total_amount || 0),
      ...paidAndRefunded(invoice),
      balance: Number(invoice.balance_due || 0),
      date: invoice.issue_date || invoice.created_at,
      dueDate: invoice.due_date,
      paymentMethod: invoice.payment_method,
      billingApprovalStatus: invoice.billing_approval_status,
      approvedForBillingByName: invoice.approved_for_billing_by_name,
      approvedForBillingAt: invoice.approved_for_billing_at,
      transactions: invoiceTransactions(invoice),
      raw: invoice,
    })) : []

    return [...serviceInvoiceItems, ...serviceItems, ...inspectionItems, ...salesItems, ...rentalItems]
      .sort((a, b) => new Date(b.date || 0).getTime() - new Date(a.date || 0).getTime())
  }, [
    inspectionQ.data,
    rentalsQ.data,
    salesQ.data,
    serviceInvoicesQ.data,
    serviceQ.data,
    shouldFetchInspection,
    shouldFetchRental,
    shouldFetchSales,
    shouldFetchService,
  ])

  const isInitialLoading = allBillingSourcesLoading && items.length === 0
  const inspectionLoadFailed = sourceFilter === 'inspection' && inspectionQ.isError && items.length === 0

  const accountItemsByKey = useMemo(() => {
    const grouped = new Map<string, BillingItem[]>()
    items.forEach(item => {
      const key = billingAccountKey(item)
      const accountItems = grouped.get(key)
      if (accountItems) accountItems.push(item)
      else grouped.set(key, [item])
    })
    grouped.forEach(accountItems => {
      accountItems.sort((a, b) => new Date(b.date || 0).getTime() - new Date(a.date || 0).getTime())
    })
    return grouped
  }, [items])

  const filteredItems = useMemo(() => (
    inspectionServerPage ? items : items.filter(item => {
      if (sourceFilter !== 'all' && item.source !== sourceFilter) return false
      if (statusFilter === 'billing_pending' && (!requiresBillingApproval(item) || item.billingApprovalStatus !== 'pending')) return false
      if (statusFilter !== 'all' && statusFilter !== 'billing_pending' && item.raw.status !== statusFilter) return false
      if (tab === 1) return item.balance > 0 && item.status !== 'cancelled' && item.status !== 'rejected'
      if (tab === 2) return item.status === 'paid' || item.balance <= 0
      return true
    })
  ), [inspectionServerPage, items, sourceFilter, statusFilter, tab])
  const pagedItems = useMemo(() => (
    inspectionServerPage
      ? filteredItems
      : filteredItems.slice(page * rowsPerPage, (page + 1) * rowsPerPage)
  ), [filteredItems, inspectionServerPage, page, rowsPerPage])
  const paginationCount = inspectionServerPage
    ? Number(inspectionQ.data?.total || 0)
    : filteredItems.length

  useEffect(() => {
    setPage(0)
  }, [sourceFilter, statusFilter, tab, search, searchField])

  const handleSearchFieldChange = (value: string) => {
    const next = new URLSearchParams(searchParams)
    if (value === 'all') next.delete('search_field')
    else next.set('search_field', value)
    setPage(0)
    setSearchParams(next, { replace: true })
  }

  const totals = useMemo(() => {
    if (inspectionServerPage && inspectionQ.data?.summary) {
      return inspectionQ.data.summary
    }
    const outstanding = items.filter(item => item.balance > 0).reduce((sum, item) => sum + item.balance, 0)
    const paid = items.reduce((sum, item) => sum + item.paid, 0)
    return { outstanding, paid, total: items.reduce((sum, item) => sum + item.amount, 0), count: items.length }
  }, [inspectionQ.data?.summary, inspectionServerPage, items])

  const invalidateBilling = () => Promise.all([
    queryClient.invalidateQueries({ queryKey: ['bulk-invoice-memberships'] }),
    queryClient.invalidateQueries({ queryKey: ['bulk-invoices'] }),
    queryClient.invalidateQueries({ queryKey: ['bulk-invoice'] }),
    queryClient.invalidateQueries({ queryKey: ['billing-service-quotations'] }),
    queryClient.invalidateQueries({ queryKey: ['billing-service-invoices'] }),
    queryClient.invalidateQueries({ queryKey: ['billing-inspection-invoices'] }),
    queryClient.invalidateQueries({ queryKey: ['billing-sales-invoices'] }),
    queryClient.invalidateQueries({ queryKey: ['billing-rental-invoices'] }),
    queryClient.invalidateQueries({ queryKey: ['billing-quotations'] }),
    queryClient.invalidateQueries({ queryKey: ['sales-invoices'] }),
    queryClient.invalidateQueries({ queryKey: ['rental-invoices'] }),
    queryClient.invalidateQueries({ queryKey: ['inspection-quotations'] }),
    queryClient.invalidateQueries({ queryKey: ['service-invoices'] }),
    queryClient.invalidateQueries({ queryKey: ['service-request'] }),
  ])

  const requestAuthorizationMut = useMutation({
    mutationFn: ({ item }: { item: BillingItem }) => requestQuotationAuthorization(item.id),
    onSuccess: async (_, variables) => {
      await invalidateBilling()
      toast.success('Authorization request sent to the facility')
      publishBillingActivity(variables.item, 'Payment authorization requested from the facility.')
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Could not request authorization'),
  })

  const decideAuthorizationMut = useMutation({
    mutationFn: ({ item }: { item: BillingItem }) => decideQuotationAuthorization(item.id, {
      decision: authorizationDecision,
      channel: authorizationChannel,
      authorized_by_user_id: authorizationChannel === 'phone' ? Number(phoneAuthorizerId) : undefined,
      notes: authorizationNotes.trim() || undefined,
    }),
    onSuccess: async (_, variables) => {
      await invalidateBilling()
      toast.success(authorizationDecision === 'authorized' ? 'Quotation authorized' : 'Authorization declined')
      publishBillingActivity(
        variables.item,
        authorizationDecision === 'authorized' ? 'Quotation payment authorized.' : 'Quotation authorization declined.',
      )
      closeAuthorizationDialog()
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Could not save authorization decision'),
  })

  // A card payment went through Square: the invoice, its ledger and documents changed.
  const onCardPaid = (item: BillingItem) => {
    closePayDialog()
    void Promise.all([
      invalidateBilling(),
      queryClient.invalidateQueries({ queryKey: ['billing-payment-proof-queue'] }),
      queryClient.invalidateQueries({ queryKey: ['invoice-payment-evidence'] }),
      queryClient.invalidateQueries({ queryKey: ['service-invoice-document'] }),
    ])
    publishBillingActivity(item, 'Card payment completed through Square.')
  }

  const markPaidMut = useMutation({
    mutationFn: ({ item }: { item: BillingItem }) => markInvoicePaid(item.id, {
      payment_method: markPaidMethod,
      reference: markPaidReference.trim() || undefined,
      notes: markPaidNotes.trim() || undefined,
    }),
    onSuccess: async (_, variables) => {
      toast.success(`${variables.item.number} marked as paid`)
      setMarkPaidItem(null)
      await Promise.all([
        invalidateBilling(),
        queryClient.invalidateQueries({ queryKey: ['billing-payment-proof-queue'] }),
        queryClient.invalidateQueries({ queryKey: ['invoice-payment-evidence'] }),
        queryClient.invalidateQueries({ queryKey: ['service-invoice-document'] }),
      ])
      publishBillingActivity(variables.item, 'Invoice marked as paid by a Super Admin.')
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Could not mark the invoice as paid'),
  })

  const paymentProofMut = useMutation({
    mutationFn: async ({ item, amount, method, notes, file }: { item: BillingItem; amount: number; method: string; notes?: string; file: File }) => {
      if (item.source === 'service' && item.billingKind !== 'service_invoice') {
        return submitQuotationPaymentProof(item.id, { amount, payment_method: method, notes, file })
      }
      return submitInvoicePaymentProof(item.id, { amount, payment_method: method, notes, file })
    },
    onSuccess: async (_, variables) => {
      toast.success('Payment proof submitted for Admin review; no balance was changed')
      closePayDialog()
      await Promise.all([
        invalidateBilling(),
        queryClient.invalidateQueries({ queryKey: ['billing-payment-proof-queue'] }),
        queryClient.invalidateQueries({ queryKey: ['invoice-payment-evidence'] }),
      ])
      publishBillingActivity(variables.item, 'Payment proof submitted for review.')
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Failed to submit payment proof'),
  })

  const reviewProofMut = useMutation({
    mutationFn: async ({ proof, decision, notes }: { proof: PaymentProof; decision: 'approve' | 'reject'; notes?: string }) => {
      if (decision === 'reject' && !notes?.trim()) throw new Error('Enter a rejection reason')
      if (proof.service_quotation_id) {
        return decision === 'approve'
          ? approveQuotationPaymentProof(proof.id, notes)
          : rejectQuotationPaymentProof(proof.id, notes || '')
      }
      return decision === 'approve'
        ? approveInvoicePaymentProof(proof.id, notes)
        : rejectInvoicePaymentProof(proof.id, notes || '')
    },
    onSuccess: async (_, variables) => {
      toast.success(variables.decision === 'approve' ? 'Payment proof approved and financial records updated' : 'Payment proof rejected; no balance was changed')
      await Promise.all([
        invalidateBilling(),
        queryClient.invalidateQueries({ queryKey: ['billing-payment-proof-queue'] }),
        queryClient.invalidateQueries({ queryKey: ['invoice-payment-evidence'] }),
      ])
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || err.message || 'Could not review payment proof'),
  })

  const retryProofOcrMut = useMutation({
    mutationFn: (proofId: number) => retryPaymentProofOcr(proofId),
    onSuccess: async () => {
      toast.success('Payment proof queued for a fresh OCR scan')
      await queryClient.invalidateQueries({ queryKey: ['billing-payment-proof-queue'] })
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Could not retry payment-proof OCR'),
  })

  const approveBillingMut = useMutation({
    mutationFn: (item: BillingItem) => approveInvoiceForBilling(item.id),
    onSuccess: async (approval, item) => {
      await invalidateBilling()
      toast.success(`${approval.invoice_number} is approved and available for payment`)
      publishBillingActivity(item, 'Invoice approved and made available for payment.')
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Could not approve invoice for billing'),
  })

  const invoiceEditMut = useMutation({
    mutationFn: async ({ item, data }: { item: BillingItem; data: PrintableInvoiceEditPayload }) => {
      const amountPaid = data.amount_paid === undefined ? undefined : Number(data.amount_paid || 0)
      const commonPayload = {
        customer_name: data.customer_name,
        customer_email: data.customer_email || undefined,
        customer_phone: data.customer_phone || null,
        customer_address: data.customer_address || null,
        subtotal: data.subtotal,
        tax_amount: data.tax_amount,
        discount_amount: data.discount_amount,
        total_amount: data.total_amount,
        ...(amountPaid !== undefined ? { amount_paid: amountPaid } : {}),
        issue_date: data.issue_date || undefined,
        due_date: data.due_date || undefined,
        status: data.status,
        notes: data.notes || undefined,
        document_notes: data.document_notes ?? undefined,
        line_items: data.line_items,
        labels: data.labels,
        summary_rows: data.summary_rows,
        ...(data.edit_reason ? { edit_reason: data.edit_reason } : {}),
      }

      if (item.source === 'sales') {
        return updateSalesInvoice(item.id, { ...commonPayload, payment_method: data.payment_method || null } as any)
      }
      if (item.source === 'rental') {
        return updateRentalInvoice(item.id, {
          ...commonPayload,
          payment_method: data.payment_method || null,
          tax_overridden: Boolean(data.tax_overridden),
        } as any)
      }
      if (item.source === 'service' && item.billingKind === 'service_invoice') {
        return updateServiceInvoice(item.id, { ...commonPayload, payment_method: data.payment_method || null })
      }
      return updateInspectionInvoice(item.id, { ...commonPayload, payment_method: data.payment_method || null } as any)
    },
    onSuccess: async (updatedInvoice, variables) => {
      await invalidateBilling()
      setEditItem(null)
      const due = Math.max(0, Number(updatedInvoice.amount_paid || 0) - Number(updatedInvoice.refunded_amount || 0) - Number(updatedInvoice.total_amount || 0))
      toast.success(
        due > 0
          ? `Invoice updated; ${money(due)} is due back to the customer. Use Record Refund.`
          : requiresBillingApproval(variables.item) && updatedInvoice.billing_approval_status === 'pending'
            ? 'Invoice updated; billing approval is required'
            : 'Invoice updated',
      )
      publishBillingActivity(variables.item, 'Invoice details updated.')
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Failed to update invoice'),
  })

  const refundMut = useMutation({
    mutationFn: ({ item, amount, method, notes }: { item: BillingItem; amount: number; method: string; notes: string }) => {
      const data = { amount, payment_method: method || undefined, notes: notes || undefined }
      if (item.source === 'sales') return refundSalesInvoice(item.id, data)
      if (item.source === 'rental') return refundRentalInvoice(item.id, data)
      return refundBillingInvoice(item.id, data)
    },
    onSuccess: async (_result, variables) => {
      await invalidateBilling()
      setRefundItem(null)
      toast.success(refundGoesToCard(refundTransactions(variables.item), variables.method)
        ? `${money(variables.amount)} refunded to the card and recorded`
        : `${money(variables.amount)} refund recorded in the invoice ledger`)
      publishBillingActivity(variables.item, `Refund of ${money(variables.amount)} recorded.`)
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Could not record the refund'),
  })

  const versionsQ = useQuery({
    queryKey: ['invoice-revisions', versionsItem?.id],
    queryFn: () => fetchInvoiceRevisions(versionsItem!.id),
    enabled: Boolean(versionsItem),
  })

  const openRefund = (item: BillingItem) => {
    const due = refundDue(item)
    setRefundForm({ amount: (due > 0 ? due : item.paid).toFixed(2), payment_method: '', notes: due > 0 ? 'Refund due after the invoice was changed' : '' })
    setRefundItem(item)
  }

  // An invoice as it was when paid, from its kept copy: shown and printed with the standard layout.
  const versionBillingItem = (item: BillingItem, revision: InvoiceRevision): BillingItem => {
    const raw = revision.snapshot as any
    return {
      ...item,
      number: raw.invoice_number || item.number,
      customer: raw.customer_name || item.customer,
      customerEmail: raw.customer_email ?? item.customerEmail,
      amount: Number(raw.total_amount || 0),
      ...paidAndRefunded(raw),
      balance: Number(raw.balance_due || 0),
      date: raw.issue_date || raw.created_at || item.date,
      dueDate: raw.due_date ?? item.dueDate,
      paymentMethod: raw.payment_method ?? item.paymentMethod,
      transactions: invoiceTransactions(raw),
      raw,
    }
  }

  const resetPayForm = () => {
    setPayMethod('credit_card')
    setAchChoice('ach')
    setPayAmount('')
    setPayNotes('')
    setPayBankName('')
    setPayAcctLast4('')
    setPayRoutingLast4('')
    setPayProofFile(null)
  }

  const closePayDialog = () => {
    setPayOpen(null)
    resetPayForm()
  }

  const openPayment = (item: BillingItem) => {
    if (requiresBillingApproval(item) && item.billingApprovalStatus !== 'approved') {
      toast.info('Approve this invoice for billing before recording payment')
      return
    }
    setPayOpen(item)
    setPayAmount(String(Math.max(0, item.balance || item.amount).toFixed(2)))
  }

  const openActions = (event: React.MouseEvent<HTMLElement>, item: BillingItem) => {
    setActionAnchor(event.currentTarget)
    setActionItem(item)
  }

  const closeActions = () => {
    setActionAnchor(null)
    setActionItem(null)
  }

  const closeAuthorizationDialog = () => {
    setAuthorizationItem(null)
    setAuthorizationChannel('self_service')
    setAuthorizationDecision('authorized')
    setPhoneAuthorizerId('')
    setAuthorizationNotes('')
  }

  const openAuthorizationDialog = (item: BillingItem, channel: 'self_service' | 'phone') => {
    setAuthorizationItem(item)
    setAuthorizationChannel(channel)
    setAuthorizationDecision('authorized')
    setPhoneAuthorizerId('')
    setAuthorizationNotes('')
  }

  const hydrateInspectionBillingItem = async (item: BillingItem): Promise<BillingItem> => {
    if (item.source !== 'inspection') return item
    try {
      const detail = await queryClient.fetchQuery({
        queryKey: ['inspection-quotation-detail', item.id],
        queryFn: () => fetchInspectionQuotations({ invoice_id: item.id, limit: 1 }),
        staleTime: 30_000,
      })
      const invoice = detail.items[0]
      if (!invoice) return item
      return {
        ...item,
        facilityId: invoice.facility_id,
        number: invoice.invoice_number,
        relatedNumber: invoice.inspection_batch_number || invoice.inspection_number || '-',
        facility: invoice.facility_name || '-',
        customer: invoice.customer_name,
        customerEmail: invoice.customer_email,
        description: invoice.inspection_batch_id
          ? `${invoice.batch_asset_count || invoice.batch_items?.length || 0} asset inspection batch`
          : invoice.inventory_part_name || 'Inspection invoice',
        amount: Number(invoice.total_amount || 0),
        ...paidAndRefunded(invoice),
        balance: Number(invoice.balance_due || 0),
        date: invoice.issue_date || invoice.created_at,
        dueDate: invoice.due_date,
        paymentMethod: invoice.payment_method,
        billingApprovalStatus: invoice.billing_approval_status,
        approvedForBillingByName: invoice.approved_for_billing_by_name,
        approvedForBillingAt: invoice.approved_for_billing_at,
        transactions: invoiceTransactions(invoice),
        raw: invoice,
      }
    } catch {
      toast.error('Could not load the full inspection invoice')
      return item
    }
  }

  const viewBillingItem = async (item: BillingItem) => {
    setViewItem(await hydrateInspectionBillingItem(item))
  }

  const handlePay = () => {
    if (!payOpen) return
    const amount = Number(payAmount)
    if (!amount || amount <= 0) {
      toast.error('Enter a valid payment amount')
      return
    }
    const actualMethod = payMethod === 'ach' ? achChoice : payMethod
    const notes = payNotes || undefined
    // A card payment is made in the card form itself, through Square.
    if (actualMethod === 'credit_card') return
    if (!payProofFile) {
      toast.error('Upload the cheque or ACH payment proof before submitting')
      return
    }
    paymentProofMut.mutate({ item: payOpen, amount, method: actualMethod, notes, file: payProofFile })
  }

  const paying = paymentProofMut.isPending

  const printableItem = (item: BillingItem | null) => {
    if (!item) return null
    const base = {
      invoice_number: item.number,
      invoice_type: item.source,
      reference_number: item.relatedNumber,
      customer_name: item.customer,
      customer_email: item.customerEmail,
      customer_phone: (item.raw as any).customer_phone || null,
      customer_address: (item.raw as any).customer_address || null,
      facility_name: item.facility,
      subtotal: Number((item.raw as any).subtotal ?? item.amount ?? 0),
      tax_amount: Number((item.raw as any).tax_amount || 0),
      discount_amount: Number((item.raw as any).discount_amount || 0),
      total_amount: Number(item.amount || 0),
      // As recorded, before refunds: the editor saves these two back.
      amount_paid: Number((item.paid + (item.refunded || 0)).toFixed(2)),
      status: String(item.raw.status || ''),
      refunded_amount: item.refunded,
      refund_status: (item.raw as InvoiceRefunds).refund_status,
      refunds: (item.raw as InvoiceRefunds).refunds,
      balance_due: Number(item.balance || 0),
      issue_date: item.date,
      due_date: item.dueDate,
      payment_method: item.paymentMethod,
      // Its description; Billing's stand-ins ("Sales invoice") describe nothing.
      notes: PLACEHOLDER_DESCRIPTIONS.has(item.description) ? null : item.description,
      // The Notes box: a service quotation's own notes, an invoice's for its customer.
      document_notes: item.source === 'service' && item.billingKind === 'service_quotation'
        ? (item.raw as ServiceRequestQuotationList).notes
        : (item.raw as any).document_notes,
      labels: (item.raw as any).labels || null,
      summary_rows: (item.raw as any).summary_rows || [],
      // Added when the invoice was paid by card; already part of its total.
      card_fee_amount: Number((item.raw as any).card_fee_amount || 0),
      card_fee_label: 'Card processing fee',
    }
    if (item.source === 'service' && item.billingKind === 'service_invoice') {
      const invoice = item.raw as ServiceInvoice
      const laborLine = invoice.line_items?.find(l => l.description?.startsWith('Service labor'))
      const travelLine = invoice.line_items?.find(l => l.description === 'Travel Charges')
      const serviceCallLine = invoice.line_items?.find(l => l.description === 'Service Fee')
      return {
        ...base,
        labels: { serviceCharges: 'Service Fee', ...(base.labels || {}) },
        ...(Number(serviceCallLine?.total_amount || 0) > 0 ? { service_charges: Number(serviceCallLine!.total_amount) } : {}),
        ...(Number(laborLine?.total_amount || 0) > 0 ? { labor_fees: Number(laborLine!.total_amount) } : {}),
        ...(Number(travelLine?.total_amount || 0) > 0 ? { travel_charges: Number(travelLine!.total_amount) } : {}),
      }
    }
    if (item.source === 'service' && item.billingKind === 'service_quotation') {
      // Card fees were charged on top of the quotation: shown as on an invoice, in its total and in what was paid.
      const cardFee = Number(((item.raw as ServiceRequestQuotationList).payments || [])
        .filter(payment => payment.status === 'completed')
        .reduce((sum, payment) => sum + Number(payment.card_fee_amount || 0), 0)
        .toFixed(2))
      return cardFee > 0
        ? {
            ...base,
            card_fee_amount: cardFee,
            total_amount: Number((base.total_amount + cardFee).toFixed(2)),
            amount_paid: Number((base.amount_paid + cardFee).toFixed(2)),
          }
        : base
    }
    if (item.source === 'inspection') {
      const invoice = item.raw as InspectionInvoice
      return {
        ...base,
        ...(Number(invoice.travel_charges || 0) > 0 ? { travel_charges: Number(invoice.travel_charges) } : {}),
        ...(Number(invoice.service_charges || 0) > 0 ? { service_charges: Number(invoice.service_charges) } : {}),
      }
    }
    return base
  }

  const serviceLineUnitLabel = (description: string, condition?: string | null): string => {
    if (/travel/i.test(description)) return 'Miles'
    if (/labor/i.test(description) || condition === 'labor') return 'Hours'
    if (condition === 'part') return 'Qty'
    return 'Qty'
  }

  const normalizeCustomLineItems = (rows?: any[] | null, fallbackNumber?: string): PrintableLineItem[] => (
    (rows || []).map((line, index) => ({
      item_number: line.item_number || line.part_number || fallbackNumber || `ITEM-${index + 1}`,
      serial_number: line.serial_number || null,
      description: line.description || line.part_description || 'Invoice item',
      quantity: Number(line.quantity || 0),
      unit_price: Number(line.unit_price || 0),
      shipping_fee: Number(line.shipping_fee || 0),
      setup_fee: Number(line.setup_fee || 0),
      condition: line.condition || line.item_type || null,
      total_amount: Number(line.total_amount ?? line.total ?? 0),
      item_kind: line.item_kind || null,
      unitLabel: line.unitLabel,
      custom_cells: Array.isArray(line.custom_cells) ? line.custom_cells : [],
    }))
  )

  const printableLineItems = (item: BillingItem | null): PrintableLineItem[] => {
    if (!item) return []
    if (item.source === 'service' && item.billingKind === 'service_invoice') {
      const invoice = item.raw as ServiceInvoice
      if (invoice.line_items?.length) {
        return invoice.line_items.map(line => ({
          item_number: line.item_number || item.relatedNumber || item.number,
          description: line.description,
          quantity: Number(line.quantity || 0),
          unit_price: Number(line.unit_price || 0),
          shipping_fee: Number(line.shipping_fee || 0),
          setup_fee: Number(line.setup_fee || 0),
          condition: line.condition,
          total_amount: Number(line.total_amount || 0),
          unitLabel: serviceLineUnitLabel(line.description, line.condition),
          custom_cells: Array.isArray((line as any).custom_cells) ? (line as any).custom_cells : [],
        }))
      }
    }
    if (item.source === 'service' && item.billingKind !== 'service_invoice') {
      const quotation = item.raw as ServiceRequestQuotationList
      if (quotation.line_items?.length) {
        return quotation.line_items.map(line => ({
          item_number: quotation.quotation_number,
          description: line.description,
          quantity: Number(line.quantity || 0),
          unit_price: Number(line.unit_price || 0),
          shipping_fee: 0,
          setup_fee: 0,
          condition: line.item_type,
          total_amount: Number(line.total || 0),
        }))
      }
    }
    if (item.source === 'inspection') {
      const invoice = item.raw as InspectionInvoice
      const customRows = normalizeCustomLineItems((invoice as any).line_items, item.number)
      if (customRows.length) return customRows
      if (invoice.inspection_batch_id && invoice.batch_items?.length) {
        const assetRows: PrintableLineItem[] = invoice.batch_items.map(line => ({
          item_number: line.inspection_number,
          description: line.asset_name || 'Inspection asset',
          quantity: 1,
          unit_price: Number(line.subtotal || 0),
          shipping_fee: 0,
          setup_fee: 0,
          condition: line.serial_number || line.asset_tag || null,
          total_amount: Number(line.subtotal || 0),
        }))
        // The batch's travel cost, billed once. Its item number is how the server
        // finds it again: editing this row in Billing changes the batch's travel cost.
        const travel = Number(invoice.travel_cost || 0)
        return travel > 0
          ? [...assetRows, { item_number: 'TRAVEL', description: 'Travel Cost', quantity: 1, unit_price: travel, shipping_fee: 0, setup_fee: 0, condition: null, total_amount: travel }]
          : assetRows
      }
      const baseAmount = Number((invoice as any).subtotal || item.amount || 0)
      const rows: PrintableLineItem[] = [{
        item_number: item.relatedNumber || item.number,
        description: item.description,
        quantity: 1,
        unit_price: baseAmount,
        shipping_fee: 0,
        setup_fee: 0,
        condition: null,
        total_amount: baseAmount,
      }]
      if (Number(invoice.travel_charges || 0) > 0) {
        rows.push({
          item_number: item.relatedNumber || item.number,
          description: 'Travel Charges',
          quantity: 1,
          unit_price: Number(invoice.travel_charges),
          shipping_fee: 0,
          setup_fee: 0,
          condition: null,
          total_amount: Number(invoice.travel_charges),
        })
      }
      if (Number(invoice.service_charges || 0) > 0) {
        rows.push({
          item_number: item.relatedNumber || item.number,
          description: 'Service Charges',
          quantity: 1,
          unit_price: Number(invoice.service_charges),
          shipping_fee: 0,
          setup_fee: 0,
          condition: null,
          total_amount: Number(invoice.service_charges),
        })
      }
      return rows
    }
    if (item.source === 'sales') {
      const invoice = item.raw as SalesInvoice
      const customRows = normalizeCustomLineItems((invoice as any).line_items, item.number)
      if (customRows.length) return customRows
    }
    if (item.source === 'rental') {
      const invoice = item.raw as RentalInvoice
      const customRows = normalizeCustomLineItems((invoice as any).line_items, item.number)
      if (customRows.length) return customRows
    }
    return [{
      item_number: item.relatedNumber || item.number,
      description: item.description,
      quantity: 1,
      unit_price: Number(item.amount || 0),
      shipping_fee: 0,
      setup_fee: 0,
      condition: null,
      total_amount: Number(item.amount || 0),
    }]
  }

  const printablePaidQuotations = (item: BillingItem | null): PrintablePaidQuotation[] => {
    if (!item || item.source !== 'service' || item.billingKind !== 'service_invoice') return []
    const invoice = item.raw as ServiceInvoice
    return (invoice.paid_quotations || []).map(quotation => ({
      id: quotation.id,
      quotation_number: quotation.quotation_number,
      description: quotation.description,
      amount: Number(quotation.amount || 0),
      paid_amount: Number(quotation.paid_amount || 0),
      paid_at: quotation.paid_at,
      payment_method: quotation.payment_method,
      reference_number: quotation.reference_number,
      line_items: (quotation.line_items || []).map(line => ({
        description: line.description,
        quantity: Number(line.quantity || 0),
        unit_price: Number(line.unit_price || 0),
        total: Number(line.total || 0),
        item_type: line.item_type,
      })),
    }))
  }

  const printableLedgerTransactions = (item: BillingItem | null): PrintableLedgerTransaction[] => {
    if (!item) return []
    return (accountItemsByKey.get(billingAccountKey(item)) || [item])
      .flatMap(other => (other.transactions || []).map((transaction, index) => ({
        id: transaction.id || index,
        invoice_id: transaction.invoice_id,
        invoice_number: other.number,
        transaction_type: transaction.transaction_type,
        amount: Number(transaction.amount || 0),
        payment_method: transaction.payment_method,
        reference_number: transaction.reference_number,
        description: transaction.description,
        created_by_name: transaction.created_by_name,
        created_at: transaction.created_at || other.date || new Date().toISOString(),
      })))
      .sort((a, b) => new Date(a.created_at).getTime() - new Date(b.created_at).getTime())
  }

  return (
    <Box className="page-enter" sx={{ maxWidth: 1500, mx: 'auto' }}>
      <PageHeader
        title="Billing & Payments"
        subtitle="One payment workflow for service, inspection, sales and rental billing"
        icon={<PaymentIcon />}
      />
      <Box sx={{ mb: 2 }}>
          <Box sx={{ display: 'grid', gridTemplateColumns: { xs: 'repeat(2, minmax(0, 1fr))', md: 'repeat(4, minmax(0, 1fr))' }, gap: 1 }}>
            <Kpi label="Outstanding" value={money(totals.outstanding)} color="#DC2626" />
            <Kpi label="Paid" value={money(totals.paid)} color="#059669" />
            <Kpi label="Total" value={money(totals.total)} color="#6550BD" />
            <Kpi label="Records" value={String(totals.count)} color="#344054" />
          </Box>
      </Box>

      <Card sx={{ mb: 3, p: 2, display: 'flex', alignItems: 'center', gap: 2, flexWrap: 'wrap', borderRadius: '24px', border: '1px solid #EEF0F6', boxShadow: '0 14px 34px rgba(16,24,40,0.07)' }}>
        <FilterListIcon sx={{ color: '#6B7280' }} />
        <SearchFieldSelect
          value={searchField}
          options={BILLING_SEARCH_FIELDS}
          onChange={handleSearchFieldChange}
          ariaLabel="Billing search field"
          sx={{ minWidth: 175 }}
        />
        <DebouncedSearchField
          key={`billing-${billingSearchSeed}`}
          defaultValue={search}
          delay={350}
          onDebouncedChange={applyBillingSearch}
          size="small"
          placeholder={`Search ${BILLING_SEARCH_FIELDS.find((field) => field.value === searchField)?.label.toLowerCase() || 'billing'}...`}
          sx={{ minWidth: 260 }}
        />
        {anyBillingSourceFetching && !isInitialLoading && (
          <CircularProgress size={18} thickness={5} sx={{ color: '#6550BD' }} />
        )}
        <Typography sx={{ fontWeight: 700, color: '#374151', fontSize: '0.9rem' }}>Source:</Typography>
        {(['all', 'service', 'inspection', 'sales', 'rental'] as const).map(source => (
          <Chip
            key={source}
            label={source === 'all' ? 'All' : SOURCE_LABEL[source]}
            onClick={() => setSourceFilter(source)}
            sx={{ fontWeight: 700, cursor: 'pointer', bgcolor: sourceFilter === source ? '#6550BD' : '#F3F4F6', color: sourceFilter === source ? '#fff' : '#374151' }}
          />
        ))}
        <Divider flexItem orientation="vertical" sx={{ mx: 1 }} />
        <Typography sx={{ fontWeight: 700, color: '#374151', fontSize: '0.9rem' }}>Status:</Typography>
        {[
          'all',
          ...(canApproveBilling ? ['billing_pending'] : []),
          'pending',
          'partially_paid',
          'paid',
          'overdue',
          'approved',
        ].map(status => (
          <Chip
            key={status}
            label={status === 'all' ? 'All' : status === 'billing_pending' ? 'Pending Approval' : methodLabel(status)}
            onClick={() => setStatusFilter(status)}
            sx={{ fontWeight: 700, cursor: 'pointer', bgcolor: statusFilter === status ? '#6550BD' : '#F3F4F6', color: statusFilter === status ? '#fff' : '#374151' }}
          />
        ))}
        {canApproveBilling && (
          <Chip
            icon={<AttachFileIcon />}
            label="Review payment proofs"
            onClick={() => setProofQueueOpen(true)}
            sx={{ ml: 'auto', fontWeight: 600, cursor: 'pointer', bgcolor: '#FFF7ED', color: '#C2410C', border: '1px solid #FED7AA' }}
          />
        )}
        {canApproveBilling && (
          <Chip
            icon={<MoveToInboxRoundedIcon sx={{ color: '#fff !important' }} />}
            label="Bulk invoices"
            onClick={() => setBulkDialog({})}
            data-bulk-invoices
            sx={{ fontWeight: 600, cursor: 'pointer', color: '#fff', background: '#6550BD', '&:hover': { opacity: 0.92 } }}
          />
        )}
      </Card>

      <Card sx={{ borderRadius: '24px', border: '1px solid #EEF0F6', overflow: 'hidden', boxShadow: '0 18px 45px rgba(16,24,40,0.08)' }}>
        <Tabs value={tab} onChange={(_, value) => setTab(value)} sx={{ px: 2, borderBottom: '1px solid #EEF0F6', '& .Mui-selected': { color: '#6550BD !important', fontWeight: 700 } }}>
          <Tab label="All Billing" />
          <Tab label="Outstanding" />
          <Tab label="Paid" />
          {isFacilityBillingUser && <Tab label="Quotations" />}
        </Tabs>
        {clientQuotationTab ? (
          <>
            <TableContainer className="list-scroll-panel">
              <Table stickyHeader sx={{ tableLayout: 'fixed', minWidth: 900 }}>
                <TableHead>
                  <TableRow sx={{ bgcolor: '#F9FAFB' }}>
                    <TableCell sx={{ fontWeight: 700 }}>Quotation #</TableCell>
                    <TableCell sx={{ fontWeight: 700 }}>Facility</TableCell>
                    <TableCell sx={{ fontWeight: 700 }}>Type</TableCell>
                    <TableCell sx={{ fontWeight: 700 }} align="right">Amount</TableCell>
                    <TableCell sx={{ fontWeight: 700 }}>Status</TableCell>
                    <TableCell sx={{ fontWeight: 700 }}>Sent</TableCell>
                    <TableCell sx={{ fontWeight: 700 }} align="center">Action</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {clientQuotationsQ.isLoading ? Array.from({ length: 5 }).map((_, index) => (
                    <TableRow key={index}>{Array.from({ length: 7 }).map((__, cell) => <TableCell key={cell}><Skeleton /></TableCell>)}</TableRow>
                  )) : (clientQuotationsQ.data?.items || []).length === 0 ? (
                    <TableRow><TableCell colSpan={7} align="center" sx={{ py: 6, color: '#6B7280', fontWeight: 600 }}>No quotations have been sent to you.</TableCell></TableRow>
                  ) : (clientQuotationsQ.data?.items || []).map(item => {
                    const quote = item.quotation
                    const chip = STATUS_CHIP[quote.status] || STATUS_CHIP.pending
                    return (
                      <TableRow key={`${quote.id}-${item.recipient.id}`} hover>
                        <TableCell>
                          <Button
                            onClick={() => navigate(`/quotation/account/${quote.id}`)}
                            sx={{ p: 0, minWidth: 0, fontWeight: 600, textTransform: 'none', fontFamily: 'monospace' }}
                          >
                            {quote.quotation_number}
                          </Button>
                        </TableCell>
                        <TableCell sx={{ fontWeight: 700 }}>{quote.facility_name || quote.customer_name}</TableCell>
                        <TableCell sx={{ textTransform: 'capitalize' }}>{quote.quotation_type.replace(/_/g, ' ')}</TableCell>
                        <TableCell align="right" sx={{ fontWeight: 600 }}>{money(quote.total_amount)}</TableCell>
                        <TableCell>
                          <Chip
                            size="small"
                            label={methodLabel(quote.status)}
                            sx={{ bgcolor: chip.bg, color: chip.color, fontWeight: 600 }}
                          />
                        </TableCell>
                        <TableCell>{formatDate(quote.sent_at)}</TableCell>
                        <TableCell align="center">
                          <Button
                            startIcon={<VisibilityOutlinedIcon />}
                            variant="outlined"
                            onClick={() => navigate(`/quotation/account/${quote.id}`)}
                            sx={{ borderRadius: '10px', fontWeight: 600, textTransform: 'none' }}
                          >
                            View & Respond
                          </Button>
                        </TableCell>
                      </TableRow>
                    )
                  })}
                </TableBody>
              </Table>
            </TableContainer>
            <TablePagination
              component="div"
              count={Number(clientQuotationsQ.data?.total || 0)}
              page={page}
              onPageChange={(_, nextPage) => setPage(nextPage)}
              rowsPerPage={rowsPerPage}
              rowsPerPageOptions={[rowsPerPage]}
              labelDisplayedRows={({ from, to, count }) => `${from}-${to} of ${count}`}
            />
          </>
        ) : (
          <>
        <TableContainer className="list-scroll-panel">
          <Table stickyHeader sx={{ tableLayout: 'fixed', minWidth: 1340 }}>
            <colgroup>
              <col style={{ width: 150 }} />
              <col style={{ width: 140 }} />
              <col style={{ width: 140 }} />
              <col style={{ width: 280 }} />
              <col style={{ width: 110 }} />
              <col style={{ width: 140 }} />
              <col style={{ width: 120 }} />
              <col style={{ width: 170 }} />
              <col style={{ width: 140 }} />
              <col style={{ width: 100 }} />
            </colgroup>
            <TableHead>
              <TableRow sx={{ bgcolor: '#F9FAFB' }}>
                <TableCell sx={{ fontWeight: 700 }}>Type</TableCell>
                <TableCell sx={{ fontWeight: 700 }}>Billing #</TableCell>
                <TableCell sx={{ fontWeight: 700 }}>Related #</TableCell>
                <TableCell sx={{ fontWeight: 700 }}>Facility / Customer</TableCell>
                <TableCell sx={{ fontWeight: 700 }} align="right">Total</TableCell>
                <TableCell sx={{ fontWeight: 700 }} align="right">Paid</TableCell>
                <TableCell sx={{ fontWeight: 700 }} align="right">Balance</TableCell>
                <TableCell sx={{ fontWeight: 700 }}>Status</TableCell>
                <TableCell sx={{ fontWeight: 700, pl: 3, pr: 2 }}>Due</TableCell>
                <TableCell sx={{ fontWeight: 700, px: 1.5 }} align="center">Actions</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {isInitialLoading ? Array.from({ length: 5 }).map((_, index) => (
                <TableRow key={index}>{Array.from({ length: 10 }).map((__, cell) => <TableCell key={cell}><Skeleton /></TableCell>)}</TableRow>
              )) : inspectionLoadFailed ? (
                <TableRow>
                  <TableCell colSpan={10} sx={{ py: 4 }}>
                    <Alert
                      severity="error"
                      action={<Button color="inherit" size="small" onClick={() => inspectionQ.refetch()}>Retry</Button>}
                      sx={{ borderRadius: '14px', alignItems: 'center' }}
                    >
                      Inspection invoices could not be loaded. Retry the request or contact support if it continues.
                    </Alert>
                  </TableCell>
                </TableRow>
              ) : filteredItems.length === 0 ? (
                <TableRow><TableCell colSpan={10} align="center" sx={{ py: 6, color: '#6B7280', fontWeight: 600 }}>No billing records found.</TableCell></TableRow>
              ) : pagedItems.map(item => {
                const expanded = expandedKey === item.key
                const chip = STATUS_CHIP[item.status] || STATUS_CHIP.pending
                const accountItems = accountItemsByKey.get(billingAccountKey(item)) || [item]
                return (
                  <Fragment key={item.key}>
                    <ContextTableRow
                      key={item.key}
                      recordKey={`billing-${item.key}`}
                      recordLabel={item.number}
                      hover
                    >
                      <TableCell>
                        <Tooltip title={billingTypeLabel(item)} arrow placement="top">
                          <Chip
                            label={billingTypeLabel(item)}
                            sx={{
                              maxWidth: 126,
                              bgcolor: `${SOURCE_COLOR[item.source]}16`,
                              color: SOURCE_COLOR[item.source],
                              fontWeight: 700,
                              '& .MuiChip-label': {
                                overflow: 'hidden',
                                textOverflow: 'ellipsis',
                                whiteSpace: 'nowrap',
                              },
                            }}
                          />
                        </Tooltip>
                      </TableCell>
                      <TableCell>
                        <ValueBox value={item.number} maxWidth={116} color="#4E3D9E" fontWeight={700} fontFamily="monospace" bgcolor="#F7F0FF" borderColor="#E4E0F5" onClick={() => viewBillingItem(item)} />
                        {bulkOf(item) && (
                          <Tooltip
                            arrow
                            title={bulkOf(item)!.locked
                              ? `Paid through bulk invoice ${bulkOf(item)!.bulk_number}`
                              : `Paid as part of bulk invoice ${bulkOf(item)!.bulk_number}`}
                          >
                            <Chip
                              size="small"
                              icon={<MoveToInboxRoundedIcon sx={{ fontSize: '14px !important' }} />}
                              label={bulkOf(item)!.bulk_number}
                              onClick={canApproveBilling ? () => setBulkDialog({ openNumber: bulkOf(item)!.bulk_number }) : undefined}
                              data-bulk-chip={bulkOf(item)!.bulk_number}
                              sx={{
                                mt: 0.5, height: 20, maxWidth: 124, fontSize: 10.5, fontWeight: 600,
                                bgcolor: bulkOf(item)!.locked ? '#F2F0FA' : '#ECFDF5',
                                color: bulkOf(item)!.locked ? '#4E3D9E' : '#047857',
                                cursor: canApproveBilling ? 'pointer' : 'default',
                                '& .MuiChip-label': { overflow: 'hidden', textOverflow: 'ellipsis', px: 0.75 },
                              }}
                            />
                          </Tooltip>
                        )}
                      </TableCell>
                      <TableCell>
                        <ValueBox value={item.relatedNumber} maxWidth={116} fontWeight={700} fontFamily="monospace" bgcolor="#F5F7FF" borderColor="#D8E1FF" onClick={() => viewBillingItem(item)} />
                      </TableCell>
                      <TableCell>
                        <EntityValueBox primary={item.facility} secondary={item.customer} maxWidth={290} onClick={() => viewBillingItem(item)} />
                      </TableCell>
                      <TableCell align="right" sx={{ fontWeight: 700, whiteSpace: 'nowrap', color: '#1E1B4B' }}>{money(item.amount)}</TableCell>
                      <TableCell align="right" sx={{ fontWeight: 700, color: '#059669', whiteSpace: 'nowrap' }}>
                        {money(item.paid)}
                        {Number(item.refunded || 0) > 0 && <Typography sx={{ color: '#B45309', fontSize: 11, fontWeight: 600 }}>{money(item.refunded)} refunded</Typography>}
                      </TableCell>
                      <TableCell align="right" sx={{ fontWeight: 700, color: item.balance > 0 ? '#DC2626' : '#059669', whiteSpace: 'nowrap' }}>
                        {money(item.balance)}
                        {refundDue(item) > 0 && <Typography sx={{ color: '#B45309', fontSize: 11, fontWeight: 700 }}>Refund due {money(refundDue(item))}</Typography>}
                      </TableCell>
                      <TableCell>
                        <Tooltip
                          title={
                            requiresBillingApproval(item) && item.billingApprovalStatus === 'pending'
                              ? 'Pending billing approval'
                              : requiresBillingApproval(item) && item.billingApprovalStatus === 'approved'
                                ? `Approved for billing${item.approvedForBillingByName ? ` by ${item.approvedForBillingByName}` : ''}${item.approvedForBillingAt ? ` on ${formatDate(item.approvedForBillingAt)}` : ''}`
                                : methodLabel(item.status)
                          }
                          arrow
                          placement="top"
                        >
                          <Box sx={{ display: 'grid', gap: 0.5, justifyItems: 'start' }}>
                          <Chip
                            label={methodLabel(item.status)}
                            sx={{
                              maxWidth: 138,
                              bgcolor: chip.bg,
                              color: chip.color,
                              fontWeight: 700,
                              '& .MuiChip-label': {
                                overflow: 'hidden',
                                textOverflow: 'ellipsis',
                                whiteSpace: 'nowrap',
                              },
                            }}
                          />
                          {requiresBillingApproval(item) && item.billingApprovalStatus && (
                            <Typography
                              component="span"
                              sx={{
                                color: item.billingApprovalStatus === 'approved' ? '#047857' : '#B45309',
                                fontSize: 10.5,
                                lineHeight: 1.1,
                                fontWeight: 600,
                                whiteSpace: 'nowrap',
                              }}
                            >
                              {item.billingApprovalStatus === 'approved' ? 'Billing approved' : 'Approval required'}
                            </Typography>
                          )}
                          </Box>
                        </Tooltip>
                      </TableCell>
                      <TableCell sx={{ pl: 3, pr: 2, overflow: 'hidden' }}>
                        <Tooltip title={formatDate(item.dueDate || item.date)} arrow placement="top">
                          <Typography sx={{ display: 'block', fontWeight: 600, color: '#1E1B4B', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', maxWidth: 108 }}>
                            {formatDate(item.dueDate || item.date)}
                          </Typography>
                        </Tooltip>
                      </TableCell>
                      <TableCell align="center" sx={{ px: 1.5 }}>
                        <Tooltip title="Actions" arrow>
                          <IconButton
                            size="small"
                            onClick={(event) => openActions(event, item)}
                            sx={{
                              borderRadius: '12px',
                              border: '1px solid #E4E0F5',
                              color: '#6550BD',
                              bgcolor: '#F7F0FF',
                              '&:hover': { bgcolor: '#F2F0FA' },
                            }}
                          >
                            <MoreVertIcon fontSize="small" />
                          </IconButton>
                        </Tooltip>
                      </TableCell>
                    </ContextTableRow>
                    <TableRow key={`${item.key}-details`}>
                      <TableCell colSpan={10} sx={{ py: 0, border: expanded ? undefined : 'none' }}>
                        <Collapse in={expanded} timeout="auto" unmountOnExit>
                          <BillingDetailsV2
                            item={item}
                            accountItems={accountItems}
                            onPrintLedger={openLedgerPrint}
                          />
                        </Collapse>
                      </TableCell>
                    </TableRow>
                  </Fragment>
                )
              })}
            </TableBody>
          </Table>
        </TableContainer>
        <TablePagination
          component="div"
          count={paginationCount}
          page={page}
          onPageChange={(_, nextPage) => setPage(nextPage)}
          rowsPerPage={rowsPerPage}
          rowsPerPageOptions={[rowsPerPage]}
          labelDisplayedRows={({ from, to, count }) => `${from}-${to} of ${count}`}
        />
          </>
        )}
      </Card>

      <Menu anchorEl={actionAnchor} open={Boolean(actionAnchor)} onClose={closeActions} PaperProps={ACTION_MENU_PAPER}>
        {actionItem && canApproveBilling && requiresBillingApproval(actionItem) && actionItem.billingApprovalStatus !== 'approved' && (
          <MenuItem
            sx={ACTION_MENU_ITEM}
            disabled={approveBillingMut.isPending}
            onClick={() => {
              approveBillingMut.mutate(actionItem)
              closeActions()
            }}
          >
            <ListItemIcon><TaskAltIcon fontSize="small" sx={{ color: '#047857' }} /></ListItemIcon>
            Approve for Billing
          </MenuItem>
        )}
        {actionItem && actionItem.source === 'service' && actionItem.billingKind === 'service_quotation' && canManageQuotationAuthorization
          && !['authorization_requested', 'authorized', 'paid', 'included_in_invoice', 'cancelled'].includes(actionItem.status)
          && !(actionItem.status === 'partially_paid' && (actionItem.raw as ServiceRequestQuotationList).authorizations?.some(item => ['requested', 'authorized'].includes(item.status))) && (
          <MenuItem sx={ACTION_MENU_ITEM} onClick={() => { requestAuthorizationMut.mutate({ item: actionItem }); closeActions() }}>
            <ListItemIcon><PaymentIcon fontSize="small" sx={{ color: '#B45309' }} /></ListItemIcon>
            Request Authorization
          </MenuItem>
        )}
        {actionItem && actionItem.source === 'service' && actionItem.billingKind === 'service_quotation' && actionItem.status === 'authorization_requested' && canManageQuotationAuthorization && (
          <MenuItem sx={ACTION_MENU_ITEM} onClick={() => { openAuthorizationDialog(actionItem, 'phone'); closeActions() }}>
            <ListItemIcon><CheckCircleIcon fontSize="small" sx={{ color: '#047857' }} /></ListItemIcon>
            Record Phone Decision
          </MenuItem>
        )}
        {actionItem && actionItem.source === 'service' && actionItem.billingKind === 'service_quotation' && actionItem.status === 'authorization_requested' && canSelfAuthorizeQuotation && (
          <MenuItem sx={ACTION_MENU_ITEM} onClick={() => { openAuthorizationDialog(actionItem, 'self_service'); closeActions() }}>
            <ListItemIcon><CheckCircleIcon fontSize="small" sx={{ color: '#047857' }} /></ListItemIcon>
            Review Authorization
          </MenuItem>
        )}
        {actionItem && canPay && actionItem.balance > 0
          && (!requiresBillingApproval(actionItem) || actionItem.billingApprovalStatus === 'approved')
          && (!(actionItem.source === 'service' && actionItem.billingKind === 'service_quotation') || ['authorized', 'partially_paid'].includes(actionItem.status)) && (
          <MenuItem
            sx={ACTION_MENU_ITEM}
            disabled={paymentInReview(actionItem) || inBulk(actionItem)}
            onClick={() => {
              openPayment(actionItem)
              closeActions()
            }}
          >
            <ListItemIcon><PaymentIcon fontSize="small" sx={{ color: '#6550BD' }} /></ListItemIcon>
            {inBulk(actionItem)
              ? `Pay (through ${bulkOf(actionItem)!.bulk_number})`
              : paymentInReview(actionItem) ? 'Pay (a payment is waiting for approval)' : 'Pay'}
          </MenuItem>
        )}
        {/* Invoices only: a service quotation is paid through its own authorization. */}
        {actionItem && canMarkPaid && !(actionItem.source === 'service' && actionItem.billingKind !== 'service_invoice')
          && actionItem.balance > 0 && !['paid', 'cancelled'].includes(String(actionItem.status)) && (
          <MenuItem
            sx={ACTION_MENU_ITEM}
            disabled={paymentInReview(actionItem) || inBulk(actionItem)}
            onClick={() => {
              setMarkPaidItem(actionItem)
              setMarkPaidMethod('cheque')
              setMarkPaidReference('')
              setMarkPaidNotes('')
              closeActions()
            }}
          >
            <ListItemIcon><PriceCheckIcon fontSize="small" sx={{ color: '#047857' }} /></ListItemIcon>
            {inBulk(actionItem)
              ? `Mark as Paid (through ${bulkOf(actionItem)!.bulk_number})`
              : paymentInReview(actionItem) ? 'Mark as Paid (a payment is waiting for review)' : 'Mark as Paid'}
          </MenuItem>
        )}
        {actionItem && canEditInvoices && !(actionItem.source === 'service' && actionItem.billingKind !== 'service_invoice') && (
          <MenuItem sx={ACTION_MENU_ITEM} onClick={() => {
            const item = actionItem
            closeActions()
            void hydrateInspectionBillingItem(item).then(setEditItem)
          }}>
            <ListItemIcon><EditOutlinedIcon fontSize="small" sx={{ color: '#6550BD' }} /></ListItemIcon>
            Edit Invoice
          </MenuItem>
        )}
        {actionItem && canApproveBilling && bulkOf(actionItem) && (
          <MenuItem sx={ACTION_MENU_ITEM} onClick={() => { setBulkDialog({ openNumber: bulkOf(actionItem)!.bulk_number }); closeActions() }}>
            <ListItemIcon><MoveToInboxRoundedIcon fontSize="small" sx={{ color: '#6550BD' }} /></ListItemIcon>
            Open Bulk Invoice {bulkOf(actionItem)!.bulk_number}
          </MenuItem>
        )}
        {actionItem && (
          <MenuItem sx={ACTION_MENU_ITEM} onClick={() => { viewBillingItem(actionItem); closeActions() }}>
            <ListItemIcon><VisibilityOutlinedIcon fontSize="small" sx={{ color: '#2563EB' }} /></ListItemIcon>
            View
          </MenuItem>
        )}
        {actionItem && (
          <MenuItem sx={ACTION_MENU_ITEM} onClick={() => {
            const item = actionItem
            closeActions()
            setPrintDocumentType('invoice')
            void hydrateInspectionBillingItem(item).then(setPrintItem)
          }}>
            <ListItemIcon><PrintIcon fontSize="small" sx={{ color: '#059669' }} /></ListItemIcon>
            Print
          </MenuItem>
        )}
        {actionItem && canApproveBilling && actionItem.billingKind !== 'service_quotation' && actionItem.paid > 0 && (
          <MenuItem sx={ACTION_MENU_ITEM} onClick={() => { openRefund(actionItem); closeActions() }}>
            <ListItemIcon><UndoIcon fontSize="small" sx={{ color: '#B45309' }} /></ListItemIcon>
            {refundDue(actionItem) > 0 ? `Record Refund (${money(refundDue(actionItem))} due)` : 'Record Refund'}
          </MenuItem>
        )}
        {actionItem && canEditInvoices && hasPaidVersions(actionItem) && (
          <MenuItem sx={ACTION_MENU_ITEM} onClick={() => { setVersionsItem(actionItem); closeActions() }}>
            <ListItemIcon><HistoryIcon fontSize="small" sx={{ color: '#6550BD' }} /></ListItemIcon>
            Paid Versions
          </MenuItem>
        )}
        {/* Invoices go out only while there is a balance; service and inspection invoices once approved for billing.
            A sales or rental invoice paid another way (its lease, a saved card) is told when opened. */}
        {actionItem && canApproveBilling && (serviceInvoiceId(actionItem) != null || ['inspection', 'sales', 'rental'].includes(actionItem.source)) && actionItem.balance > 0 && String(actionItem.status) !== 'cancelled' && (
          [
            { channel: 'email' as const, label: 'Send Invoice via Email', icon: <EmailOutlinedIcon fontSize="small" sx={{ color: '#2563EB' }} /> },
            { channel: 'link' as const, label: 'Copy Link', icon: <LinkIcon fontSize="small" sx={{ color: '#2563EB' }} /> },
          ].map(option => (
            <MenuItem
              key={option.channel}
              sx={ACTION_MENU_ITEM}
              disabled={(!noBillingApproval(actionItem) && actionItem.billingApprovalStatus !== 'approved') || inBulk(actionItem)}
              onClick={() => {
                setShareTarget({
                  invoiceId: actionItem.id,
                  invoiceNumber: actionItem.number,
                  channel: option.channel,
                  kind: actionItem.source === 'inspection' || actionItem.source === 'sales' || actionItem.source === 'rental' ? actionItem.source : 'service',
                })
                closeActions()
              }}
            >
              <ListItemIcon>{option.icon}</ListItemIcon>
              {inBulk(actionItem)
                ? `${option.label} (sent as part of ${bulkOf(actionItem)!.bulk_number})`
                : noBillingApproval(actionItem) || actionItem.billingApprovalStatus === 'approved' ? option.label : `${option.label} (approve for billing first)`}
            </MenuItem>
          ))
        )}
        {/* A service quotation goes out once it is authorized, while there is a balance. */}
        {actionItem && canApproveBilling && actionItem.source === 'service' && actionItem.billingKind === 'service_quotation'
          && ['authorized', 'partially_paid'].includes(String(actionItem.status)) && actionItem.balance > 0 && (
          [
            { channel: 'email' as const, label: 'Send Quotation via Email', icon: <EmailOutlinedIcon fontSize="small" sx={{ color: '#2563EB' }} /> },
            { channel: 'link' as const, label: 'Copy Link', icon: <LinkIcon fontSize="small" sx={{ color: '#2563EB' }} /> },
          ].map(option => (
            <MenuItem
              key={option.channel}
              sx={ACTION_MENU_ITEM}
              onClick={() => {
                setShareTarget({ invoiceId: actionItem.id, invoiceNumber: actionItem.number, channel: option.channel, kind: 'service-quotation' })
                closeActions()
              }}
            >
              <ListItemIcon>{option.icon}</ListItemIcon>
              {option.label}
            </MenuItem>
          ))
        )}
        {actionItem && (
          <MenuItem sx={ACTION_MENU_ITEM} onClick={() => { setExpandedKey(prev => (prev === actionItem.key ? null : actionItem.key)); closeActions() }}>
            <ListItemIcon>
              {expandedKey === actionItem.key
                ? <ExpandLessIcon fontSize="small" sx={{ color: '#64748B' }} />
                : <ExpandMoreIcon fontSize="small" sx={{ color: '#64748B' }} />}
            </ListItemIcon>
            {expandedKey === actionItem.key ? 'Hide Details' : 'Show Details'}
          </MenuItem>
        )}
      </Menu>

      <Dialog open={Boolean(markPaidItem)} onClose={() => !markPaidMut.isPending && setMarkPaidItem(null)} maxWidth="xs" fullWidth PaperProps={{ sx: { borderRadius: '20px' } }}>
        <DialogTitle sx={{ fontWeight: 600, color: '#1E1B4B' }}>
          Mark as Paid
          <Typography sx={{ mt: 0.5, color: '#6B7280', fontSize: 13, fontWeight: 700 }}>
            {markPaidItem?.number}{markPaidItem?.facility ? ` · ${markPaidItem.facility}` : ''}
          </Typography>
        </DialogTitle>
        <DialogContent dividers sx={{ display: 'grid', gap: 2 }}>
          <Typography sx={{ color: '#475569', fontWeight: 600, lineHeight: 1.6 }}>
            The balance of <strong>{money(markPaidItem?.balance)}</strong> will be recorded as paid, and the invoice and its linked records updated.
          </Typography>
          {markPaidItem && requiresBillingApproval(markPaidItem) && markPaidItem.billingApprovalStatus !== 'approved' && (
            <Alert severity="info" sx={{ borderRadius: '12px' }}>It is not yet approved for billing; it will be approved as well.</Alert>
          )}
          <TextField select label="How it was paid" value={markPaidMethod} onChange={event => setMarkPaidMethod(event.target.value)}>
            <MenuItem value="cash">Cash</MenuItem>
            <MenuItem value="cheque">Cheque</MenuItem>
            <MenuItem value="ach">ACH</MenuItem>
            <MenuItem value="bank_transfer">Bank transfer</MenuItem>
            <MenuItem value="credit_card">Card</MenuItem>
            <MenuItem value="other">Other</MenuItem>
          </TextField>
          <TextField label="Reference (optional)" placeholder="Cheque number, transaction ID..." value={markPaidReference}
            onChange={event => setMarkPaidReference(event.target.value)} inputProps={{ maxLength: 120 }} />
          <TextField label="Note (optional)" value={markPaidNotes} onChange={event => setMarkPaidNotes(event.target.value)}
            multiline minRows={2} inputProps={{ maxLength: 1000 }} />
        </DialogContent>
        <DialogActions sx={{ px: 3, py: 2 }}>
          <Button onClick={() => setMarkPaidItem(null)} disabled={markPaidMut.isPending} sx={{ fontWeight: 600 }}>Cancel</Button>
          <Button
            variant="contained"
            onClick={() => markPaidItem && markPaidMut.mutate({ item: markPaidItem })}
            disabled={!canMarkPaid || markPaidMut.isPending}
            startIcon={markPaidMut.isPending ? <CircularProgress size={18} color="inherit" /> : <PriceCheckIcon />}
            sx={{ borderRadius: '12px', fontWeight: 600, textTransform: 'none', bgcolor: '#047857', '&:hover': { bgcolor: '#065F46' } }}
          >
            Mark as Paid
          </Button>
        </DialogActions>
      </Dialog>

      <ServiceInvoiceShareDialog target={shareTarget} onClose={() => setShareTarget(null)} />

      <BulkInvoicesDialog
        open={Boolean(bulkDialog)}
        onClose={() => {
          setBulkDialog(null)
          if (bulkParam) {
            const next = new URLSearchParams(searchParams)
            next.delete('bulk')
            setSearchParams(next, { replace: true })
          }
        }}
        startNew={Boolean(bulkDialog?.startNew)}
        openNumber={bulkDialog?.openNumber || null}
        isSuperAdmin={user?.role === 'superadmin'}
        onChanged={() => { void invalidateBilling() }}
      />

      <InvoicePrintDialog
        open={Boolean(viewItem)}
        onClose={() => setViewItem(null)}
        documentHtml={viewDocument.html}
        documentLoading={viewDocument.loading}
        invoice={printableItem(viewItem)}
        lineItems={printableLineItems(viewItem)}
        ledgerTransactions={printableLedgerTransactions(viewItem)}
        paidQuotations={printablePaidQuotations(viewItem)}
        moduleLabel={viewItem ? SOURCE_LABEL[viewItem.source] : 'Billing'}
        primaryDocumentLabel={viewItem?.source === 'service' && viewItem.billingKind !== 'service_invoice' ? 'Quotation' : 'Invoice'}
        accent={viewItem ? SOURCE_COLOR[viewItem.source] : '#6550BD'}
        quantityLabel={viewItem?.source === 'service' && viewItem.billingKind === 'service_invoice' ? 'Hours' : 'Qty'}
        mode="view"
        paymentEvidence={(viewPaymentEvidenceQ.data?.items || []) as InvoicePaymentEvidenceItem[]}
        paymentEvidenceLoading={viewPaymentEvidenceQ.isLoading}
        onOpenPaymentProof={(proofId, filename) => {
          void openPaymentProofFile(proofId, filename).catch(() => toast.error('Could not open payment proof'))
        }}
      />

      <InvoicePrintDialog
        open={Boolean(printItem)}
        onClose={() => {
          setPrintItem(null)
          setPrintDocumentType('invoice')
        }}
        invoice={printableItem(printItem)}
        lineItems={printableLineItems(printItem)}
        ledgerTransactions={printableLedgerTransactions(printItem)}
        paidQuotations={printablePaidQuotations(printItem)}
        moduleLabel={printItem ? SOURCE_LABEL[printItem.source] : 'Billing'}
        primaryDocumentLabel={printItem?.source === 'service' && printItem.billingKind !== 'service_invoice' ? 'Quotation' : 'Invoice'}
        accent={printItem ? SOURCE_COLOR[printItem.source] : '#6550BD'}
        quantityLabel={printItem?.source === 'service' && printItem.billingKind === 'service_invoice' ? 'Hours' : 'Qty'}
        appendHtml={printDocumentType !== 'ledger' && printSrData && !printDocument.html ? buildServiceReportSheet(printSrData) : undefined}
        documentHtml={printDocument.html}
        documentLoading={printDocument.loading}
        initialDocumentType={printDocumentType}
        documentTypeLocked={printDocumentType === 'ledger'}
        paymentEvidence={(printPaymentEvidenceQ.data?.items || []) as InvoicePaymentEvidenceItem[]}
        paymentEvidenceLoading={printPaymentEvidenceQ.isLoading}
        onOpenPaymentProof={(proofId, filename) => {
          void openPaymentProofFile(proofId, filename).catch(() => toast.error('Could not open payment proof'))
        }}
      />

      <Dialog open={Boolean(refundItem)} onClose={() => !refundMut.isPending && setRefundItem(null)} maxWidth="sm" fullWidth PaperProps={{ sx: { borderRadius: '22px' } }}>
        <DialogTitle sx={{ fontWeight: 600, color: '#1E1B4B' }}>Record Refund</DialogTitle>
        <DialogContent dividers>
          {refundItem && (
            <Box sx={{ display: 'grid', gap: 2, pt: 1 }}>
              <Card sx={{ p: 2, borderRadius: '14px', bgcolor: '#FFF7ED', border: '1px solid #FED7AA', boxShadow: 'none' }}>
                <Typography sx={{ fontWeight: 600 }}>{refundItem.number}</Typography>
                <Typography sx={{ color: '#9A3412', fontWeight: 600 }}>Refundable: {money(refundItem.paid)}</Typography>
                {refundDue(refundItem) > 0 && (
                  <Typography sx={{ color: '#9A3412', fontSize: 13 }}>
                    {money(refundDue(refundItem))} is due back: the invoice now charges {money(refundItem.amount)}.
                  </Typography>
                )}
                {refundGoesToCard(refundTransactions(refundItem), refundForm.payment_method) ? (
                  <Typography sx={{ color: '#047857', fontSize: 12, fontWeight: 600, mt: 0.5 }}>
                    This will refund the amount to the customer's card through Square.
                  </Typography>
                ) : (
                  <Typography sx={{ color: '#92400E', fontSize: 12, fontWeight: 600, mt: 0.5 }}>
                    Recorded as a manual refund (return the money via the original method).
                  </Typography>
                )}
              </Card>
              <TextField
                label="Refund Amount"
                type="number"
                value={refundForm.amount}
                onChange={e => setRefundForm(prev => ({ ...prev, amount: e.target.value }))}
                inputProps={{ min: 0, step: '0.01' }}
                error={Number(refundForm.amount) > refundItem.paid}
                helperText={Number(refundForm.amount) > refundItem.paid ? `At most ${money(refundItem.paid)}` : ' '}
              />
              {!refundGoesToCard(refundTransactions(refundItem), 'cheque') && (
                <TextField select label="Refund Method" value={refundForm.payment_method} onChange={e => setRefundForm(prev => ({ ...prev, payment_method: e.target.value }))}>
                  <MenuItem value="">Use original method</MenuItem>
                  <MenuItem value="credit_card">Credit Card</MenuItem>
                  <MenuItem value="cheque">Cheque</MenuItem>
                  <MenuItem value="bank_transfer">Bank Transfer</MenuItem>
                </TextField>
              )}
              <TextField label="Refund Notes" value={refundForm.notes} onChange={e => setRefundForm(prev => ({ ...prev, notes: e.target.value }))} multiline rows={3} inputProps={{ maxLength: 2000 }} />
            </Box>
          )}
        </DialogContent>
        <DialogActions sx={{ px: 3, py: 2 }}>
          <Button onClick={() => setRefundItem(null)} disabled={refundMut.isPending} sx={{ fontWeight: 600 }}>Cancel</Button>
          <Button
            variant="contained"
            disabled={!refundItem || !(Number(refundForm.amount) > 0) || Number(refundForm.amount) > (refundItem?.paid || 0) || refundMut.isPending}
            onClick={() => refundItem && refundMut.mutate({
              item: refundItem,
              amount: Number(Number(refundForm.amount).toFixed(2)),
              method: refundForm.payment_method,
              notes: refundForm.notes.trim(),
            })}
            sx={{ borderRadius: '12px', fontWeight: 600, textTransform: 'none' }}
          >
            {refundMut.isPending ? 'Processing…' : refundItem && refundGoesToCard(refundTransactions(refundItem), refundForm.payment_method) ? 'Refund to card' : 'Record Refund'}
          </Button>
        </DialogActions>
      </Dialog>

      <Dialog open={Boolean(versionsItem)} onClose={() => setVersionsItem(null)} maxWidth="md" fullWidth PaperProps={{ sx: { borderRadius: '22px' } }}>
        <DialogTitle sx={{ fontWeight: 600, color: '#1E1B4B' }}>
          Paid Versions · {versionsItem?.number}
          <Typography sx={{ color: '#6B7280', fontSize: 13 }}>The invoice as it stood each time it was changed after payment.</Typography>
        </DialogTitle>
        <DialogContent dividers>
          {versionsQ.isLoading ? (
            <Box sx={{ p: 3, textAlign: 'center' }}><CircularProgress size={24} /></Box>
          ) : versionsQ.isError ? (
            <Alert severity="error">Could not load the paid versions.</Alert>
          ) : (
            <TableContainer>
              <Table size="small">
                <TableHead>
                  <TableRow>
                    <TableCell>Version</TableCell>
                    <TableCell>Changed</TableCell>
                    <TableCell>Reason</TableCell>
                    <TableCell align="right">Total</TableCell>
                    <TableCell align="right">Paid</TableCell>
                    <TableCell />
                  </TableRow>
                </TableHead>
                <TableBody>
                  {(versionsQ.data?.items || []).map(revision => (
                    <TableRow key={revision.id}>
                      <TableCell sx={{ fontWeight: 700, whiteSpace: 'nowrap' }}>{revision.revision_number}</TableCell>
                      <TableCell sx={{ whiteSpace: 'nowrap' }}>
                        {new Date(revision.created_at).toLocaleString('en-US', { month: '2-digit', day: '2-digit', year: 'numeric', hour: 'numeric', minute: '2-digit' })}
                        <Typography sx={{ color: '#6B7280', fontSize: 12 }}>{revision.created_by_name || '-'}</Typography>
                      </TableCell>
                      <TableCell sx={{ maxWidth: 280, whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>{revision.reason}</TableCell>
                      <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>{money(revision.total_amount)}</TableCell>
                      <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>{money(Number(revision.amount_paid) - Number(revision.refunded_amount))}</TableCell>
                      <TableCell align="right">
                        <Button size="small" startIcon={<VisibilityOutlinedIcon />} onClick={() => versionsItem && setVersionItem(versionBillingItem(versionsItem, revision))} sx={{ textTransform: 'none', fontWeight: 600 }}>
                          View
                        </Button>
                      </TableCell>
                    </TableRow>
                  ))}
                  {!(versionsQ.data?.items || []).length && (
                    <TableRow><TableCell colSpan={6} sx={{ color: '#6B7280' }}>No paid versions kept.</TableCell></TableRow>
                  )}
                </TableBody>
              </Table>
            </TableContainer>
          )}
        </DialogContent>
        <DialogActions sx={{ px: 3, py: 2 }}>
          <Button onClick={() => setVersionsItem(null)} sx={{ fontWeight: 600 }}>Close</Button>
        </DialogActions>
      </Dialog>

      {/* A paid version, from its kept copy: the standard layout, never the live invoice's document. */}
      <InvoicePrintDialog
        open={Boolean(versionItem)}
        onClose={() => setVersionItem(null)}
        invoice={printableItem(versionItem)}
        lineItems={printableLineItems(versionItem)}
        ledgerTransactions={printableLedgerTransactions(versionItem)}
        paidQuotations={printablePaidQuotations(versionItem)}
        moduleLabel={versionItem ? SOURCE_LABEL[versionItem.source] : 'Billing'}
        primaryDocumentLabel="Invoice"
        accent={versionItem ? SOURCE_COLOR[versionItem.source] : '#6550BD'}
        quantityLabel={versionItem?.source === 'service' && versionItem.billingKind === 'service_invoice' ? 'Hours' : 'Qty'}
      />

      <InvoicePrintDialog
        open={Boolean(editItem)}
        onClose={() => setEditItem(null)}
        invoice={printableItem(editItem)}
        lineItems={printableLineItems(editItem)}
        ledgerTransactions={printableLedgerTransactions(editItem)}
        paidQuotations={printablePaidQuotations(editItem)}
        moduleLabel={editItem ? SOURCE_LABEL[editItem.source] : 'Billing'}
        primaryDocumentLabel="Invoice"
        accent={editItem ? SOURCE_COLOR[editItem.source] : '#6550BD'}
        quantityLabel={editItem?.source === 'service' && editItem.billingKind === 'service_invoice' ? 'Hours' : 'Qty'}
        mode="edit"
        onSave={payload => {
          if (editItem) invoiceEditMut.mutate({ item: editItem, data: payload })
        }}
        saving={invoiceEditMut.isPending}
        // A rental invoice made with its lines: changing them recalculates the
        // tax by the rental rule, as the server does when it is saved.
        recalculateTax={editItem?.source === 'rental' && (((editItem.raw as any).line_items || []) as unknown[]).length > 0
          ? ((editItem.raw as any).tax_exempt ? () => 0 : rentalTaxForLines)
          : undefined}
      />

      <Dialog open={Boolean(authorizationItem)} onClose={closeAuthorizationDialog} maxWidth="sm" fullWidth PaperProps={{ sx: { borderRadius: '22px' } }}>
        <DialogTitle sx={{ fontWeight: 600, color: '#1E1B4B' }}>
          {authorizationChannel === 'phone' ? 'Record Phone Authorization' : 'Review Quotation Authorization'}
        </DialogTitle>
        <DialogContent dividers sx={{ display: 'grid', gap: 2 }}>
          <Box sx={{ p: 1.5, borderRadius: '14px', bgcolor: '#F7F6FC', border: '1px solid #E4E0F5' }}>
            <Typography sx={{ fontWeight: 600 }}>{authorizationItem?.number}</Typography>
            <Typography sx={{ color: '#64748B', fontSize: 13 }}>{authorizationItem?.description}</Typography>
            <Typography sx={{ color: '#047857', fontWeight: 600 }}>{money(authorizationItem?.amount)}</Typography>
          </Box>
          <FormControl fullWidth>
            <InputLabel>Decision</InputLabel>
            <Select value={authorizationDecision} label="Decision" onChange={event => setAuthorizationDecision(event.target.value as 'authorized' | 'declined')}>
              <MenuItem value="authorized">Authorize payment</MenuItem>
              <MenuItem value="declined">Decline authorization</MenuItem>
            </Select>
          </FormControl>
          {authorizationChannel === 'phone' && (
            <SearchableSelect<number>
              label="Facility Representative"
              value={phoneAuthorizerId}
              options={(facilityAuthorizersQ.data || []).map(authorizer => ({
                value: authorizer.id,
                label: authorizer.full_name,
                secondary: authorizer.role.replace(/_/g, ' '),
                keywords: `${authorizer.email || ''} ${authorizer.role}`,
              }))}
              onChange={value => setPhoneAuthorizerId(value ? Number(value) : 0)}
              loading={facilityAuthorizersQ.isLoading}
              noOptionsText="No matching facility representatives"
              required
            />
          )}
          <TextField
            label={authorizationChannel === 'phone' ? 'Phone authorization notes' : 'Authorization notes'}
            value={authorizationNotes}
            onChange={event => setAuthorizationNotes(event.target.value)}
            multiline
            minRows={2}
          />
          <Typography sx={{ color: '#64748B', fontSize: 12, fontWeight: 700 }}>
            The authorizer, administrator, channel, amount and timestamp are saved permanently in the quotation ledger.
          </Typography>
        </DialogContent>
        <DialogActions sx={{ p: 2.5 }}>
          <Button onClick={closeAuthorizationDialog} sx={{ fontWeight: 600 }}>Cancel</Button>
          <Button
            variant="contained"
            onClick={() => authorizationItem && decideAuthorizationMut.mutate({ item: authorizationItem })}
            disabled={decideAuthorizationMut.isPending || (authorizationChannel === 'phone' && !phoneAuthorizerId)}
            sx={{ borderRadius: '12px', fontWeight: 600, background: '#6550BD' }}
          >
            {decideAuthorizationMut.isPending ? <CircularProgress size={18} sx={{ color: '#fff' }} /> : 'Save Decision'}
          </Button>
        </DialogActions>
      </Dialog>

      <Dialog open={proofQueueOpen} onClose={() => setProofQueueOpen(false)} maxWidth="md" fullWidth PaperProps={{ sx: { borderRadius: '22px' } }}>
        <DialogTitle sx={{ fontWeight: 600, color: '#1E1B4B' }}>
          Payment Proof Review
          <Typography sx={{ mt: 0.5, color: '#64748B', fontSize: 13, fontWeight: 700 }}>
            OCR findings are review aids only. Approving is the only action that updates paid balances and downstream ledgers.
          </Typography>
        </DialogTitle>
        <DialogContent dividers sx={{ bgcolor: '#F8FAFC' }}>
          <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', mb: 2 }}>
            {([
              ['pending_verification', 'Pending review'],
              ['approved', 'Approved'],
              ['rejected', 'Rejected'],
            ] as const).map(([value, label]) => (
              <Chip
                key={value}
                label={label}
                onClick={() => setProofQueueStatus(value)}
                sx={{
                  cursor: 'pointer',
                  fontWeight: 600,
                  bgcolor: proofQueueStatus === value ? '#6550BD' : '#F2F0FA',
                  color: proofQueueStatus === value ? '#fff' : '#4E3D9E',
                }}
              />
            ))}
          </Box>
          {paymentProofQueueQ.isLoading ? (
            <Box sx={{ display: 'grid', placeItems: 'center', py: 7 }}><CircularProgress /></Box>
          ) : !(paymentProofQueueQ.data?.length) ? (
            <Alert severity="success">There are no {proofQueueStatus.replace(/_/g, ' ')} payment proofs.</Alert>
          ) : (
            <Box sx={{ display: 'grid', gap: 2 }}>
              {paymentProofQueueQ.data.map(proof => {
                const extractedAmounts = Array.isArray(proof.extracted_data?.amounts) ? proof.extracted_data.amounts : []
                const extractedDates = Array.isArray(proof.extracted_data?.dates) ? proof.extracted_data.dates : []
                const chequeDetails = [
                  ['Cheque / transaction #', proof.extracted_data?.cheque_number || proof.extracted_data?.reference],
                  ['Date', extractedDates.join(', ')],
                  ['Payee', proof.extracted_data?.payee],
                  ['Payer', proof.extracted_data?.payer],
                  ['Bank', proof.extracted_data?.bank_name],
                  ['Written amount', proof.extracted_data?.written_amount],
                  ['Memo', proof.extracted_data?.memo],
                ].filter((detail): detail is [string, string] => Boolean(detail[1]))
                const cardClaim = Boolean(proof.is_card_claim)
                // A cheque or ACH payment reported through the invoice link with its reference number only.
                const referenceOnly = !cardClaim && !proof.file_url
                const extractionReady = ['completed', 'failed', 'not_applicable'].includes(proof.extraction_status || 'completed')
                return (
                  <Card key={proof.id} variant="outlined" sx={{ p: 2, borderRadius: '16px', borderColor: proof.mismatch_flags.length ? '#F59E0B88' : '#CBD5E1' }}>
                    <Box sx={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 2, flexWrap: 'wrap' }}>
                      <Box>
                        <Typography sx={{ fontWeight: 600, color: '#1E1B4B' }}>
                          {proof.target_number || `Payment proof #${proof.id}`}
                          {proof.target_type === 'bulk_invoice' && (
                            <Chip size="small" label="Bulk invoice" sx={{ ml: 1, height: 20, fontSize: 11, fontWeight: 600, bgcolor: '#F2F0FA', color: '#4E3D9E' }} />
                          )}
                        </Typography>
                        <Typography sx={{ color: '#64748B', fontSize: 13, fontWeight: 700 }}>
                          {proof.customer_name || 'Customer'} · {methodLabel(proof.payment_method)} · Claimed {money(proof.claimed_amount)}
                        </Typography>
                        <Typography sx={{ color: '#64748B', fontSize: 12, mt: 0.5 }}>
                          Submitted by {proof.submitted_by_name || `User #${proof.submitted_by_id}`} on {formatDate(proof.created_at)}
                        </Typography>
                        {proof.submitted_via === 'payment_link' && (proof.payer_reference || proof.payer_email) && (
                          <Typography sx={{ color: '#475569', fontSize: 12, mt: 0.25, fontWeight: 700 }} data-link-proof-details>
                            {[proof.payer_reference ? `Reference ${proof.payer_reference}` : '', proof.payer_email || ''].filter(Boolean).join(' · ')}
                          </Typography>
                        )}
                        {proof.reviewed_at && (
                          <Typography sx={{ color: '#64748B', fontSize: 12, mt: 0.25 }}>
                            Reviewed by {proof.reviewed_by_name || 'Admin'} on {formatDate(proof.reviewed_at)}
                          </Typography>
                        )}
                      </Box>
                      <Chip
                        label={methodLabel(proof.status)}
                        sx={{
                          fontWeight: 600,
                          bgcolor: proof.status === 'approved' ? '#D1FAE5' : proof.status === 'rejected' ? '#FEE2E2' : '#FEF3C7',
                          color: proof.status === 'approved' ? '#047857' : proof.status === 'rejected' ? '#B91C1C' : '#B45309',
                        }}
                      />
                    </Box>
                    {referenceOnly ? (
                      <Box sx={{ mt: 1.5, p: 1.5, borderRadius: '12px', bgcolor: '#FFFBEB', border: '1px solid #F59E0B55', display: 'grid', gap: 0.5 }} data-reference-only>
                        <Typography sx={{ fontSize: 12.5, fontWeight: 600, color: '#334155' }}>
                          Reported through the invoice link with its {proof.payment_method === 'cheque' ? 'cheque' : 'reference'} number only: {proof.payer_reference || '-'}. No document was attached.
                        </Typography>
                        <Typography sx={{ fontSize: 12.5, fontWeight: 600, color: '#B45309' }}>
                          No money has been recorded. Approve only after finding this payment in the bank account or holding the cheque.
                        </Typography>
                      </Box>
                    ) : cardClaim ? (
                      <Box sx={{ mt: 1.5, p: 1.5, borderRadius: '12px', bgcolor: '#FFFBEB', border: '1px solid #F59E0B55', display: 'grid', gap: 0.5 }}>
                        <Typography sx={{ fontSize: 12.5, fontWeight: 600, color: '#334155' }}>
                          Card reported: {proof.card_last4 ? `${proof.card_brand || 'Card'} ending ${proof.card_last4}` : 'no card details given'}
                        </Typography>
                        <Typography sx={{ fontSize: 12.5, fontWeight: 600, color: '#B45309' }}>
                          No money has been recorded. Approve only after finding this charge in Square or on the card terminal.
                        </Typography>
                      </Box>
                    ) : (
                    <Box sx={{ mt: 1.5, p: 1.5, borderRadius: '12px', bgcolor: '#F1F5F9', display: 'grid', gap: 0.5 }}>
                      {!extractionReady && (
                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 0.5 }}>
                          <CircularProgress size={16} />
                          <Typography sx={{ fontSize: 12.5, fontWeight: 600, color: '#475569' }}>
                            OCR processing {proof.extraction_status === 'retry' ? 'will retry automatically' : 'in the background'}
                          </Typography>
                        </Box>
                      )}
                      {proof.extraction_status === 'failed' && (
                        <Typography sx={{ fontSize: 12.5, fontWeight: 600, color: '#B45309', mb: 0.5 }}>
                          OCR could not read this document after {proof.extraction_attempt_count} attempts. Review the original proof manually.
                        </Typography>
                      )}
                      <Typography sx={{ fontSize: 12.5, fontWeight: 600, color: '#334155' }}>
                        OCR amounts: {extractedAmounts.length ? extractedAmounts.map((value: string) => money(value)).join(', ') : 'Not detected'}
                      </Typography>
                      <Typography sx={{ fontSize: 12.5, fontWeight: 600, color: '#334155' }}>
                        OCR reference: {proof.extracted_data?.reference || 'Not detected'} · Extraction confidence {Math.round(Number(proof.extraction_confidence || 0) * 100)}%
                        {proof.extracted_data?.confidence_is_estimate ? ' (estimate)' : ''}
                      </Typography>
                      {chequeDetails.length > 0 && (
                        <Box
                          sx={{
                            display: 'grid',
                            gridTemplateColumns: { xs: '1fr', sm: 'repeat(2, minmax(0, 1fr))' },
                            gap: 1,
                            mt: 0.75,
                          }}
                        >
                          {chequeDetails.map(([label, value]) => (
                            <Box key={`${proof.id}-${label}`} sx={{ minWidth: 0, p: 1, bgcolor: '#fff', border: '1px solid #E2E8F0', borderRadius: '10px' }}>
                              <Typography sx={{ color: '#64748B', fontSize: 10.5, fontWeight: 600, textTransform: 'none', letterSpacing: 0 }}>
                                {label}
                              </Typography>
                              <Typography sx={{ color: '#1E293B', fontSize: 12.5, fontWeight: 600, overflowWrap: 'anywhere' }}>
                                {value}
                              </Typography>
                            </Box>
                          ))}
                        </Box>
                      )}
                      {proof.mismatch_flags.length > 0 && (
                        <Typography sx={{ fontSize: 12.5, fontWeight: 600, color: '#B45309' }}>
                          Review flags: {proof.mismatch_flags.map(flag => methodLabel(flag)).join(', ')}
                        </Typography>
                      )}
                      {proof.ocr_text && (
                        <Box sx={{ mt: 0.25 }}>
                          <Button
                            size="small"
                            endIcon={expandedProofOcr[proof.id] ? <ExpandLessIcon /> : <ExpandMoreIcon />}
                            onClick={() => setExpandedProofOcr(current => ({ ...current, [proof.id]: !current[proof.id] }))}
                            sx={{ px: 0, minWidth: 0, fontSize: 11.5, fontWeight: 600, textTransform: 'none' }}
                          >
                            {expandedProofOcr[proof.id] ? 'Hide extracted text' : 'View all extracted text'}
                          </Button>
                          <Collapse in={Boolean(expandedProofOcr[proof.id])}>
                            <Box
                              component="pre"
                              sx={{
                                mt: 0.75,
                                mb: 0,
                                p: 1.25,
                                maxHeight: 220,
                                overflow: 'auto',
                                whiteSpace: 'pre-wrap',
                                overflowWrap: 'anywhere',
                                bgcolor: '#fff',
                                border: '1px solid #E2E8F0',
                                borderRadius: '10px',
                                color: '#334155',
                                fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace',
                                fontSize: 11.5,
                              }}
                            >
                              {proof.ocr_text}
                            </Box>
                          </Collapse>
                        </Box>
                      )}
                    </Box>
                    )}
                    {proof.status === 'pending_verification' ? (
                      <TextField
                        size="small"
                        fullWidth
                        label="Reviewer notes / rejection reason"
                        value={proofReviewNotes[proof.id] || ''}
                        onChange={event => setProofReviewNotes(current => ({ ...current, [proof.id]: event.target.value }))}
                        sx={{ mt: 1.5 }}
                      />
                    ) : proof.review_notes ? (
                      <Typography sx={{ mt: 1.5, color: '#475569', fontSize: 13, fontWeight: 700 }}>
                        Review notes: {proof.review_notes}
                      </Typography>
                    ) : null}
                    <Box sx={{ mt: 1.5, display: 'flex', justifyContent: 'flex-end', gap: 1, flexWrap: 'wrap' }}>
                      {!cardClaim && !referenceOnly && (
                        <Button
                          variant="outlined"
                          startIcon={<VisibilityOutlinedIcon />}
                          onClick={() => openPaymentProofFile(proof.id, proof.original_filename || 'payment-proof').catch(() => toast.error('Could not open payment proof'))}
                          sx={{ fontWeight: 600 }}
                        >
                          View proof
                        </Button>
                      )}
                      {proof.status === 'pending_verification' && (
                        <>
                          {!cardClaim && !referenceOnly && (
                            <Button
                              variant="outlined"
                              startIcon={<RestartAltIcon />}
                              disabled={retryProofOcrMut.isPending || !extractionReady}
                              onClick={() => retryProofOcrMut.mutate(proof.id)}
                              sx={{ fontWeight: 600 }}
                            >
                              Retry OCR
                            </Button>
                          )}
                          <Button
                            color="error"
                            variant="outlined"
                            disabled={reviewProofMut.isPending}
                            onClick={() => reviewProofMut.mutate({ proof, decision: 'reject', notes: proofReviewNotes[proof.id] })}
                            sx={{ fontWeight: 600 }}
                          >
                            Reject
                          </Button>
                          <Button
                            variant="contained"
                            disabled={reviewProofMut.isPending || !extractionReady}
                            onClick={() => reviewProofMut.mutate({ proof, decision: 'approve', notes: proofReviewNotes[proof.id] })}
                            sx={{ fontWeight: 600, background: '#059669' }}
                          >
                            Approve payment
                          </Button>
                        </>
                      )}
                    </Box>
                  </Card>
                )
              })}
            </Box>
          )}
        </DialogContent>
        <DialogActions sx={{ p: 2 }}><Button onClick={() => setProofQueueOpen(false)} sx={{ fontWeight: 600 }}>Close</Button></DialogActions>
      </Dialog>

      <Dialog open={Boolean(payOpen)} onClose={closePayDialog} maxWidth="sm" fullWidth PaperProps={{ sx: { borderRadius: '22px' } }}>
        <DialogTitle sx={{ fontWeight: 600, color: '#1E1B4B' }}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <PaymentIcon sx={{ color: '#6550BD' }} />
            Record Payment
          </Box>
          {payOpen && (
            <Typography sx={{ fontSize: 13, color: '#6B7280', mt: 0.5 }}>
              {SOURCE_LABEL[payOpen.source]}: <strong>{payOpen.number}</strong> · Balance <strong>{money(payOpen.balance)}</strong>
            </Typography>
          )}
        </DialogTitle>
        <DialogContent dividers>
          <FormControl sx={{ mt: 1, mb: 2 }}>
            <FormLabel sx={{ fontWeight: 600, mb: 1 }}>Payment Method</FormLabel>
            <RadioGroup row value={payMethod} onChange={e => { setPayMethod(e.target.value as PayMethod); setAchChoice('ach') }}>
              <FormControlLabel value="credit_card" control={<Radio />} label={<Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}><CreditCardIcon fontSize="small" /> Credit Card</Box>} />
              <FormControlLabel value="ach" control={<Radio />} label={<Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}><AccountBalanceIcon fontSize="small" /> ACH</Box>} />
              <FormControlLabel value="cheque" control={<Radio />} label={<Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}><ReceiptLongIcon fontSize="small" /> Cheque</Box>} />
            </RadioGroup>
          </FormControl>

          {payMethod === 'ach' && (
            <Box sx={{ mb: 2, p: 2, bgcolor: '#F7F6FC', borderRadius: '14px' }}>
              <FormLabel sx={{ fontWeight: 600, fontSize: 14 }}>ACH Option</FormLabel>
              <RadioGroup value={achChoice} onChange={e => setAchChoice(e.target.value as AchChoice)}>
                <FormControlLabel value="ach" control={<Radio size="small" />} label="Pay through ACH" />
                <FormControlLabel value="mbmts_ach" control={<Radio size="small" />} label="Pay through MBMTS ACH" />
              </RadioGroup>
            </Box>
          )}

          {payMethod !== 'credit_card' && (
            <>
              <TextField label="Amount ($)" type="number" fullWidth value={payAmount} onChange={e => setPayAmount(e.target.value)} sx={{ mb: 2 }} inputProps={{ min: 0, step: 0.01 }} />
              <TextField label="Notes" multiline rows={2} fullWidth value={payNotes} onChange={e => setPayNotes(e.target.value)} sx={{ mb: 2 }} />
            </>
          )}

          {payMethod !== 'credit_card' && (
            <Box sx={{ mb: 2, p: 2, borderRadius: '14px', border: '1px solid #F59E0B55', bgcolor: '#FFFBEB' }}>
              <Alert severity="warning" sx={{ mb: 1.5, bgcolor: 'transparent', p: 0 }}>
                OCR will extract review details, but this payment remains unpaid until an Admin or Super Admin approves the proof.
              </Alert>
              <Button component="label" variant="outlined" startIcon={<AttachFileIcon />} sx={{ fontWeight: 600, borderRadius: '12px' }}>
                {payProofFile ? 'Replace proof' : 'Upload payment proof'}
                <input
                  hidden
                  type="file"
                  accept="application/pdf,image/jpeg,image/png,image/webp"
                  onChange={event => setPayProofFile(event.target.files?.[0] || null)}
                />
              </Button>
              <Typography sx={{ mt: 1, fontSize: 12.5, fontWeight: 700, color: payProofFile ? '#047857' : '#92400E' }}>
                {payProofFile ? `${payProofFile.name} · ${(payProofFile.size / 1024).toFixed(0)} KB` : 'PDF, JPEG, PNG, or WebP · maximum 10 MB'}
              </Typography>
            </Box>
          )}

          {payMethod === 'credit_card' && payOpen && (
            <CardPaymentPanel
              key={`${payOpen.key}`}
              target={{
                kind: payOpen.source === 'service' && payOpen.billingKind !== 'service_invoice' ? 'quotation' : 'invoice',
                id: payOpen.id,
                number: payOpen.number,
              }}
              onPaid={() => onCardPaid(payOpen)}
            />
          )}

          {payMethod === 'ach' && achChoice === 'ach' && (
            <Box sx={{ display: 'grid', gap: 1.5, p: 2, bgcolor: '#F0FDF4', borderRadius: '14px' }}>
              <Typography sx={{ fontWeight: 600, color: '#047857' }}>ACH Details</Typography>
              <TextField size="small" label="Bank Name" value={payBankName} onChange={e => setPayBankName(e.target.value)} />
              <Box sx={{ display: 'flex', gap: 1.5 }}>
                <TextField size="small" label="Account Last 4" value={payAcctLast4} onChange={e => setPayAcctLast4(e.target.value.replace(/\D/g, '').slice(0, 4))} sx={{ flex: 1 }} />
                <TextField size="small" label="Routing Last 4" value={payRoutingLast4} onChange={e => setPayRoutingLast4(e.target.value.replace(/\D/g, '').slice(0, 4))} sx={{ flex: 1 }} />
              </Box>
            </Box>
          )}

          {payMethod === 'ach' && achChoice === 'mbmts_ach' && <MbmtsAchForm />}
        </DialogContent>
        <DialogActions sx={{ px: 3, py: 2 }}>
          <Button onClick={closePayDialog} sx={{ fontWeight: 600 }}>Cancel</Button>
          {payMethod !== 'credit_card' && (
            <Button onClick={handlePay} variant="contained" disabled={paying || !payAmount} sx={{ borderRadius: '12px', fontWeight: 600, background: '#6550BD' }}>
              {paying ? <CircularProgress size={18} sx={{ color: '#fff' }} /> : 'Submit Proof for Review'}
            </Button>
          )}
        </DialogActions>
      </Dialog>
    </Box>
  )
}

// The same tile as the shared summary tiles: a label, its figure, colour only where the money means something.
const Kpi = ({ label, value, color }: { label: string; value: string; color: string }) => (
  <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 1, minHeight: 52, px: 2, bgcolor: '#fff', borderRadius: '12px', border: '1px solid #EAECF0', minWidth: 0 }}>
    <Typography sx={{ fontSize: 14, fontWeight: 500, color: '#1E1B4B' }}>{label}</Typography>
    <Typography sx={{ fontWeight: 600, fontSize: 16, color, fontVariantNumeric: 'tabular-nums', whiteSpace: 'nowrap' }}>{value}</Typography>
  </Box>
)

const BillingDetailsV2 = memo(({
  item,
  accountItems,
  onPrintLedger,
}: {
  item: BillingItem
  accountItems: BillingItem[]
  onPrintLedger: (item: BillingItem) => void
}) => {
  const serviceQuotation = item.source === 'service' && item.billingKind !== 'service_invoice' ? item.raw as ServiceRequestQuotationList : null
  const serviceInvoice = item.source === 'service' && item.billingKind === 'service_invoice' ? item.raw as ServiceInvoice : null
  const inspectionInvoice = item.source === 'inspection' ? item.raw as InspectionInvoice : null
  const rawSubtotal = Number((item.raw as any).subtotal ?? item.amount)
  const rawTax = Number((item.raw as any).tax_amount || 0)
  const rawDiscount = Number((item.raw as any).discount_amount || 0)
  const currentTransactions: BillingTransaction[] = item.transactions?.length
    ? item.transactions
    : [
      {
        transaction_type: 'invoice_created',
        amount: item.amount,
        payment_method: null,
        reference_number: null,
        description: `${item.number} created`,
        created_at: item.date,
      },
      ...(item.paid > 0 ? [{
        transaction_type: 'payment',
        amount: item.paid,
        payment_method: item.paymentMethod,
        reference_number: null,
        description: 'Payment recorded',
        created_at: (item.raw as any).updated_at || item.date,
      }] : []),
    ]
  const paidBeforeRefunds = Number((item.paid + (item.refunded || 0)).toFixed(2))
  const accountTransactions = accountItems
    .flatMap(accountItem => (
      accountItem.transactions?.length
        ? accountItem.transactions.map(transaction => ({ ...transaction, invoiceNumber: accountItem.number }))
        : [{
          transaction_type: 'invoice_created',
          amount: accountItem.amount,
          description: `${accountItem.number} created`,
          created_at: accountItem.date,
          invoiceNumber: accountItem.number,
        }]
    ))
    .sort((a, b) => new Date(b.created_at || 0).getTime() - new Date(a.created_at || 0).getTime())
  const accountTotal = accountItems.reduce((sum, row) => sum + row.amount, 0)
  const accountPaid = accountItems.reduce((sum, row) => sum + row.paid, 0)
  const accountBalance = accountItems.reduce((sum, row) => sum + row.balance, 0)
  const lineRows = serviceInvoice?.line_items?.length
    ? serviceInvoice.line_items.map(line => ({
      label: line.description,
      meta: line.condition || 'service invoice',
      // Hours only where there are hours: the labor line, when it is on the invoice.
      quantity: /^service labor/i.test(line.description || '') ? `${Number(line.quantity || 0)} Hours` : Number(line.quantity || 0),
      price: Number(line.unit_price || 0),
      total: Number(line.total_amount || 0),
    }))
    : serviceQuotation?.line_items?.length
    ? serviceQuotation.line_items.map(line => ({
      label: line.description,
      meta: line.item_type,
      quantity: line.quantity,
      price: line.unit_price,
      total: line.total,
    }))
    : inspectionInvoice?.line_items?.length
    // An inspection invoice edited in Billing: its rows as saved, added ones included.
    ? inspectionInvoice.line_items.map((line: any) => ({
      label: line.description || 'Invoice item',
      meta: [line.item_number, line.condition].filter(Boolean).join(' / ') || 'inspection invoice',
      quantity: Number(line.quantity || 0),
      price: Number(line.unit_price || 0),
      total: Number(line.total_amount ?? line.total ?? 0),
    }))
    : inspectionInvoice?.inspection_batch_id && inspectionInvoice.batch_items?.length
    ? [
      ...inspectionInvoice.batch_items.map(line => ({
        label: line.asset_name || 'Inspection asset',
        meta: `${line.inspection_number}${line.serial_number ? ` / ${line.serial_number}` : ''}`,
        quantity: 1,
        price: Number(line.subtotal || 0),
        total: Number(line.subtotal || 0),
      })),
      ...(Number(inspectionInvoice.travel_cost || 0) > 0 ? [{
        label: 'Travel Cost',
        meta: 'TRAVEL',
        quantity: 1,
        price: Number(inspectionInvoice.travel_cost),
        total: Number(inspectionInvoice.travel_cost),
      }] : []),
    ]
    : [{
      label: item.description,
      meta: `${SOURCE_LABEL[item.source]} - ${item.relatedNumber}`,
      quantity: 1,
      price: rawSubtotal,
      total: rawSubtotal,
    }]

  return (
    <Box sx={{ p: 2.5, bgcolor: '#FBFCFF' }}>
      <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', lg: '1.55fr 0.9fr' }, gap: 2.5 }}>
        <Card sx={{ p: { xs: 2, md: 3 }, borderRadius: '18px', border: '1px solid #E5E7EB', boxShadow: '0 18px 40px rgba(15,23,42,0.08)' }}>
          <Box sx={{ display: 'flex', justifyContent: 'space-between', gap: 2, flexWrap: 'wrap', mb: 2.5 }}>
            <Box sx={{ display: 'flex', gap: 1.5, alignItems: 'center' }}>
              <Avatar sx={{ bgcolor: '#047857', width: 56, height: 56, fontWeight: 600 }}>
                {item.customer.slice(0, 2).toUpperCase()}
              </Avatar>
              <Box>
                <Typography sx={{ color: '#111827', fontWeight: 600, fontSize: 24, lineHeight: 1.15 }}>
                  Invoice for {item.customer}
                </Typography>
                <Chip
                  size="small"
                  label={methodLabel(item.status)}
                  sx={{
                    mt: 0.75,
                    bgcolor: item.balance <= 0 ? '#D1FAE5' : '#FEF3C7',
                    color: item.balance <= 0 ? '#047857' : '#B45309',
                    fontWeight: 600,
                  }}
                />
              </Box>
            </Box>
            <Button size="small" variant="contained" startIcon={<PrintIcon />} onClick={() => onPrintLedger(item)} sx={{ bgcolor: '#111827', fontWeight: 600 }}>
              Print Ledger
            </Button>
          </Box>

          <Divider sx={{ mb: 2 }} />

          <Box sx={{ display: 'flex', justifyContent: 'space-between', gap: 2, flexWrap: 'wrap', mb: 3 }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5 }}>
              <Typography sx={{ fontWeight: 600, color: '#111827' }}>Balance</Typography>
              <Typography sx={{ fontWeight: 600, color: item.balance > 0 ? '#DC2626' : '#047857' }}>{money(item.balance)}</Typography>
            </Box>
            <Box sx={{ textAlign: { xs: 'left', md: 'right' }, color: '#6B7280', fontWeight: 700, fontSize: 13 }}>
              <div>Created on {formatDate(item.date)}</div>
              <div>Due on {formatDate(item.dueDate || item.date)}</div>
              {paidBeforeRefunds > 0 && <div>Payment received: {money(paidBeforeRefunds)}</div>}
              {Number(item.refunded || 0) > 0 && <div>Refunded: {money(item.refunded)}</div>}
            </Box>
          </Box>

          <Box sx={{ p: 2.5, borderRadius: '16px', border: '1px solid #E5E7EB', bgcolor: '#fff' }}>
            <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', md: '1fr 1fr 180px' }, gap: 3, mb: 3 }}>
              <Box>
                <Typography sx={{ fontWeight: 600, color: '#111827', mb: 0.5 }}>From</Typography>
                <Typography sx={{ fontWeight: 600 }}>Mr. BioMed Tech Services</Typography>
                <Typography sx={{ color: '#4B5563', fontSize: 13 }}>555 N. 5th Street Suite 109</Typography>
                <Typography sx={{ color: '#4B5563', fontSize: 13 }}>Garland, TX 75040</Typography>
              </Box>
              <Box>
                <Typography sx={{ fontWeight: 600, color: '#111827', mb: 0.5 }}>To</Typography>
                <Typography sx={{ fontWeight: 600 }}>{item.customer}</Typography>
                <Typography sx={{ color: '#4B5563', fontSize: 13 }}>{item.facility}</Typography>
                <Typography sx={{ color: '#4B5563', fontSize: 13 }}>{item.customerEmail || '-'}</Typography>
              </Box>
              <Box>
                <Typography sx={{ color: '#6B7280', fontSize: 13 }}><strong>Invoice</strong> {item.number}</Typography>
                <Typography sx={{ color: '#6B7280', fontSize: 13 }}><strong>Related</strong> {item.relatedNumber}</Typography>
                <Typography sx={{ color: '#6B7280', fontSize: 13 }}><strong>Type</strong> {billingTypeLabel(item)}</Typography>
              </Box>
            </Box>

            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell sx={{ fontWeight: 600 }}>Item</TableCell>
                  <TableCell sx={{ fontWeight: 600 }} align="right">{serviceInvoice ? 'Qty' : 'Quantity'}</TableCell>
                  <TableCell sx={{ fontWeight: 600 }} align="right">Price</TableCell>
                  <TableCell sx={{ fontWeight: 600 }} align="right">Total</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {lineRows.map((line, index) => (
                  <TableRow key={`${line.label}-${index}`}>
                    <TableCell>
                      <Typography sx={{ fontWeight: 600, color: '#111827' }}>{line.label}</Typography>
                      <Typography sx={{ color: '#6B7280', fontSize: 12 }}>{line.meta}</Typography>
                    </TableCell>
                    <TableCell align="right">{line.quantity}</TableCell>
                    <TableCell align="right">{money(line.price)}</TableCell>
                    <TableCell align="right" sx={{ fontWeight: 600 }}>{money(line.total)}</TableCell>
                  </TableRow>
                ))}
                <TableRow>
                  <TableCell colSpan={3} align="right" sx={{ fontWeight: 600 }}>Subtotal</TableCell>
                  <TableCell align="right">{money(rawSubtotal)}</TableCell>
                </TableRow>
                <TableRow>
                  <TableCell colSpan={3} align="right" sx={{ fontWeight: 600 }}>Tax</TableCell>
                  <TableCell align="right">{money(rawTax)}</TableCell>
                </TableRow>
                <TableRow>
                  <TableCell colSpan={3} align="right" sx={{ fontWeight: 600 }}>Discount</TableCell>
                  <TableCell align="right">{money(rawDiscount)}</TableCell>
                </TableRow>
                <TableRow>
                  <TableCell colSpan={3} align="right" sx={{ fontWeight: 600, fontSize: 16 }}>Total</TableCell>
                  <TableCell align="right" sx={{ fontWeight: 600, fontSize: 16 }}>{money(item.amount)}</TableCell>
                </TableRow>
                {Number(item.refunded || 0) > 0 && [
                  ['Paid', money(paidBeforeRefunds)],
                  ...refundLines({ ...(item.raw as InvoiceRefunds), amount_paid: paidBeforeRefunds }, money),
                ].map(([label, amount], index) => (
                  <TableRow key={`${label}-${index}`}>
                    <TableCell colSpan={3} align="right" sx={{ fontWeight: 600 }}>{label}</TableCell>
                    <TableCell align="right">{amount}</TableCell>
                  </TableRow>
                ))}
                <TableRow>
                  <TableCell colSpan={3} align="right" sx={{ fontWeight: 600 }}>Balance Due</TableCell>
                  <TableCell align="right" sx={{ fontWeight: 600, color: item.balance > 0 ? '#DC2626' : '#047857' }}>{money(item.balance)}</TableCell>
                </TableRow>
              </TableBody>
            </Table>

            <Box sx={{ mt: 2 }}>
              {currentTransactions.filter(transaction => transaction.transaction_type === 'payment' || transaction.transaction_type === 'refund').map((transaction, index) => (
                <Typography key={`${transaction.reference_number}-${index}`} sx={{ color: '#4B5563', fontSize: 13, textAlign: 'right' }}>
                  {transaction.transaction_type === 'refund' ? 'Refund' : 'Payment'} {money(transaction.amount)} {transaction.transaction_type === 'refund' ? 'sent' : 'received'} {formatDate(transaction.created_at)} by {methodLabel(transaction.payment_method)}
                  {transaction.reference_number ? ` - ${transaction.reference_number}` : ''}
                </Typography>
              ))}
            </Box>
          </Box>
        </Card>

        <Box sx={{ display: 'grid', gap: 2 }}>
          <Card sx={{ p: 2.4, borderRadius: '18px', border: '1px solid #E5E7EB' }}>
            <Typography sx={{ fontWeight: 600, color: '#1E1B4B', mb: 1 }}>Account Summary</Typography>
            <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' }, gap: 1 }}>
              <Kpi label="Account Total" value={money(accountTotal)} color="#6550BD" />
              <Kpi label="Collected" value={money(accountPaid)} color="#059669" />
              <Kpi label="Balance" value={money(accountBalance)} color={accountBalance > 0 ? '#DC2626' : '#059669'} />
              <Kpi label="Records" value={String(accountItems.length)} color="#2563EB" />
            </Box>
          </Card>

          <Card sx={{ p: 2.4, borderRadius: '18px', border: '1px solid #E5E7EB' }}>
            <Typography sx={{ fontWeight: 600, color: '#1E1B4B', mb: 1 }}>Account Transaction Ledger</Typography>
            <Box sx={{ maxHeight: 360, overflow: 'auto', display: 'grid', gap: 1 }}>
              {accountTransactions.length === 0 ? (
                <Typography sx={{ color: '#9CA3AF', fontWeight: 700 }}>No account transactions found.</Typography>
              ) : accountTransactions.map((transaction, index) => (
                <Box key={`${transaction.invoiceNumber}-${transaction.reference_number || index}`} sx={{ p: 1.4, borderRadius: '12px', bgcolor: '#F8FAFC', border: '1px solid #EEF2F7' }}>
                  <Box sx={{ display: 'flex', justifyContent: 'space-between', gap: 1 }}>
                    <Typography sx={{ fontWeight: 600, color: '#111827', fontSize: 13 }}>{methodLabel(transaction.transaction_type)}</Typography>
                    <Typography sx={{ fontWeight: 600, color: transaction.transaction_type === 'refund' ? '#DC2626' : '#047857', fontSize: 13 }}>{money(transaction.amount)}</Typography>
                  </Box>
                  <Typography sx={{ color: '#6B7280', fontSize: 12 }}>{transaction.description || transaction.invoiceNumber}</Typography>
                  <Typography sx={{ color: '#94A3B8', fontSize: 11 }}>
                    {transaction.invoiceNumber} - {formatDate(transaction.created_at)} - {methodLabel(transaction.payment_method)}
                    {transaction.reference_number ? ` - ${transaction.reference_number}` : ''}
                  </Typography>
                </Box>
              ))}
            </Box>
          </Card>
        </Box>
      </Box>
    </Box>
  )
})

BillingDetailsV2.displayName = 'BillingDetailsV2'

const BillingDetails = ({ item }: { item: BillingItem }) => {
  const service = item.source === 'service' ? item.raw as ServiceRequestQuotationList : null
  return (
    <Box sx={{ p: 2.5, bgcolor: '#FBFCFF' }}>
      <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' }, gap: 3 }}>
        <Box>
          <Typography sx={{ fontWeight: 600, color: '#1E1B4B', mb: 1 }}>Billing Details</Typography>
          <Typography sx={{ color: '#6B7280', fontWeight: 700 }}>{item.description}</Typography>
          <Typography sx={{ color: '#8B95A7', fontSize: 13 }}>Issued: {formatDate(item.date)} · Due: {formatDate(item.dueDate || item.date)}</Typography>
          <Typography sx={{ color: '#8B95A7', fontSize: 13 }}>Payment method: {methodLabel(item.paymentMethod)}</Typography>
        </Box>
        <Box>
          <Typography sx={{ fontWeight: 600, color: '#1E1B4B', mb: 1 }}>Payment History</Typography>
          {service?.payments?.length ? service.payments.map(payment => (
            <Box key={payment.id} sx={{ display: 'flex', gap: 1, alignItems: 'center', p: 1.5, mb: 1, borderRadius: '12px', bgcolor: '#F0FDF4' }}>
              <CheckCircleIcon sx={{ color: '#10B981', fontSize: 18 }} />
              <Box>
                <Typography sx={{ fontWeight: 600, color: '#047857', fontSize: 13 }}>{money(payment.amount)} · {methodLabel(payment.payment_method)}</Typography>
                <Typography sx={{ color: '#8B95A7', fontSize: 12 }}>Ref: {payment.reference_number || '-'} · {formatDate(payment.paid_at)}</Typography>
              </Box>
            </Box>
          )) : (
            <Typography sx={{ color: '#9CA3AF', fontWeight: 700 }}>No separate payment history available for this record.</Typography>
          )}
        </Box>
      </Box>
    </Box>
  )
}

export default Billing
