/**
 * Service or inspection quotations made before any request: listed, made,
 * changed, viewed, saved as a PDF and sent to the customer by email or link,
 * with the customer's answer (accepted, or changes asked for) shown.
 * Who may do which is the "service-requests" or "inspections" row of the
 * permission matrix, for staff only, as the server checks.
 */
import { useDeferredValue, useMemo, useState, type MouseEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Alert, Box, Button, Checkbox, Chip, CircularProgress, Dialog, DialogActions, DialogContent, FormControlLabel, IconButton, ListItemIcon,
  ListItemText, Menu, MenuItem, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, TextField, Typography,
} from '@mui/material'
import AddIcon from '@mui/icons-material/Add'
import CloseIcon from '@mui/icons-material/Close'
import DeleteOutlineIcon from '@mui/icons-material/DeleteOutline'
import DescriptionOutlinedIcon from '@mui/icons-material/DescriptionOutlined'
import DownloadOutlinedIcon from '@mui/icons-material/DownloadOutlined'
import EditOutlinedIcon from '@mui/icons-material/EditOutlined'
import EmailOutlinedIcon from '@mui/icons-material/EmailOutlined'
import LinkIcon from '@mui/icons-material/Link'
import MoreVertIcon from '@mui/icons-material/MoreVert'
import PrintOutlinedIcon from '@mui/icons-material/PrintOutlined'
import VisibilityOutlinedIcon from '@mui/icons-material/VisibilityOutlined'
import { toast } from 'react-toastify'
import {
  createCustomerQuotation, deleteCustomerQuotation, fetchCustomerQuotations, updateCustomerQuotation,
  type CustomerQuotation, type CustomerQuotationIn, type QuotationKind, type QuotationLine, type QuotationResponseStatus,
} from '@/api/customerQuotations'
import { fetchFacilities, type Facility } from '@/api/facilities'
import ServiceInvoiceFrame from '@/components/Billing/ServiceInvoiceFrame'
import SearchableSelect from '@/components/SearchableSelect'
import { ListPagination } from '@/components/ui'
import { hasPermission } from '@/config/permissions'
import ServiceInvoiceShareDialog, { type ServiceInvoiceShareTarget } from '@/pages/Sales/ServiceInvoiceShareDialog'
import { useAuthStore } from '@/stores/authStore'
import { downloadQuotationPdf, quotationHtml, quotationTotals } from '@/utils/customerQuotationDocument'
import { facilityAddressLines } from '@/utils/facilityAddress'
import { printHtmlDocument } from '@/utils/printHtmlDocument'
import { asUtc } from '@/utils/attendanceTime'

const PAGE_SIZE = 25
const MODULE = { service: 'service-requests', inspection: 'inspections' } as const
const TITLE = { service: 'Service Quotations', inspection: 'Inspection Quotations' }
const EMAIL_PATTERN = /^[^@\s]+@[^@\s]+\.[^@\s]+$/
const money = (amount: number | string) => `$${Number(amount || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
const date = (value: string | null) => (value ? new Date(value).toLocaleDateString('en-US') : '-')
// The server's timestamps are UTC without a zone mark.
const answeredOn = (value: string | null | undefined) => (value ? new Date(asUtc(value)).toLocaleDateString('en-US') : '')
const RESPONSE_CHIP: Record<QuotationResponseStatus, { label: string; color: string; bg: string }> = {
  accepted: { label: 'Accepted', color: '#047857', bg: '#ECFDF5' },
  changes_requested: { label: 'Changes requested', color: '#B45309', bg: '#FFFBEB' },
}

/** What the customer answered through the link, for staff. */
const ResponseNote = ({ quotation }: { quotation: CustomerQuotation }) => {
  if (!quotation.response_status) return null
  const who = `${quotation.response_name}${quotation.response_email ? ` (${quotation.response_email})` : ''}`
  return (
    <Alert severity={quotation.response_status === 'accepted' ? 'success' : 'warning'} sx={{ '& .MuiAlert-message': { minWidth: 0 } }}>
      {quotation.response_status === 'accepted'
        ? `Accepted by ${who} on ${answeredOn(quotation.responded_at)}.`
        : `${who} asked for changes on ${answeredOn(quotation.responded_at)}:`}
      {quotation.response_message && (
        <Typography component="div" sx={{ mt: 0.5, whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{quotation.response_message}</Typography>
      )}
    </Alert>
  )
}

const problem = (error: any, fallback: string) => {
  const detail = error?.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail) && detail[0]?.msg) return String(detail[0].msg)
  return fallback
}

const emptyLine = (): QuotationLine => ({ item_type: 'part', description: '', quantity: '1', unit_price: '' })
const isLabor = (line: QuotationLine) => line.item_type.trim().toLowerCase() === 'labor'
const LINE_TYPES = [{ value: 'part', label: 'Part' }, { value: 'labor', label: 'Labor' }, { value: 'other', label: 'Other' }]

// The address as reports print it, on one line.
const facilityAddress = (facility: Facility) => {
  const { street, line2 } = facilityAddressLines(facility)
  return [street, line2].filter(Boolean).join(', ')
}

// ---------------------------------------------------------------- the form

interface FormProps {
  kind: QuotationKind
  quotation: CustomerQuotation | null
  onDone: () => void
}

const QuotationForm = ({ kind, quotation, onDone }: FormProps) => {
  const queryClient = useQueryClient()
  const [form, setForm] = useState<CustomerQuotationIn>(() => ({
    kind,
    facility_id: quotation?.facility_id ?? null,
    customer_name: quotation?.customer_name ?? '',
    customer_email: quotation?.customer_email ?? '',
    customer_phone: quotation?.customer_phone ?? '',
    customer_address: quotation?.customer_address ?? '',
    notes: quotation?.notes ?? '',
    valid_until: quotation?.valid_until ?? '',
    no_tax: quotation?.no_tax ?? false,
    line_items: quotation?.line_items.map(line => ({ ...line })) ?? [emptyLine()],
  }))
  const [exempt, setExempt] = useState(Boolean(quotation?.tax_exempt))
  const [facilitySearch, setFacilitySearch] = useState('')
  const deferredFacilitySearch = useDeferredValue(facilitySearch.trim())
  const facilities = useQuery({
    queryKey: ['quotation-facilities', deferredFacilitySearch],
    queryFn: () => fetchFacilities({ search: deferredFacilitySearch || undefined, limit: 50 }),
    placeholderData: previous => previous,
  })
  const facilityList = facilities.data?.items ?? []
  const facilityOptions = useMemo(() => {
    const options = facilityList.map(facility => ({ value: facility.id, label: facility.name, secondary: [facility.city, facility.state].filter(Boolean).join(', ') }))
    // The facility already chosen stays on offer while the search shows others.
    if (form.facility_id && !options.some(option => option.value === form.facility_id) && quotation?.facility_id === form.facility_id) {
      options.unshift({ value: form.facility_id, label: quotation.facility_name || 'Facility', secondary: '' })
    }
    return options
  }, [facilityList, form.facility_id, quotation])

  const set = <K extends keyof CustomerQuotationIn>(key: K, value: CustomerQuotationIn[K]) => setForm(prev => ({ ...prev, [key]: value }))
  const setLine = (index: number, change: Partial<QuotationLine>) => setForm(prev => ({
    ...prev,
    line_items: prev.line_items.map((line, at) => (at === index ? { ...line, ...change } : line)),
  }))
  const totals = quotationTotals(form.line_items, exempt || form.no_tax)
  // The usual types, then any of this quotation's own ("PM", "Test"), so another line can use them too.
  const typeOptions = [
    ...LINE_TYPES,
    ...[...new Set(form.line_items.map(line => line.item_type))]
      .filter(type => !LINE_TYPES.some(known => known.value === type.trim().toLowerCase()))
      .map(type => ({ value: type, label: type, secondary: 'Taxed as Other' })),
  ]

  const chooseFacility = (value: number | '') => {
    if (!value) {
      setForm(prev => ({ ...prev, facility_id: null }))
      setExempt(false)
      return
    }
    const facility = facilityList.find(item => item.id === value)
    if (!facility) return
    setExempt(Boolean(facility.tax_exemption))
    // The facility's own details to start with; each can still be changed.
    setForm(prev => ({
      ...prev,
      facility_id: facility.id,
      customer_name: facility.billing_name || facility.contact_person || facility.name,
      customer_email: facility.billing_email || facility.email || '',
      customer_phone: facility.phone || '',
      customer_address: facilityAddress(facility),
    }))
  }

  const lineProblem = form.line_items.some(line => !String(line.description).trim()
    || !(Number(line.quantity) > 0) || !(Number(line.unit_price || 0) >= 0))
  const emailProblem = Boolean(form.customer_email?.trim()) && !EMAIL_PATTERN.test(form.customer_email!.trim())
  const ready = Boolean(form.customer_name.trim()) && form.line_items.length > 0 && !lineProblem && !emailProblem

  const save = useMutation({
    mutationFn: () => {
      const payload: CustomerQuotationIn = {
        ...form,
        customer_email: form.customer_email?.trim() || null,
        customer_phone: form.customer_phone?.trim() || null,
        customer_address: form.customer_address?.trim() || null,
        notes: form.notes?.trim() || null,
        valid_until: form.valid_until || null,
        // To the cent, as the server keeps them.
        line_items: form.line_items.map(line => ({
          item_type: line.item_type,
          description: String(line.description).trim(),
          quantity: Number(Number(line.quantity).toFixed(2)),
          // A line with no price, such as a note on the work, is $0.
          unit_price: Number(Number(line.unit_price || 0).toFixed(2)),
          // Labor is never taxed, so only another line can be left untaxed.
          ...(line.no_tax && !isLabor(line) ? { no_tax: true } : {}),
        })),
      }
      return quotation ? updateCustomerQuotation(quotation.id, payload) : createCustomerQuotation(payload)
    },
    onSuccess: saved => {
      toast.success(`Quotation ${saved.quotation_number} ${quotation ? 'updated' : 'created'}`)
      queryClient.invalidateQueries({ queryKey: ['customer-quotations'] })
      onDone()
    },
    onError: error => toast.error(problem(error, 'The quotation could not be saved')),
  })

  return (
    <Box sx={{ display: 'grid', gap: 2.5 }}>
      <Typography variant="overline" sx={{ color: '#6550BD', fontWeight: 700 }}>
        {quotation ? `Edit ${quotation.quotation_number}` : 'New quotation'}
      </Typography>
      {quotation?.response_status && (
        <>
          <ResponseNote quotation={quotation} />
          <Alert severity="info">
            Saving a change the customer would see clears this answer, so the customer can accept the quotation as it then reads.
          </Alert>
        </>
      )}
      <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', md: 'repeat(3, 1fr)' }, gap: 2 }}>
        <SearchableSelect<number>
          label="Facility"
          value={form.facility_id ?? ''}
          options={facilityOptions}
          onChange={chooseFacility}
          onInputChange={setFacilitySearch}
          serverFiltered
          loading={facilities.isFetching}
          helperText="Optional: leave empty for an outside customer"
          noOptionsText="No matching facilities"
        />
        <TextField size="small" required label="Customer name" value={form.customer_name} onChange={e => set('customer_name', e.target.value)} />
        <TextField size="small" label="Customer email" value={form.customer_email ?? ''} onChange={e => set('customer_email', e.target.value)}
          error={emailProblem} helperText={emailProblem ? 'Enter a valid email address' : ' '} />
        <TextField size="small" label="Customer phone" value={form.customer_phone ?? ''} onChange={e => set('customer_phone', e.target.value)} />
        <TextField size="small" label="Customer address" value={form.customer_address ?? ''} onChange={e => set('customer_address', e.target.value)} />
        <TextField size="small" type="date" label="Valid until" InputLabelProps={{ shrink: true }} value={form.valid_until ?? ''} onChange={e => set('valid_until', e.target.value)} />
      </Box>

      <Box>
        <Typography sx={{ color: '#1E1B4B', fontWeight: 600, mb: 1 }}>Lines</Typography>
        <Box sx={{ display: 'grid', gap: 1.5 }}>
          {form.line_items.map((line, index) => {
            const lineTotal = quotationTotals([line], true).subtotal / 100
            const taxed = !isLabor(line) && !line.no_tax && !exempt && !form.no_tax
            return (
              <Box key={index} sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr 1fr', md: '170px minmax(0,1fr) 100px 130px 84px 110px 40px' }, gap: 1.5, alignItems: 'start' }}>
                <SearchableSelect<string>
                  label="Type"
                  value={line.item_type}
                  options={typeOptions}
                  allowClear={false}
                  onChange={value => { if (value) setLine(index, { item_type: value }) }}
                  // A type of its own, such as PM or Test: taxed as Other is.
                  onCreate={text => setLine(index, { item_type: text.slice(0, 40) })}
                  placeholder="Type or add one"
                  noOptionsText="Type a name to add it"
                />
                <TextField size="small" required multiline minRows={1} maxRows={12} label="Description" value={line.description} onChange={e => setLine(index, { description: e.target.value })} inputProps={{ maxLength: 5000 }} />
                <TextField size="small" required type="number" label="Qty" value={line.quantity} onChange={e => setLine(index, { quantity: e.target.value })} inputProps={{ min: 0.01, step: 1 }} />
                <TextField size="small" type="number" label="Unit price" placeholder="0.00" value={line.unit_price} onChange={e => setLine(index, { unit_price: e.target.value })} inputProps={{ min: 0, step: 0.01 }} />
                <FormControlLabel
                  sx={{ m: 0 }}
                  // Labor is never taxed; nothing is when the whole quotation isn't.
                  disabled={isLabor(line) || exempt || form.no_tax}
                  control={<Checkbox size="small" checked={taxed} onChange={e => setLine(index, { no_tax: !e.target.checked })} />}
                  label={<Typography variant="body2">Taxed</Typography>}
                />
                <Typography sx={{ fontWeight: 700, textAlign: 'right', color: '#1E1B4B', pt: 1 }}>{money(lineTotal)}</Typography>
                <IconButton aria-label="Remove line" disabled={form.line_items.length === 1}
                  onClick={() => setForm(prev => ({ ...prev, line_items: prev.line_items.filter((_, at) => at !== index) }))}>
                  <DeleteOutlineIcon fontSize="small" />
                </IconButton>
              </Box>
            )
          })}
        </Box>
        <Button size="small" startIcon={<AddIcon />} onClick={() => set('line_items', [...form.line_items, emptyLine()])} sx={{ mt: 1 }}>Add line</Button>
      </Box>

      <TextField size="small" label="Notes" multiline minRows={2} value={form.notes ?? ''} onChange={e => set('notes', e.target.value)} inputProps={{ maxLength: 5000 }} />

      <Box sx={{ justifySelf: 'end', display: 'grid', gridTemplateColumns: 'auto auto', columnGap: 3, rowGap: 0.5, minWidth: 260 }}>
        <FormControlLabel
          sx={{ gridColumn: '1 / -1', justifySelf: 'end', mr: 0 }}
          control={<Checkbox size="small" checked={form.no_tax} onChange={e => set('no_tax', e.target.checked)} />}
          label="No tax on this quotation"
        />
        <Typography sx={{ color: '#475569' }}>Subtotal</Typography><Typography sx={{ textAlign: 'right' }}>{money(totals.subtotal / 100)}</Typography>
        <Typography sx={{ color: '#475569' }}>{form.no_tax ? 'No tax' : exempt ? 'Tax (Exempt)' : 'Tax (8.25% on taxed lines, labor not taxed)'}</Typography>
        <Typography sx={{ textAlign: 'right' }}>{money(totals.tax / 100)}</Typography>
        <Typography sx={{ fontWeight: 800 }}>Total</Typography><Typography sx={{ fontWeight: 800, textAlign: 'right' }}>{money(totals.total / 100)}</Typography>
      </Box>

      <Box sx={{ display: 'flex', justifyContent: 'flex-end', gap: 1 }}>
        <Button onClick={onDone} sx={{ color: '#6B7280' }}>Cancel</Button>
        <Button variant="contained" disabled={!ready || save.isPending} onClick={() => save.mutate()}
          sx={{ backgroundColor: '#6550BD', '&:hover': { backgroundColor: '#4E3D9E' } }}>
          {save.isPending ? <CircularProgress size={16} sx={{ color: '#fff' }} /> : quotation ? 'Save changes' : 'Create quotation'}
        </Button>
      </Box>
    </Box>
  )
}

// ---------------------------------------------------------------- the list

interface Props {
  open: boolean
  onClose: () => void
  kind: QuotationKind
}

type QuotationUser = { role?: string; facility_id?: number | null } | null | undefined

// Staff only: a Super Admin, or an Admin not bound to a facility.
const isStaff = (user: QuotationUser) => user?.role === 'superadmin' || (user?.role === 'admin' && !user?.facility_id)

/** Whether this person sees the Quotations button: staff who can view the module. */
export const canSeeQuotations = (user: (QuotationUser & Parameters<typeof hasPermission>[0]), kind: QuotationKind) =>
  isStaff(user) && hasPermission(user, MODULE[kind], 'view')

const CustomerQuotationsDialog = ({ open, onClose, kind }: Props) => {
  const queryClient = useQueryClient()
  const user = useAuthStore(state => state.user)
  const staff = isStaff(user)
  const can = (action: 'add' | 'edit' | 'delete') => staff && hasPermission(user, MODULE[kind], action)
  const [search, setSearch] = useState('')
  const deferredSearch = useDeferredValue(search.trim())
  const [page, setPage] = useState(1)
  const [editing, setEditing] = useState<CustomerQuotation | 'new' | null>(null)
  const [viewing, setViewing] = useState<CustomerQuotation | null>(null)
  const [shareTarget, setShareTarget] = useState<ServiceInvoiceShareTarget | null>(null)
  const [menu, setMenu] = useState<{ anchor: HTMLElement; quotation: CustomerQuotation } | null>(null)
  const [downloading, setDownloading] = useState(false)

  const list = useQuery({
    queryKey: ['customer-quotations', kind, deferredSearch, page],
    queryFn: () => fetchCustomerQuotations({ kind, search: deferredSearch, skip: (page - 1) * PAGE_SIZE, limit: PAGE_SIZE }),
    enabled: open && staff,
    placeholderData: previous => previous,
  })
  const items = list.data?.items ?? []

  const remove = useMutation({
    mutationFn: (quotation: CustomerQuotation) => deleteCustomerQuotation(quotation.id),
    onSuccess: (_, quotation) => {
      toast.success(`Quotation ${quotation.quotation_number} deleted`)
      queryClient.invalidateQueries({ queryKey: ['customer-quotations'] })
    },
    onError: error => toast.error(problem(error, 'The quotation could not be deleted')),
  })

  const download = async (quotation: CustomerQuotation) => {
    setDownloading(true)
    try {
      await downloadQuotationPdf(quotation)
    } catch {
      toast.error('The PDF could not be made. Use Print and save as PDF instead.')
    } finally {
      setDownloading(false)
    }
  }

  const act = (action: (quotation: CustomerQuotation) => void) => () => {
    const quotation = menu!.quotation
    setMenu(null)
    action(quotation)
  }

  const close = () => {
    setEditing(null)
    onClose()
  }

  return (
    <Dialog open={open} onClose={close} maxWidth="lg" fullWidth PaperProps={{ sx: { borderRadius: '24px', overflow: 'hidden' } }}>
      <Box sx={{ background: '#6550BD', px: 3.5, py: 3, display: 'flex', alignItems: 'center', gap: 2 }}>
        <Box sx={{ width: 48, height: 48, borderRadius: '14px', background: 'rgba(255,255,255,0.2)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
          <DescriptionOutlinedIcon sx={{ color: '#fff', fontSize: '1.5rem' }} />
        </Box>
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <Typography variant="h6" sx={{ color: '#fff', fontWeight: 700 }}>{TITLE[kind]}</Typography>
          <Typography variant="caption" sx={{ color: 'rgba(255,255,255,0.75)' }}>
            Quote the work before there is a request, then send the customer a link to view it or save it as a PDF.
          </Typography>
        </Box>
        {can('add') && !editing && (
          <Button size="small" startIcon={<AddIcon />} onClick={() => setEditing('new')}
            sx={{ color: '#fff', borderColor: 'rgba(255,255,255,0.4)', border: '1px solid', borderRadius: '10px', fontSize: '0.75rem' }}>
            New Quotation
          </Button>
        )}
        <IconButton aria-label="Close" onClick={close} sx={{ color: '#fff', '&:hover': { background: 'rgba(255,255,255,0.12)' } }}>
          <CloseIcon />
        </IconButton>
      </Box>

      <DialogContent sx={{ p: 3.5 }}>
        {!staff && <Alert severity="info">Only a Super Admin or an Admin can work with quotations.</Alert>}
        {staff && editing && (
          <QuotationForm key={editing === 'new' ? 'new' : editing.id} kind={kind} quotation={editing === 'new' ? null : editing} onDone={() => setEditing(null)} />
        )}
        {staff && !editing && (
          <>
            <TextField size="small" fullWidth label="Search" placeholder="Number, customer, email or facility"
              value={search} onChange={e => { setSearch(e.target.value); setPage(1) }} sx={{ mb: 2 }} />
            {list.isError && <Alert severity="error">{problem(list.error, 'The quotations could not be loaded')}</Alert>}
            {list.isLoading ? <CircularProgress size={24} /> : !list.isError && (
              items.length === 0
                ? <Typography sx={{ color: '#6B7280', py: 4, textAlign: 'center' }}>{deferredSearch ? 'No quotation matches the search.' : 'No quotations yet.'}</Typography>
                : (
                  <TableContainer sx={{ border: '1px solid #EEF0F6', borderRadius: '14px' }}>
                    <Table size="small">
                      <TableHead>
                        <TableRow>
                          <TableCell sx={{ fontWeight: 700 }}>Quotation</TableCell>
                          <TableCell sx={{ fontWeight: 700 }}>Customer</TableCell>
                          <TableCell sx={{ fontWeight: 700, display: { xs: 'none', md: 'table-cell' } }}>Facility</TableCell>
                          <TableCell sx={{ fontWeight: 700 }} align="right">Total</TableCell>
                          <TableCell sx={{ fontWeight: 700, display: { xs: 'none', sm: 'table-cell' } }}>Date</TableCell>
                          <TableCell sx={{ fontWeight: 700, display: { xs: 'none', md: 'table-cell' } }}>Sent</TableCell>
                          <TableCell sx={{ fontWeight: 700 }}>Response</TableCell>
                          <TableCell sx={{ width: 48 }} />
                        </TableRow>
                      </TableHead>
                      <TableBody>
                        {items.map(quotation => (
                          <TableRow key={quotation.id} hover>
                            <TableCell sx={{ fontWeight: 700, whiteSpace: 'nowrap' }}>{quotation.quotation_number}</TableCell>
                            <TableCell sx={{ maxWidth: 260, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={quotation.customer_name}>{quotation.customer_name}</TableCell>
                            <TableCell sx={{ display: { xs: 'none', md: 'table-cell' }, maxWidth: 240, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={quotation.facility_name || ''}>{quotation.facility_name || '-'}</TableCell>
                            <TableCell align="right" sx={{ fontWeight: 700, whiteSpace: 'nowrap' }}>{money(quotation.total_amount)}</TableCell>
                            <TableCell sx={{ display: { xs: 'none', sm: 'table-cell' }, whiteSpace: 'nowrap' }}>{date(quotation.created_at)}</TableCell>
                            <TableCell sx={{ display: { xs: 'none', md: 'table-cell' }, whiteSpace: 'nowrap', color: quotation.link_sent_at ? '#047857' : '#9CA3AF' }}>
                              {quotation.link_sent_at ? date(quotation.link_sent_at) : 'Not sent'}
                            </TableCell>
                            <TableCell sx={{ whiteSpace: 'nowrap' }}>
                              {quotation.response_status ? (
                                <Chip size="small" label={RESPONSE_CHIP[quotation.response_status].label}
                                  title={`${quotation.response_name} on ${answeredOn(quotation.responded_at)}`}
                                  sx={{ fontWeight: 600, color: RESPONSE_CHIP[quotation.response_status].color, bgcolor: RESPONSE_CHIP[quotation.response_status].bg }} />
                              ) : quotation.expired ? (
                                <Typography variant="body2" sx={{ color: '#9CA3AF' }}>Expired</Typography>
                              ) : (
                                <Typography variant="body2" sx={{ color: '#9CA3AF' }}>{quotation.link_sent_at ? 'Waiting' : '-'}</Typography>
                              )}
                            </TableCell>
                            <TableCell>
                              <IconButton size="small" aria-label={`Actions for ${quotation.quotation_number}`}
                                onClick={(event: MouseEvent<HTMLElement>) => setMenu({ anchor: event.currentTarget, quotation })}>
                                <MoreVertIcon fontSize="small" />
                              </IconButton>
                            </TableCell>
                          </TableRow>
                        ))}
                      </TableBody>
                    </Table>
                    <ListPagination page={page} pageSize={PAGE_SIZE} total={list.data?.total ?? 0} onChange={setPage} />
                  </TableContainer>
                )
            )}
          </>
        )}
      </DialogContent>

      <Menu anchorEl={menu?.anchor} open={Boolean(menu)} onClose={() => setMenu(null)}>
        <MenuItem onClick={act(setViewing)}><ListItemIcon><VisibilityOutlinedIcon fontSize="small" /></ListItemIcon><ListItemText>View</ListItemText></MenuItem>
        <MenuItem disabled={downloading} onClick={act(quotation => void download(quotation))}><ListItemIcon><DownloadOutlinedIcon fontSize="small" /></ListItemIcon><ListItemText>Download PDF</ListItemText></MenuItem>
        {can('edit') && <MenuItem onClick={act(setEditing)}><ListItemIcon><EditOutlinedIcon fontSize="small" /></ListItemIcon><ListItemText>Edit</ListItemText></MenuItem>}
        {can('edit') && (
          <MenuItem onClick={act(quotation => setShareTarget({ invoiceId: quotation.id, invoiceNumber: quotation.quotation_number, channel: 'email', kind: 'quotation' }))}>
            <ListItemIcon><EmailOutlinedIcon fontSize="small" /></ListItemIcon><ListItemText>Send Email</ListItemText>
          </MenuItem>
        )}
        {can('edit') && (
          <MenuItem onClick={act(quotation => setShareTarget({ invoiceId: quotation.id, invoiceNumber: quotation.quotation_number, channel: 'link', kind: 'quotation' }))}>
            <ListItemIcon><LinkIcon fontSize="small" /></ListItemIcon><ListItemText>Copy Link</ListItemText>
          </MenuItem>
        )}
        {can('delete') && (
          <MenuItem onClick={act(quotation => {
            if (window.confirm(`Delete quotation ${quotation.quotation_number}? Its link stops working.`)) remove.mutate(quotation)
          })}>
            <ListItemIcon><DeleteOutlineIcon fontSize="small" sx={{ color: '#DC2626' }} /></ListItemIcon><ListItemText sx={{ color: '#DC2626' }}>Delete</ListItemText>
          </MenuItem>
        )}
      </Menu>

      <Dialog open={Boolean(viewing)} onClose={() => setViewing(null)} maxWidth="md" fullWidth>
        <DialogContent sx={{ p: 0, bgcolor: '#fff' }}>
          {viewing?.response_status && <Box sx={{ p: 2, pb: 0 }}><ResponseNote quotation={viewing} /></Box>}
          {viewing && <ServiceInvoiceFrame html={quotationHtml(viewing)} title={`Quotation ${viewing.quotation_number}`} />}
        </DialogContent>
        <DialogActions sx={{ px: 3, py: 2 }}>
          <Button onClick={() => setViewing(null)}>Close</Button>
          <Button startIcon={<PrintOutlinedIcon />} onClick={() => viewing && printHtmlDocument(`Quotation ${viewing.quotation_number}`, quotationHtml(viewing))}>Print</Button>
          <Button variant="contained" startIcon={<DownloadOutlinedIcon />} disabled={downloading} onClick={() => viewing && void download(viewing)}>
            {downloading ? 'Preparing...' : 'Download PDF'}
          </Button>
        </DialogActions>
      </Dialog>

      <ServiceInvoiceShareDialog target={shareTarget} onClose={() => setShareTarget(null)} />
    </Dialog>
  )
}

export default CustomerQuotationsDialog
