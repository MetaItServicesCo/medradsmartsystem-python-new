import { useState, useMemo } from 'react'
import { localIsoDate } from '@/utils/localDate'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Alert, Box, Button, Chip, Dialog, DialogActions,
  DialogContent, DialogTitle, FormControl, IconButton, InputLabel,
  ListItemIcon, Menu, MenuItem, Paper, Select, Table, TableBody, TableCell,
  TableContainer, TableHead, TableRow, TextField, Tooltip, Typography,
} from '@mui/material'
import AddIcon from '@mui/icons-material/Add'
import DeleteIcon from '@mui/icons-material/Delete'
import BeachAccessIcon from '@mui/icons-material/BeachAccess'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import HourglassEmptyIcon from '@mui/icons-material/HourglassEmpty'
import CancelIcon from '@mui/icons-material/Cancel'
import EventBusyIcon from '@mui/icons-material/EventBusy'
import ChevronLeftIcon from '@mui/icons-material/ChevronLeft'
import ChevronRightIcon from '@mui/icons-material/ChevronRight'
import MoreVertIcon from '@mui/icons-material/MoreVert'
import { toast } from 'react-toastify'
import { fetchLeaveRequests, createLeaveRequest, deleteLeaveRequest, fetchLeaveTypes } from '@/api/hr'
import ContextTableRow from '@/components/ContextTableRow'
import SearchableSelect from '@/components/SearchableSelect'
import {
  ListCard, PageHeader, StatTiles, StatusChip, cardSx, enterSx, hideBelow, listHeadCellSx, listTableSx, primaryActionSx, rowIconButtonSx,
} from '@/components/ui'

const STATUS_LOOK: Record<string, { dot: string; bg: string; ink: string }> = {
  pending:   { dot: '#F79009', bg: '#FFFAEB', ink: '#B54708' },
  approved:  { dot: '#12B76A', bg: '#ECFDF3', ink: '#067647' },
  rejected:  { dot: '#F04438', bg: '#FEF3F2', ink: '#B42318' },
  cancelled: { dot: '#98A2B3', bg: '#F2F4F7', ink: '#475467' },
}
const STATUS_VALUES = ['', 'pending', 'approved', 'rejected', 'cancelled'] as const

/** "Dec 3 – Dec 4, 2026", or one date when it is one day. */
const fmtRange = (start?: string | null, end?: string | null) => {
  if (!start) return '—'
  const a = new Date(start + 'T00:00:00'), b = new Date((end || start) + 'T00:00:00')
  const short = (d: Date) => d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
  if (!end || start === end) return fmt(start)
  return a.getFullYear() === b.getFullYear() ? `${short(a)} – ${short(b)}, ${b.getFullYear()}` : `${fmt(start)} – ${fmt(end)}`
}

const STATUS_META: Record<string, { label: string; color: 'default' | 'warning' | 'success' | 'error' | 'info'; icon: React.ReactNode }> = {
  pending:   { label: 'Pending',   color: 'warning', icon: <HourglassEmptyIcon fontSize="small" /> },
  approved:  { label: 'Approved',  color: 'success', icon: <CheckCircleIcon fontSize="small" /> },
  rejected:  { label: 'Rejected',  color: 'error',   icon: <CancelIcon fontSize="small" /> },
  cancelled: { label: 'Cancelled', color: 'default', icon: <EventBusyIcon fontSize="small" /> },
}

const CUSTOM_VALUE = '__custom__'
const fmt = (d?: string | null) => d ? new Date(d + 'T00:00:00').toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' }) : '—'
const EMPTY_FORM = { leave_type_id: '', custom_leave_name: '', start_date: '', end_date: '', reason: '' }

const ACTION_MENU_PAPER = {
  elevation: 12,
  sx: {
    minWidth: 190,
    borderRadius: '18px',
    border: '1px solid rgba(101,80,189,0.14)',
    boxShadow: '0 24px 60px rgba(30,27,75,0.18)',
    overflow: 'hidden',
  },
}

const ACTION_MENU_ITEM = {
  gap: 1,
  px: 2,
  py: 1.2,
  fontWeight: 600,
  color: '#1E1B4B',
  '& .MuiListItemIcon-root': { minWidth: 30, color: 'inherit' },
}

function LeaveCalendar({ approvedLeaves }: { approvedLeaves: any[] }) {
  const today = new Date()
  const [year, setYear] = useState(today.getFullYear())
  const [month, setMonth] = useState(today.getMonth())

  const leaveDates = useMemo(() => {
    const set = new Set<string>()
    for (const l of approvedLeaves) {
      const start = new Date(l.start_date + 'T00:00:00')
      const end   = new Date(l.end_date   + 'T00:00:00')
      for (let d = new Date(start); d <= end; d.setDate(d.getDate() + 1)) {
        set.add(localIsoDate(d))
      }
    }
    return set
  }, [approvedLeaves])

  const firstDay = new Date(year, month, 1).getDay()
  const daysInMonth = new Date(year, month + 1, 0).getDate()
  const monthName = new Date(year, month).toLocaleString('default', { month: 'long', year: 'numeric' })

  const cells: (number | null)[] = [...Array(firstDay).fill(null), ...Array.from({ length: daysInMonth }, (_, i) => i + 1)]
  while (cells.length % 7 !== 0) cells.push(null)

  const prev = () => { if (month === 0) { setMonth(11); setYear(y => y - 1) } else setMonth(m => m - 1) }
  const next = () => { if (month === 11) { setMonth(0); setYear(y => y + 1) } else setMonth(m => m + 1) }

  return (
    <Paper sx={{ ...cardSx, p: 2 }}>
      <Box sx={{ display: 'flex', alignItems: 'center', mb: 1.5 }}>
        <IconButton size="small" onClick={prev}><ChevronLeftIcon /></IconButton>
        <Typography variant="subtitle1" fontWeight={700} sx={{ flex: 1, textAlign: 'center' }}>{monthName}</Typography>
        <IconButton size="small" onClick={next}><ChevronRightIcon /></IconButton>
      </Box>
      <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(7, 1fr)', gap: 0.5 }}>
        {['Su','Mo','Tu','We','Th','Fr','Sa'].map(d => (
          <Typography key={d} variant="caption" align="center" fontWeight={700} color="text.secondary">{d}</Typography>
        ))}
        {cells.map((day, i) => {
          if (!day) return <Box key={i} />
          const key = `${year}-${String(month + 1).padStart(2, '0')}-${String(day).padStart(2, '0')}`
          const isLeave = leaveDates.has(key)
          const isToday = today.getFullYear() === year && today.getMonth() === month && today.getDate() === day
          return (
            <Box key={i} sx={{
              height: 32, display: 'flex', alignItems: 'center', justifyContent: 'center', borderRadius: 1,
              bgcolor: isLeave ? 'success.main' : isToday ? 'primary.light' : 'transparent',
              color: isLeave || isToday ? '#fff' : 'text.primary',
              fontWeight: isToday ? 700 : 400,
              fontSize: 13,
            }}>
              {day}
            </Box>
          )
        })}
      </Box>
      {leaveDates.size > 0 && (
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, mt: 1.5 }}>
          <Box sx={{ width: 12, height: 12, borderRadius: 0.5, bgcolor: 'success.main' }} />
          <Typography variant="caption" color="text.secondary">Approved leave</Typography>
        </Box>
      )}
    </Paper>
  )
}

export default function MyLeave() {
  const qc = useQueryClient()
  const [tab, setTab] = useState(0)
  const [dlg, setDlg] = useState(false)
  const [form, setForm] = useState<any>(EMPTY_FORM)
  const [cancelId, setCancelId] = useState<number | null>(null)
  const [actionAnchor, setActionAnchor] = useState<HTMLElement | null>(null)
  const [actionItem, setActionItem] = useState<any | null>(null)

  const statusFilter = STATUS_VALUES[tab] || undefined

  // Unfiltered — for KPI counts only
  const { data: allRaw } = useQuery({
    queryKey: ['my-leave-requests', 'all'],
    queryFn: () => fetchLeaveRequests(),
    staleTime: 0,
    refetchOnWindowFocus: true,
  })
  const allItems: any[] = Array.isArray(allRaw) ? allRaw : (allRaw as any)?.items ?? []

  // Filtered — for the table
  const { data: raw } = useQuery({
    queryKey: ['my-leave-requests', statusFilter ?? ''],
    queryFn: () => fetchLeaveRequests(statusFilter ? { status: statusFilter } : undefined),
    staleTime: 0,
    refetchOnWindowFocus: true,
  })
  const items: any[] = Array.isArray(raw) ? raw : (raw as any)?.items ?? []

  const { data: leaveTypesRaw } = useQuery({ queryKey: ['leave-types'], queryFn: fetchLeaveTypes })
  const leaveTypes: any[] = Array.isArray(leaveTypesRaw) ? leaveTypesRaw : (leaveTypesRaw as any)?.items ?? []
  const activeTypes = leaveTypes.filter((t: any) => t.is_active !== false)

  const { data: approvedRaw } = useQuery({
    queryKey: ['my-leave-requests', 'approved'],
    queryFn: () => fetchLeaveRequests({ status: 'approved' }),
    staleTime: 0,
    refetchOnWindowFocus: true,
  })
  const approved: any[] = Array.isArray(approvedRaw) ? approvedRaw : (approvedRaw as any)?.items ?? []

  const counts = useMemo(() => ({
    total:    allItems.length,
    pending:  allItems.filter((r: any) => r.status === 'pending').length,
    approved: allItems.filter((r: any) => r.status === 'approved').length,
    rejected: allItems.filter((r: any) => r.status === 'rejected').length,
    cancelled: allItems.filter((r: any) => r.status === 'cancelled').length,
  }), [allItems])

  const invalidate = () => qc.invalidateQueries({ queryKey: ['my-leave-requests'] })

  const createMut = useMutation({
    mutationFn: createLeaveRequest,
    onSuccess: () => {
      invalidate()
      toast.success('Leave request submitted')
      setDlg(false)
      setForm(EMPTY_FORM)
    },
    onError: (e: any) => toast.error(e?.response?.data?.detail ?? 'Failed to submit'),
  })

  const cancelMut = useMutation({
    mutationFn: deleteLeaveRequest,
    onSuccess: () => {
      invalidate()
      toast.success('Request cancelled')
      setCancelId(null)
    },
  })

  const isCustom = form.leave_type_id === CUSTOM_VALUE

  const handleSubmit = () => {
    if (!form.leave_type_id || !form.start_date || !form.end_date) {
      toast.error('Leave type, start date, and end date are required')
      return
    }
    if (isCustom && !form.custom_leave_name.trim()) {
      toast.error('Please enter a name for your custom leave')
      return
    }
    if (new Date(form.end_date) < new Date(form.start_date)) {
      toast.error('End date cannot be before start date')
      return
    }
    const reason = isCustom
      ? `${form.custom_leave_name.trim()}${form.reason ? ': ' + form.reason : ''}`
      : (form.reason || undefined)
    createMut.mutate({
      leave_type_id: isCustom ? null : Number(form.leave_type_id),
      start_date: form.start_date,
      end_date: form.end_date,
      reason,
    } as any)
  }

  const f = (k: string) => (e: any) => setForm((p: any) => ({ ...p, [k]: e.target.value }))
  const openActions = (event: React.MouseEvent<HTMLElement>, item: any) => {
    event.stopPropagation()
    setActionAnchor(event.currentTarget)
    setActionItem(item)
  }
  const closeActions = () => {
    setActionAnchor(null)
    setActionItem(null)
  }

  const dayCount = form.start_date && form.end_date && new Date(form.end_date) >= new Date(form.start_date)
    ? Math.round((new Date(form.end_date).getTime() - new Date(form.start_date).getTime()) / 86400000) + 1
    : 0

  return (
    <Box sx={{ minWidth: 0 }}>
      <PageHeader
        title="My Leave"
        subtitle="Ask for time off and follow what HR decided"
        icon={<BeachAccessIcon />}
        actions={<Button startIcon={<AddIcon />} variant="contained" onClick={() => setDlg(true)} sx={primaryActionSx}>Apply for Leave</Button>}
      />

      {/* Always counted from every request, whichever is shown. */}
      <StatTiles
        ariaLabel="Leave requests by status"
        selected={STATUS_VALUES[tab]}
        onSelect={value => setTab(Math.max(0, STATUS_VALUES.indexOf(value as typeof STATUS_VALUES[number])))}
        tiles={[
          { value: '', label: 'All requests', count: counts.total, color: '#98A2B3' },
          { value: 'pending', label: 'Pending', count: counts.pending, color: STATUS_LOOK.pending.dot },
          { value: 'approved', label: 'Approved', count: counts.approved, color: STATUS_LOOK.approved.dot },
          { value: 'rejected', label: 'Rejected', count: counts.rejected, color: STATUS_LOOK.rejected.dot },
          { value: 'cancelled', label: 'Cancelled', count: counts.cancelled, color: STATUS_LOOK.cancelled.dot },
        ]}
      />

      {/* Available leave types banner */}
      {activeTypes.length > 0 && (
        <Paper component="section" aria-label="Leave types offered by HR" sx={{ ...cardSx, p: { xs: 1.5, md: 2 }, mb: 2, ...enterSx }}>
          <Typography component="h2" sx={{ fontWeight: 600, color: '#1E1B4B', fontSize: 14, mb: 1 }}>
            Leave types offered by HR
          </Typography>
          <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1 }}>
            {activeTypes.map((t: any) => (
              <Chip
                key={t.id}
                size="small"
                label={`${t.name}${t.max_days_per_year > 0 ? ` · ${t.max_days_per_year}d/yr` : ''}${t.is_paid ? ' · Paid' : ' · Unpaid'}`}
                sx={{ bgcolor: t.color ? `${t.color}22` : 'primary.50', color: t.color ?? 'primary.main', border: `1px solid ${t.color ?? '#6550BD'}44`, fontWeight: 600 }}
              />
            ))}
          </Box>
        </Paper>
      )}

      <Box sx={{ display: 'grid', gap: 2, alignItems: 'start', gridTemplateColumns: { xs: 'minmax(0, 1fr)', lg: 'minmax(0, 1fr) 300px' } }}>
        <ListCard ariaLabel="Your leave requests" title="Requests" count={items.length}>
          <TableContainer className="list-scroll-panel">
            <Table size="small" stickyHeader sx={listTableSx}>
              <TableHead>
                <TableRow>
                  <TableCell sx={{ ...listHeadCellSx, width: { xs: '32%', sm: '18%' } }}>Type</TableCell>
                  <TableCell sx={{ ...listHeadCellSx, width: { xs: '34%', sm: '22%' } }}>Dates</TableCell>
                  <TableCell sx={{ ...listHeadCellSx, width: { xs: 124, sm: '15%' } }}>Status</TableCell>
                  <TableCell sx={{ ...listHeadCellSx, ...hideBelow('sm') }}>Your Reason</TableCell>
                  <TableCell sx={{ ...listHeadCellSx, ...hideBelow('md'), width: '18%' }}>HR Note</TableCell>
                  <TableCell sx={{ ...listHeadCellSx, width: { xs: 48, sm: 56 }, px: { xs: '4px !important' } }} aria-label="Actions" />
                </TableRow>
              </TableHead>
              <TableBody>
                {items.length === 0 ? (
                  <TableRow>
                    <TableCell colSpan={6} align="center" sx={{ py: 5, color: 'text.secondary' }}>
                      No leave requests yet. Click "Apply for Leave" to get started.
                    </TableCell>
                  </TableRow>
                ) : items.map((r: any) => {
                  const meta = STATUS_META[r.status] ?? STATUS_META.pending
                  const typeName = r.leave_type?.name ?? null
                  const isCustomLeave = !typeName
                  const displayName = typeName ?? (r.reason ? r.reason.split(':')[0] : 'Custom')
                  // A custom leave's reason is stored as "Name: reason"; the name is already its type.
                  const ownReason: string = (isCustomLeave && r.reason?.includes(': ') ? r.reason.slice(r.reason.indexOf(': ') + 2) : (isCustomLeave ? '' : r.reason)) || ''
                  return (
                    <ContextTableRow
                      key={r.id}
                      recordKey={`leave-request-${r.id}`}
                      recordLabel={`${displayName} · ${fmt(r.start_date)}`}
                      hover
                    >
                      <TableCell>
                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, flexWrap: 'wrap' }}>
                          <Box sx={{ width: 8, height: 8, borderRadius: '50%', bgcolor: r.leave_type?.color ?? (isCustomLeave ? '#6b7280' : '#6550BD'), flexShrink: 0 }} />
                          <Typography variant="body2" fontWeight={600} sx={{ color: '#1E1B4B' }}>
                            {displayName}
                          </Typography>
                          {isCustomLeave && <Chip size="small" label="Custom" sx={{ fontSize: 10, height: 16, ml: 0.5 }} />}
                        </Box>
                        {/* The reason column is hidden on a phone; the reason sits here instead. */}
                        {ownReason && <Typography variant="caption" noWrap title={ownReason} sx={{ display: { xs: 'block', sm: 'none' }, color: 'text.secondary' }}>{ownReason}</Typography>}
                      </TableCell>
                      <TableCell>
                        <Typography variant="body2" sx={{ fontWeight: 700, color: '#344054' }}>{fmtRange(r.start_date, r.end_date)}</Typography>
                        <Typography variant="caption" color="text.secondary">{r.total_days} {Number(r.total_days) === 1 ? 'day' : 'days'}</Typography>
                      </TableCell>
                      <TableCell>
                        {(() => { const look = STATUS_LOOK[r.status] ?? STATUS_LOOK.pending; return <StatusChip label={meta.label} dot={look.dot} bg={look.bg} ink={look.ink} /> })()}
                      </TableCell>
                      <TableCell data-leave-reason sx={hideBelow('sm')}>
                        {ownReason
                          ? <Tooltip title={ownReason}><Typography variant="body2" sx={{ display: 'block', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{ownReason}</Typography></Tooltip>
                          : <Typography variant="caption" color="text.disabled">—</Typography>}
                      </TableCell>
                      <TableCell sx={hideBelow('md')}>
                        {r.comments
                          ? <Tooltip title={r.comments}><Typography variant="body2" color="text.secondary" sx={{ display: 'block', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{r.comments}</Typography></Tooltip>
                          : <Typography variant="caption" color="text.disabled">—</Typography>}
                      </TableCell>
                      <TableCell>
                        {r.status === 'pending' && (
                          <Tooltip title="Actions">
                            <IconButton aria-label="Actions for this request" onClick={(event) => openActions(event, r)} sx={rowIconButtonSx}>
                              <MoreVertIcon fontSize="small" />
                            </IconButton>
                          </Tooltip>
                        )}
                      </TableCell>
                    </ContextTableRow>
                  )
                })}
              </TableBody>
            </Table>
          </TableContainer>
        </ListCard>

        <Box component="section" aria-label="Approved leave calendar" sx={{ minWidth: 0, maxWidth: { xs: 360, lg: 'none' }, ...enterSx }}>
          <Typography component="h2" sx={{ fontWeight: 600, color: '#1E1B4B', fontSize: 14.5, mb: 1 }}>Approved Leave Calendar</Typography>
          <LeaveCalendar approvedLeaves={approved} />
        </Box>
      </Box>

      <Menu anchorEl={actionAnchor} open={Boolean(actionAnchor)} onClose={closeActions} PaperProps={ACTION_MENU_PAPER}>
        {actionItem?.status === 'pending' && (
          <MenuItem
            sx={{ ...ACTION_MENU_ITEM, color: '#DC2626' }}
            onClick={() => {
              const item = actionItem
              closeActions()
              if (item) setCancelId(item.id)
            }}
          >
            <ListItemIcon><DeleteIcon fontSize="small" /></ListItemIcon>
            Cancel Request
          </MenuItem>
        )}
      </Menu>

      {/* Apply Dialog */}
      <Dialog open={dlg} onClose={() => { setDlg(false); setForm(EMPTY_FORM) }} maxWidth="xs" fullWidth>
        <DialogTitle>Apply for Leave</DialogTitle>
        <DialogContent sx={{ display: 'flex', flexDirection: 'column', gap: 2, pt: '16px !important' }}>
          <SearchableSelect<string>
            label="Leave Type"
            value={String(form.leave_type_id || '')}
            required
            options={[
              ...activeTypes.map((leaveType: any) => ({
                value: String(leaveType.id),
                label: leaveType.name,
                secondary: [
                  leaveType.max_days_per_year > 0 ? `Maximum ${leaveType.max_days_per_year} days/year` : '',
                  leaveType.is_paid ? 'Paid' : 'Unpaid',
                ].filter(Boolean).join(' - '),
                keywords: leaveType.description || '',
              })),
              { value: CUSTOM_VALUE, label: 'Other / Custom' },
            ]}
            onChange={value => setForm((previous: typeof EMPTY_FORM) => ({ ...previous, leave_type_id: value }))}
            placeholder="Search leave types..."
            noOptionsText="No matching leave types"
          />

          {isCustom && (
            <TextField
              label="Leave Name" size="small" fullWidth required
              value={form.custom_leave_name}
              onChange={f('custom_leave_name')}
              placeholder="e.g. Personal errand, Family emergency…"
            />
          )}

          <TextField label="Start Date" type="date" size="small" fullWidth required InputLabelProps={{ shrink: true }}
            value={form.start_date} onChange={f('start_date')} />
          <TextField label="End Date" type="date" size="small" fullWidth required InputLabelProps={{ shrink: true }}
            value={form.end_date} onChange={f('end_date')}
            inputProps={{ min: form.start_date }}
          />

          {dayCount > 0 && (
            <Alert severity="info" sx={{ py: 0.5 }}>
              {dayCount} day{dayCount !== 1 ? 's' : ''} requested
            </Alert>
          )}

          <TextField
            label={isCustom ? 'Reason (required for custom leave)' : 'Reason (optional)'}
            multiline rows={3} size="small" fullWidth
            value={form.reason} onChange={f('reason')}
            placeholder="Describe the reason for your leave…"
          />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => { setDlg(false); setForm(EMPTY_FORM) }}>Cancel</Button>
          <Button variant="contained" onClick={handleSubmit} disabled={createMut.isPending}>Submit Request</Button>
        </DialogActions>
      </Dialog>

      {/* Cancel confirm dialog */}
      <Dialog open={cancelId !== null} onClose={() => setCancelId(null)} maxWidth="xs">
        <DialogTitle>Cancel Leave Request?</DialogTitle>
        <DialogContent>
          <Typography>This will remove your pending leave request. This cannot be undone.</Typography>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setCancelId(null)}>Keep it</Button>
          <Button color="error" variant="contained" onClick={() => cancelMut.mutate(cancelId!)} disabled={cancelMut.isPending}>
            Cancel Request
          </Button>
        </DialogActions>
      </Dialog>
    </Box>
  )
}
