import { lazy, Suspense, useEffect, useState, useMemo, useRef } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { useAuthStore } from '@/stores/authStore'
import { canAccessModule } from '@/config/permissions'
import { localIsoDate } from '@/utils/localDate'
import { moneyIn, OVERTIME_CURRENCIES, OVERTIME_STATUS } from '@/utils/overtime'
import { apiErrorMessage } from '@/utils/apiError'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AnimatedNumber } from '@/components/motion'
import {
  Alert, Avatar, Box, Button, Card, CardContent, Checkbox, Chip, CircularProgress,
  Dialog, DialogActions, DialogContent, DialogTitle, Divider,
  FormControl, FormControlLabel, Grid, IconButton, InputAdornment, InputLabel, List, MenuItem,
  Paper, Select, Tab, Table, TableBody, TableCell, TableContainer, TablePagination,
  TableHead, TableRow, Tabs, TextField, Tooltip, Typography,
} from '@mui/material'
import AddIcon from '@mui/icons-material/Add'
import DownloadIcon from '@mui/icons-material/Download'
import AccessTimeIcon from '@mui/icons-material/AccessTime'
import AnnouncementIcon from '@mui/icons-material/Announcement'
import ArticleIcon from '@mui/icons-material/Article'
import AssignmentIcon from '@mui/icons-material/Assignment'
import BeachAccessIcon from '@mui/icons-material/BeachAccess'
import CalendarMonthIcon from '@mui/icons-material/CalendarMonth'
import ChevronLeftIcon from '@mui/icons-material/ChevronLeft'
import ChevronRightIcon from '@mui/icons-material/ChevronRight'
import DeleteIcon from '@mui/icons-material/Delete'
import EditIcon from '@mui/icons-material/Edit'
import EmojiEventsIcon from '@mui/icons-material/EmojiEvents'
import FolderIcon from '@mui/icons-material/Folder'
import GroupsIcon from '@mui/icons-material/Groups'
import MonetizationOnIcon from '@mui/icons-material/MonetizationOn'
import AttachMoneyIcon from '@mui/icons-material/AttachMoney'
import PeopleIcon from '@mui/icons-material/People'
import SearchIcon from '@mui/icons-material/Search'
import SpeedIcon from '@mui/icons-material/Speed'
import TimerIcon from '@mui/icons-material/Timer'
import TrendingUpIcon from '@mui/icons-material/TrendingUp'
import UploadFileIcon from '@mui/icons-material/UploadFile'
import VisibilityIcon from '@mui/icons-material/Visibility'
import VideoCallIcon from '@mui/icons-material/VideoCall'
import WorkIcon from '@mui/icons-material/Work'
import CheckIcon from '@mui/icons-material/Check'
import PolicyOutlinedIcon from '@mui/icons-material/PolicyOutlined'
import PublicOutlinedIcon from '@mui/icons-material/PublicOutlined'
import ScheduleOutlinedIcon from '@mui/icons-material/ScheduleOutlined'
import PaymentsOutlinedIcon from '@mui/icons-material/PaymentsOutlined'
import ReportProblemOutlinedIcon from '@mui/icons-material/ReportProblemOutlined'
import { StatSummary } from '@/components/ui'
import CloseIcon from '@mui/icons-material/Close'
import { toast } from 'react-toastify'

import {
  fetchHRDashboard, fetchHREmployees,
  fetchLeaveTypes, createLeaveType, updateLeaveType, deleteLeaveType,
  fetchLeaveRequests, createLeaveRequest, updateLeaveRequest, deleteLeaveRequest,
  fetchAttendancePolicies, createAttendancePolicy, updateAttendancePolicy, deleteAttendancePolicy,
  fetchHolidays, createHoliday, updateHoliday, deleteHoliday,
  fetchAnnouncements, createAnnouncement, updateAnnouncement, deleteAnnouncement,
  fetchJobOpenings, createJobOpening, updateJobOpening, deleteJobOpening,
  fetchCandidates, createCandidate, updateCandidate, deleteCandidate,
  fetchJobOffers, createJobOffer, updateJobOffer, deleteJobOffer,
  fetchOnboardingChecklists, createOnboardingChecklist, updateOnboardingChecklist, deleteOnboardingChecklist,
  fetchAwards, createAward, updateAward, deleteAward,
  fetchPromotions, createPromotion, updatePromotion, deletePromotion,
  fetchResignations, createResignation, updateResignation, deleteResignation,
  fetchTerminations, createTermination, updateTermination, deleteTermination,
  fetchPayrollConfigs, createPayrollConfig, updatePayrollConfig,
  fetchPayrollRuns, createPayrollRun, updatePayrollRun, processPayrollRun,
  fetchMeetings, createMeeting, updateMeeting, deleteMeeting, upsertMeetingMinutes,
  fetchDocumentCategories, createDocumentCategory, deleteDocumentCategory,
  fetchContractTypes, createContractType, deleteContractType,
  fetchDocumentTemplates, createDocumentTemplate, updateDocumentTemplate, deleteDocumentTemplate,
  fetchContractTemplates, createContractTemplate, updateContractTemplate, deleteContractTemplate,
  fetchEmployeeDocuments, createEmployeeDocument, updateEmployeeDocument, deleteEmployeeDocument,
  uploadEmployeeDocumentFile, downloadEmployeeDocument,
  fetchEmployeeContracts, createEmployeeContract, updateEmployeeContract, deleteEmployeeContract,
  fetchAcknowledgments, createAcknowledgment,
  fetchTimesheets, createTimesheet, updateTimesheet, deleteTimesheet, generateTimesheets, decideOvertime,
  downloadAttendanceSheet, downloadTimesheetSubmissions,
  fetchEmployeeSubmissions, reviewEmployeeSubmission,
  fetchEmployeePolicyAssignments, createEmployeePolicyAssignment, deleteEmployeePolicyAssignment,
} from '@/api/hr'
import {
  fetchAllAttendanceRegister, fetchAttendanceProfiles, fetchAttendanceRegister,
  type RegisterDay, type RegisterEntry,
} from '@/api/attendance'
import { formatUSPhone, formatUSPhoneInput } from '@/utils/formatters'
import { clock12, datesBetween, dayOfWeek, todayInZone, zoneShortName } from '@/utils/attendanceTime'
import SearchableSelect from '@/components/SearchableSelect'

// /hr/employees caps a page at 1000, and this install has over six thousand
// employees, so anything that must reach all of them searches rather than
// pages. Every query key below carries the limit it asked for.
const EMPLOYEE_PICKER_LIMIT = 1000
const EMPLOYEE_SEARCH_LIMIT = 50

// ── Nav ──────────────────────────────────────────────────────────────────────

const NAV = [
  { key: 'dashboard',   label: 'Dashboard',         icon: <SpeedIcon /> },
  { key: 'calendar',    label: 'Calendar',           icon: <CalendarMonthIcon /> },
  { key: 'employees',   label: 'Employees',          icon: <PeopleIcon /> },
  { key: 'org',         label: 'Organization',       icon: <GroupsIcon /> },
  { key: 'attendance',  label: 'Attendance',         icon: <AccessTimeIcon /> },
  { key: 'leave',       label: 'Leave Management',   icon: <BeachAccessIcon /> },
  { key: 'timesheets',  label: 'Timesheets',         icon: <TimerIcon /> },
  { key: 'recruitment', label: 'Recruitment',        icon: <WorkIcon /> },
  { key: 'lifecycle',   label: 'Employee Lifecycle', icon: <TrendingUpIcon /> },
  { key: 'payroll',     label: 'Payroll',            icon: <MonetizationOnIcon /> },
  { key: 'meetings',    label: 'Meetings',           icon: <VideoCallIcon /> },
  { key: 'documents',   label: 'Documents',          icon: <FolderIcon /> },
]

// ── Helpers ───────────────────────────────────────────────────────────────────

const fmt = (d?: string | null) => {
  if (!d) return '—'
  // "2026-12-15" is a calendar day; read as UTC it shows as the 14th in Texas.
  const day = /^\d{4}-\d{2}-\d{2}$/.exec(d) ? new Date(`${d}T00:00:00`) : new Date(d)
  return Number.isNaN(day.getTime()) ? '—' : day.toLocaleDateString()
}
const showError = (error: unknown) => toast.error(apiErrorMessage(error))

const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']
const MONTHS = ['January','February','March','April','May','June','July','August','September','October','November','December']

interface FieldDef {
  key: string
  label: string
  type?: 'text' | 'number' | 'date' | 'datetime' | 'select' | 'textarea' | 'employee'
  options?: Array<string | { value: string | number; label: string }>
  required?: boolean
}

function CrudDeleteBtn({ onDelete }: { onDelete: () => void }) {
  return <Tooltip title="Delete"><IconButton size="small" color="error" onClick={onDelete}><DeleteIcon fontSize="small" /></IconButton></Tooltip>
}
function CrudEditBtn({ onEdit }: { onEdit: () => void }) {
  return <Tooltip title="Edit"><IconButton size="small" onClick={onEdit}><EditIcon fontSize="small" /></IconButton></Tooltip>
}

/**
 * The form behind most HR "Add" and "Edit" buttons.
 *
 * It used to close the moment Save was pressed, whatever the server said, so
 * a refused save simply vanished; and it kept the first record it was opened
 * with. It now starts fresh each time, checks the required fields, waits for
 * the server, and shows the reason when a save is refused.
 */
function SimpleDialog({ open, title, fields, initial, onClose, onSave }: {
  open: boolean; title: string; fields: FieldDef[]
  initial: Record<string, any>; onClose: () => void; onSave: (d: Record<string, any>) => Promise<unknown> | void
}) {
  const prepare = (source: Record<string, any>) => {
    const next: Record<string, any> = { ...source }
    for (const f of fields) {
      const value = next[f.key]
      if (typeof value !== 'string') continue
      if (f.type === 'date') next[f.key] = value.slice(0, 10)
      if (f.type === 'datetime') next[f.key] = value.slice(0, 16)
    }
    return next
  }
  const [form, setForm] = useState<Record<string, any>>(() => prepare(initial))
  const [error, setError] = useState('')
  const [tried, setTried] = useState(false)
  const [saving, setSaving] = useState(false)
  useEffect(() => {
    if (!open) return
    setForm(prepare(initial)); setError(''); setTried(false); setSaving(false)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])
  const needsEmployees = fields.some(f => f.type === 'employee')
  const { data: empData } = useQuery({
    queryKey: ['hr-employees', 'list', EMPLOYEE_PICKER_LIMIT],
    queryFn: () => fetchHREmployees({ limit: EMPLOYEE_PICKER_LIMIT }),
    enabled: open && needsEmployees,
  })
  const employees: any[] = (empData as any)?.items ?? (Array.isArray(empData) ? empData : [])
  const set = (k: string, v: any) => setForm(p => ({ ...p, [k]: v }))
  const isEmpty = (v: any) => v === undefined || v === null || String(v).trim() === ''
  const missing = fields.filter(f => f.required && isEmpty(form[f.key]))
  const optionsOf = (f: FieldDef) => (f.options ?? []).map(o => (typeof o === 'string' ? { value: o, label: o } : o))

  const save = async () => {
    setTried(true)
    if (missing.length) {
      setError(`${missing.map(f => f.label).join(', ')} ${missing.length > 1 ? 'are' : 'is'} required`)
      return
    }
    // An empty box is no value; a date and time is sent with its seconds.
    const payload: Record<string, any> = {}
    for (const [k, v] of Object.entries(form)) payload[k] = v === '' ? null : v
    for (const f of fields) {
      if (f.type === 'datetime' && typeof payload[f.key] === 'string' && payload[f.key].length === 16) payload[f.key] = `${payload[f.key]}:00`
    }
    setSaving(true); setError('')
    try {
      await onSave(payload)
      onClose()
    } catch (e) {
      setError(apiErrorMessage(e, 'Could not save. Check the fields and try again.'))
    } finally {
      setSaving(false)
    }
  }

  return (
    <Dialog open={open} onClose={saving ? undefined : onClose} fullWidth maxWidth="sm">
      <DialogTitle>{title}</DialogTitle>
      <DialogContent sx={{ display: 'flex', flexDirection: 'column', gap: 2, pt: '16px !important' }}>
        {fields.map(f => {
          const invalid = tried && f.required && isEmpty(form[f.key])
          const helper = invalid ? `${f.label} is required` : undefined
          if (f.type === 'employee') return (
            <SearchableSelect<number>
              key={f.key}
              label={f.label}
              required={f.required}
              value={form[f.key] ?? ''}
              options={employees.map((employee: any) => ({ value: employee.id, label: employee.full_name || employee.email, secondary: employee.email }))}
              onChange={value => set(f.key, value === '' ? null : value)}
              noOptionsText="No matching employees"
              helperText={helper}
            />
          )
          if (f.type === 'select') return (
            <FormControl key={f.key} fullWidth size="small" required={f.required} error={invalid}>
              <InputLabel id={`sd-${f.key}`}>{f.label}</InputLabel>
              <Select labelId={`sd-${f.key}`} label={f.label} value={form[f.key] ?? ''} onChange={e => set(f.key, e.target.value)}>
                {optionsOf(f).map(o => <MenuItem key={String(o.value)} value={o.value}>{o.label}</MenuItem>)}
              </Select>
              {helper && <Typography variant="caption" color="error" sx={{ ml: 1.75, mt: 0.5 }}>{helper}</Typography>}
            </FormControl>
          )
          if (f.type === 'textarea') return (
            <TextField key={f.key} label={f.label} multiline rows={3} size="small" fullWidth required={f.required}
              error={invalid} helperText={helper}
              value={form[f.key] ?? ''} onChange={e => set(f.key, e.target.value)} />
          )
          return (
            <TextField key={f.key} label={f.label} size="small" fullWidth required={f.required} error={invalid} helperText={helper}
              type={f.type === 'datetime' ? 'datetime-local' : f.type ?? 'text'} value={form[f.key] ?? ''}
              onChange={e => set(f.key, f.key.toLowerCase().includes('phone') ? formatUSPhoneInput(e.target.value) : f.type === 'number' ? (e.target.value === '' ? '' : Number(e.target.value)) : e.target.value)}
              InputLabelProps={f.type === 'date' || f.type === 'datetime' ? { shrink: true } : undefined} />
          )
        })}
        {error && <Alert severity="error">{error}</Alert>}
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose} disabled={saving}>Cancel</Button>
        <Button variant="contained" onClick={save} disabled={saving}>{saving ? 'Saving…' : 'Save'}</Button>
      </DialogActions>
    </Dialog>
  )
}


/** The most rows an HR list asks the server for; without it the server returns its default of 50.
 *  shortcut: past this many records a list would be cut short; page on the server when HR data grows that large. */
const HR_LIST_LIMIT = 1000

/** One page of an HR list, and the pager (centred, purple, from the theme) to put under it.
 *  The page goes back to the first when `resetKey` (a filter or search) changes, and never
 *  points past the last page after rows are removed. */
function usePagedRows<T>(rows: T[], resetKey?: unknown) {
  const [page, setPage] = useState(0)
  const [perPage, setPerPage] = useState(25)
  useEffect(() => { setPage(0) }, [resetKey])
  const lastPage = Math.max(0, Math.ceil(rows.length / perPage) - 1)
  const current = Math.min(page, lastPage)
  const pageRows = useMemo(() => rows.slice(current * perPage, (current + 1) * perPage), [rows, current, perPage])
  const pager = rows.length > 0 ? (
    <TablePagination
      component="div"
      count={rows.length}
      page={current}
      rowsPerPage={perPage}
      rowsPerPageOptions={[25, 50, 100]}
      onPageChange={(_, next) => setPage(next)}
      onRowsPerPageChange={event => { setPerPage(Number(event.target.value)); setPage(0) }}
    />
  ) : null
  return { pageRows, pager, offset: current * perPage }
}

function Th({ children }: { children: React.ReactNode }) {
  return (
    <TableCell sx={{
      bgcolor: 'primary.main', color: 'white', fontWeight: 700,
      fontSize: '0.75rem', textTransform: 'none', letterSpacing: 0,
    }}>
      {children}
    </TableCell>
  )
}

// ══════════════════════════════════════════════════════════════════════════════
// DASHBOARD
// ══════════════════════════════════════════════════════════════════════════════

function DashboardSection() {
  const { data, isLoading } = useQuery({ queryKey: ['hr-dashboard'], queryFn: fetchHRDashboard })
  if (isLoading) return <CircularProgress sx={{ m: 4 }} />
  const d = data ?? {}
  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
      <Typography variant="h6" fontWeight={700}>HR Dashboard</Typography>
      <StatSummary ariaLabel="HR at a glance" tiles={[
        { label: 'Total Employees', value: d.total_employees ?? '—', color: '#98A2B3', icon: <PeopleIcon /> },
        { label: 'Pending Leaves', value: d.pending_leave_requests ?? '—', color: '#98A2B3', icon: <BeachAccessIcon /> },
        { label: 'Open Positions', value: d.open_job_openings ?? '—', color: '#98A2B3', icon: <WorkIcon /> },
        { label: 'Upcoming Meetings', value: d.upcoming_meetings ?? '—', color: '#98A2B3', icon: <VideoCallIcon /> },
      ]} />
      <Grid container spacing={2}>
        <Grid item xs={12} md={6}>
          <Card>
            <CardContent>
              <Typography variant="subtitle1" fontWeight={700} gutterBottom>Recent Announcements</Typography>
              {(d.recent_announcements ?? []).length === 0
                ? <Typography color="text.secondary" variant="body2">No announcements</Typography>
                : (d.recent_announcements ?? []).map((a: any) => (
                  <Box key={a.id} sx={{ mb: 1, p: 1, bgcolor: 'action.hover', borderRadius: 1 }}>
                    <Typography variant="body2" fontWeight={600}>{a.title}</Typography>
                    <Typography variant="caption" color="text.secondary">{fmt(a.created_at)}</Typography>
                  </Box>
                ))}
            </CardContent>
          </Card>
        </Grid>
        <Grid item xs={12} md={6}>
          <Card>
            <CardContent>
              <Typography variant="subtitle1" fontWeight={700} gutterBottom>Upcoming Holidays</Typography>
              {(d.upcoming_holidays_list ?? []).length === 0
                ? <Typography color="text.secondary" variant="body2">No upcoming holidays</Typography>
                : (d.upcoming_holidays_list ?? []).map((h: any) => (
                  <Box key={h.id} sx={{ mb: 1, display: 'flex', justifyContent: 'space-between' }}>
                    <Typography variant="body2">{h.name}</Typography>
                    <Typography variant="caption" color="text.secondary">{fmt(h.date)}</Typography>
                  </Box>
                ))}
            </CardContent>
          </Card>
        </Grid>
      </Grid>
    </Box>
  )
}

// ══════════════════════════════════════════════════════════════════════════════
// CALENDAR
// ══════════════════════════════════════════════════════════════════════════════

type CalView = 'month' | 'week' | 'day'

interface CalEvent { id: string; date: string; endDate?: string; label: string; color: string; type: string }

function CalendarSection() {
  const [viewDate, setViewDate] = useState(new Date())
  const [view, setView] = useState<CalView>('month')
  const year = viewDate.getFullYear()
  const month = viewDate.getMonth()

  const { data: holidays = [] } = useQuery({ queryKey: ['hr-holidays', year], queryFn: () => fetchHolidays(year) })
  const { data: meetingsData } = useQuery({ queryKey: ['hr-meetings'], queryFn: () => fetchMeetings({ limit: HR_LIST_LIMIT }) })
  const { data: leavesData } = useQuery({ queryKey: ['hr-leave-requests', 'approved'], queryFn: () => fetchLeaveRequests({ status: 'approved', limit: HR_LIST_LIMIT }), staleTime: 0 })

  const events: CalEvent[] = useMemo(() => {
    const evts: CalEvent[] = []
    ;(holidays as any[]).forEach((h: any) => {
      evts.push({ id: `h-${h.id}`, date: h.date, label: h.name, color: '#2e7d32', type: 'Holiday' })
    })
    const meetings = (meetingsData as any)?.items ?? (Array.isArray(meetingsData) ? meetingsData : [])
    meetings.forEach((m: any) => {
      if (m.scheduled_at) {
        evts.push({ id: `m-${m.id}`, date: m.scheduled_at.slice(0, 10), label: m.title, color: '#1976d2', type: 'Meeting' })
      }
    })
    const leaves = (leavesData as any)?.items ?? (Array.isArray(leavesData) ? leavesData : [])
    leaves.forEach((l: any) => {
      if (l.start_date) {
        const name = l.user?.full_name ?? l.user?.email ?? 'Employee'
        const typeName = l.leave_type?.name ?? 'Leave'
        evts.push({ id: `l-${l.id}`, date: l.start_date, endDate: l.end_date, label: `${name} – ${typeName}`, color: '#ed6c02', type: 'Leave' })
      }
    })
    return evts
  }, [holidays, meetingsData, leavesData])

  const eventsForDate = (dateStr: string) => events.filter(e => {
    if (!e.endDate) return e.date === dateStr
    return dateStr >= e.date && dateStr <= e.endDate
  })

  const navigate = (dir: number) => {
    const d = new Date(viewDate)
    if (view === 'month') d.setMonth(d.getMonth() + dir)
    else if (view === 'week') d.setDate(d.getDate() + dir * 7)
    else d.setDate(d.getDate() + dir)
    setViewDate(d)
  }

  const today = localIsoDate()

  // Build calendar grid for month view
  const firstDay = new Date(year, month, 1).getDay()
  const daysInMonth = new Date(year, month + 1, 0).getDate()
  const cells: (string | null)[] = []
  for (let i = 0; i < firstDay; i++) cells.push(null)
  for (let d = 1; d <= daysInMonth; d++) {
    const ds = `${year}-${String(month + 1).padStart(2, '0')}-${String(d).padStart(2, '0')}`
    cells.push(ds)
  }
  while (cells.length % 7 !== 0) cells.push(null)

  // Week view: 7 days starting from Sunday of current week
  const weekStart = new Date(viewDate)
  weekStart.setDate(viewDate.getDate() - viewDate.getDay())
  const weekDays = Array.from({ length: 7 }, (_, i) => {
    const d = new Date(weekStart)
    d.setDate(weekStart.getDate() + i)
    return localIsoDate(d)
  })

  const titleStr = view === 'month'
    ? `${MONTHS[month]} ${year}`
    : view === 'week'
    ? `Week of ${new Date(weekDays[0]).toLocaleDateString('en-US', { month: 'short', day: 'numeric' })} – ${new Date(weekDays[6]).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })}`
    : viewDate.toLocaleDateString('en-US', { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' })

  const EventChip = ({ e }: { e: CalEvent }) => (
    <Box sx={{
      bgcolor: e.color, color: '#fff', borderRadius: '3px',
      px: 0.5, py: 0.1, mb: 0.25, fontSize: '11px',
      whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
      cursor: 'default',
    }} title={`${e.type}: ${e.label}`}>
      {e.label}
    </Box>
  )

  return (
    <Box>
      {/* Legend */}
      <Box sx={{ display: 'flex', gap: 2, mb: 2, flexWrap: 'wrap' }}>
        {[{ color: '#1976d2', label: 'Meetings' }, { color: '#2e7d32', label: 'Holidays' }, { color: '#ed6c02', label: 'Leaves' }].map(l => (
          <Box key={l.label} sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
            <Box sx={{ width: 12, height: 12, borderRadius: '50%', bgcolor: l.color }} />
            <Typography variant="body2">{l.label}</Typography>
          </Box>
        ))}
      </Box>

      {/* Controls */}
      <Box sx={{ display: 'flex', alignItems: 'center', mb: 2, gap: 1 }}>
        <Box sx={{ display: 'flex', gap: 0.5 }}>
          <IconButton onClick={() => navigate(-1)} size="small" sx={{ bgcolor: 'primary.main', color: 'white', '&:hover': { bgcolor: 'primary.dark' } }}>
            <ChevronLeftIcon />
          </IconButton>
          <IconButton onClick={() => navigate(1)} size="small" sx={{ bgcolor: 'primary.main', color: 'white', '&:hover': { bgcolor: 'primary.dark' } }}>
            <ChevronRightIcon />
          </IconButton>
          <Button size="small" variant="outlined" sx={{ ml: 0.5 }} onClick={() => setViewDate(new Date())}>today</Button>
        </Box>
        <Typography variant="h6" fontWeight={700} sx={{ flex: 1, textAlign: 'center' }}>{titleStr}</Typography>
        <Box sx={{ display: 'flex', border: '1px solid', borderColor: 'divider', borderRadius: 1, overflow: 'hidden' }}>
          {(['month', 'week', 'day'] as CalView[]).map(v => (
            <Button key={v} size="small" onClick={() => setView(v)}
              sx={{ borderRadius: 0, bgcolor: view === v ? 'primary.main' : 'transparent', color: view === v ? 'white' : 'text.primary', minWidth: 64 }}>
              {v}
            </Button>
          ))}
        </Box>
      </Box>

      {/* Month view */}
      {view === 'month' && (
        <Paper variant="outlined" sx={{ overflow: 'hidden' }}>
          <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(7,1fr)', bgcolor: 'grey.100' }}>
            {DAYS.map(d => (
              <Box key={d} sx={{ p: 1, textAlign: 'center', fontWeight: 700, fontSize: 13 }}>{d}</Box>
            ))}
          </Box>
          <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(7,1fr)' }}>
            {cells.map((dateStr, i) => {
              const isToday = dateStr === today
              const dayEvts = dateStr ? eventsForDate(dateStr) : []
              return (
                <Box key={i} sx={{
                  minHeight: 100, p: 0.5, borderTop: '1px solid', borderRight: i % 7 !== 6 ? '1px solid' : 'none',
                  borderColor: 'divider',
                  bgcolor: isToday ? '#fffde7' : 'transparent',
                }}>
                  {dateStr && (
                    <>
                      <Typography variant="caption" sx={{ fontWeight: isToday ? 700 : 400, color: isToday ? 'primary.main' : 'text.secondary' }}>
                        {Number(dateStr.slice(8))}
                      </Typography>
                      {dayEvts.slice(0, 3).map(e => <EventChip key={e.id} e={e} />)}
                      {dayEvts.length > 3 && <Typography variant="caption" color="text.secondary">+{dayEvts.length - 3} more</Typography>}
                    </>
                  )}
                </Box>
              )
            })}
          </Box>
        </Paper>
      )}

      {/* Week view */}
      {view === 'week' && (
        <Paper variant="outlined" sx={{ overflow: 'hidden' }}>
          <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(7,1fr)' }}>
            {weekDays.map((ds, i) => {
              const d = new Date(ds)
              const isToday = ds === today
              const dayEvts = eventsForDate(ds)
              return (
                <Box key={ds} sx={{
                  minHeight: 200, p: 1, borderRight: i < 6 ? '1px solid' : 'none', borderColor: 'divider',
                  bgcolor: isToday ? '#fffde7' : 'transparent',
                }}>
                  <Typography variant="caption" sx={{ fontWeight: 700, display: 'block', mb: 0.5, color: isToday ? 'primary.main' : 'text.secondary' }}>
                    {DAYS[d.getDay()]} {d.getDate()}
                  </Typography>
                  {dayEvts.map(e => <EventChip key={e.id} e={e} />)}
                </Box>
              )
            })}
          </Box>
        </Paper>
      )}

      {/* Day view */}
      {view === 'day' && (
        <Paper variant="outlined" sx={{ p: 2 }}>
          {eventsForDate(localIsoDate(viewDate)).length === 0
            ? <Typography color="text.secondary">No events this day</Typography>
            : eventsForDate(localIsoDate(viewDate)).map(e => (
              <Box key={e.id} sx={{ p: 1.5, mb: 1, bgcolor: e.color, color: 'white', borderRadius: 1 }}>
                <Typography variant="body2" fontWeight={700}>{e.label}</Typography>
                <Typography variant="caption">{e.type}</Typography>
              </Box>
            ))}
        </Paper>
      )}
    </Box>
  )
}

// ══════════════════════════════════════════════════════════════════════════════
// EMPLOYEES
// ══════════════════════════════════════════════════════════════════════════════

const CURRENCIES = [
  { code: 'USD', symbol: '$',   label: 'USD — US Dollar' },
  { code: 'PKR', symbol: 'PKR', label: 'PKR — Pakistani Rupee' },
]
const currencySymbol = (code: string | null | undefined) => {
  if (!code) return '$'
  return CURRENCIES.find(c => c.code === code)?.symbol ?? code
}

const EMPTY_WAGE_FORM = { currency: 'USD', base_salary: '', hourly_rate: '', tax_percentage: '', mileage_rate: '', mileage_taxed: false, pay_frequency: 'monthly', effective_from: localIsoDate() }

function EmployeesSection() {
  const qc = useQueryClient()
  const [search, setSearch] = useState('')
  const { data: employees = [], isLoading } = useQuery({
    queryKey: ['hr-employees', 'search', search, HR_LIST_LIMIT],
    queryFn: () => fetchHREmployees({ search: search || undefined, limit: HR_LIST_LIMIT }),
  })
  const list: any[] = Array.isArray(employees) ? employees : (employees as any).items ?? []
  const paged = usePagedRows(list, search)

  const { data: payrollConfigsRaw = [] } = useQuery({
    queryKey: ['hr-payroll-configs-all'],
    queryFn: () => fetchPayrollConfigs(),
  })
  const allConfigs: any[] = Array.isArray(payrollConfigsRaw) ? payrollConfigsRaw : (payrollConfigsRaw as any).items ?? []
  // latest config per employee
  const wageMap: Record<number, any> = {}
  for (const c of allConfigs) {
    if (!wageMap[c.user_id] || new Date(c.effective_from) > new Date(wageMap[c.user_id].effective_from)) {
      wageMap[c.user_id] = c
    }
  }

  const [wageDlg, setWageDlg] = useState<{ open: boolean; emp?: any }>({ open: false })
  const [wageForm, setWageForm] = useState<any>(EMPTY_WAGE_FORM)

  const openWage = (emp: any) => {
    const existing = wageMap[emp.id]
    setWageForm(existing
      ? { currency: existing.currency ?? 'USD', base_salary: existing.base_salary ?? '', hourly_rate: existing.hourly_rate ?? '', tax_percentage: existing.tax_percentage ?? '', mileage_rate: existing.mileage_rate ?? '', mileage_taxed: Boolean(existing.mileage_taxed), pay_frequency: existing.pay_frequency ?? 'monthly', effective_from: existing.effective_from }
      : { ...EMPTY_WAGE_FORM })
    setWageDlg({ open: true, emp })
  }

  const wageMut = useMutation({
    mutationFn: (d: any) => createPayrollConfig(d),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['hr-payroll-configs-all'] })
      toast.success('Wage saved')
      setWageDlg({ open: false })
    },
    onError: () => toast.error('Failed to save wage'),
  })

  const formatWage = (cfg: any) => {
    if (!cfg) return null
    const currency = cfg.currency || 'USD'
    const prefix = currency === 'USD' ? '$' : `${currency} `
    const tax = cfg.tax_percentage && Number(cfg.tax_percentage) > 0 ? ` · ${cfg.tax_percentage}% tax` : ''
    const miles = cfg.mileage_rate && Number(cfg.mileage_rate) > 0 ? ` · ${prefix}${Number(cfg.mileage_rate).toFixed(2)}/mi` : ''
    if (cfg.hourly_rate && Number(cfg.hourly_rate) > 0) return `${prefix}${Number(cfg.hourly_rate).toFixed(2)}/hr${tax}${miles}`
    if (cfg.base_salary && Number(cfg.base_salary) > 0) return `${prefix}${Number(cfg.base_salary).toLocaleString()}/mo${tax}${miles}`
    return null
  }

  return (
    <Box>
      <Typography variant="h6" fontWeight={700} gutterBottom>Employees</Typography>
      <TextField size="small" placeholder="Search employees…" value={search}
        onChange={e => setSearch(e.target.value)} sx={{ mb: 2, width: { xs: '100%', sm: 320 } }} />
      {isLoading ? <CircularProgress /> : (
        <>
        <TableContainer component={Paper}>
          <Table size="small">
            <TableHead><TableRow>
              {['#', 'Name', 'Email', 'Role', 'Department', 'Facility', 'Wage', ''].map(h => <Th key={h}>{h}</Th>)}
            </TableRow></TableHead>
            <TableBody>
              {list.length === 0
                ? <TableRow><TableCell colSpan={8} align="center">No employees found</TableCell></TableRow>
                : paged.pageRows.map((e: any, i: number) => {
                  const wage = formatWage(wageMap[e.id])
                  return (
                    <TableRow key={e.id} hover>
                      <TableCell>{paged.offset + i + 1}</TableCell>
                      <TableCell>
                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                          <Avatar src={e.avatar_url} sx={{ width: 30, height: 30 }}>
                            {(e.full_name ?? e.email)?.[0]?.toUpperCase()}
                          </Avatar>
                          <Box>
                            <Typography variant="body2">{e.full_name ?? (`${e.first_name ?? ''} ${e.last_name ?? ''}`.trim() || e.email)}</Typography>
                            <Typography variant="caption" color="text.secondary">{e.role}</Typography>
                          </Box>
                        </Box>
                      </TableCell>
                      <TableCell>{e.email}</TableCell>
                      <TableCell><Chip size="small" label={e.role} /></TableCell>
                      <TableCell>{e.department?.name ?? '—'}</TableCell>
                      <TableCell>{e.facility?.name ?? '—'}</TableCell>
                      <TableCell>
                        {wage
                          ? <Chip size="small" icon={<AttachMoneyIcon />} label={wage} sx={{ bgcolor: 'rgba(101,80,189,0.1)', color: 'primary.main', fontWeight: 700 }} />
                          : <Typography variant="caption" color="error.main">Not set</Typography>}
                      </TableCell>
                      <TableCell>
                        <Tooltip title={wage ? 'Update Wage' : 'Set Wage'}>
                          <IconButton size="small" sx={{ color: wage ? 'primary.main' : 'warning.main' }} onClick={() => openWage(e)}>
                            <AttachMoneyIcon fontSize="small" />
                          </IconButton>
                        </Tooltip>
                      </TableCell>
                    </TableRow>
                  )
                })}
            </TableBody>
          </Table>
        </TableContainer>
        {paged.pager}
        </>
      )}

      {/* Set Wage Dialog */}
      <Dialog open={wageDlg.open} onClose={() => setWageDlg({ open: false })} maxWidth="xs" fullWidth>
        <DialogTitle>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5 }}>
            <Avatar sx={{ bgcolor: 'primary.main', width: 36, height: 36 }}><AttachMoneyIcon fontSize="small" /></Avatar>
            <Box>
              <Typography fontWeight={700}>{wageDlg.emp?.full_name ?? wageDlg.emp?.email}</Typography>
              <Typography variant="caption" color="text.secondary">Set wage / salary</Typography>
            </Box>
          </Box>
        </DialogTitle>
        <DialogContent sx={{ display: 'flex', flexDirection: 'column', gap: 2, pt: '16px !important' }}>
          <FormControl size="small" fullWidth>
            <InputLabel>Currency</InputLabel>
            <Select label="Currency" value={wageForm.currency}
              onChange={e => setWageForm((p: any) => ({ ...p, currency: e.target.value }))}>
              {CURRENCIES.map(c => (
                <MenuItem key={c.code} value={c.code}>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                    <Typography fontWeight={700} sx={{ minWidth: 28 }}>{c.symbol}</Typography>
                    <Typography variant="body2">{c.label}</Typography>
                  </Box>
                </MenuItem>
              ))}
            </Select>
          </FormControl>
          <Typography variant="caption" color="text.secondary">
            Hourly rate takes priority over base salary. Leave one blank if not applicable.
          </Typography>
          <TextField
            label={`Hourly Rate (${currencySymbol(wageForm.currency)})`}
            type="number" size="small" fullWidth
            value={wageForm.hourly_rate}
            inputProps={{ min: 0, step: 0.01 }}
            onChange={e => setWageForm((p: any) => ({ ...p, hourly_rate: e.target.value }))}
            helperText={`Daily rate = hourly × 8`}
          />
          <TextField
            label={`Base Monthly Salary (${currencySymbol(wageForm.currency)})`}
            type="number" size="small" fullWidth
            value={wageForm.base_salary}
            inputProps={{ min: 0, step: 1 }}
            onChange={e => setWageForm((p: any) => ({ ...p, base_salary: e.target.value }))}
            helperText="Daily rate = salary ÷ 22 working days"
          />
          <TextField
            label="Tax Percentage (%)"
            type="number" size="small" fullWidth
            value={wageForm.tax_percentage}
            inputProps={{ min: 0, max: 100, step: 0.5 }}
            onChange={e => setWageForm((p: any) => ({ ...p, tax_percentage: e.target.value }))}
            helperText="Auto-deducted from net pay every payroll run. Leave 0 to use tax brackets instead."
          />
          <TextField
            label={`Per Mile Rate (${currencySymbol(wageForm.currency)})`}
            type="number" size="small" fullWidth
            value={wageForm.mileage_rate}
            inputProps={{ min: 0, step: 0.01, 'data-mileage-rate': true }}
            onChange={e => setWageForm((p: any) => ({ ...p, mileage_rate: e.target.value }))}
            helperText="Paid for the miles the employee enters at each check-out. Leave blank for no mileage pay."
          />
          <FormControlLabel
            sx={{ mt: -1 }}
            control={<Checkbox size="small" checked={Boolean(wageForm.mileage_taxed)} inputProps={{ 'data-mileage-taxed': true } as any}
              onChange={e => setWageForm((p: any) => ({ ...p, mileage_taxed: e.target.checked }))} />}
            label={<Box>
              <Typography variant="body2">Mileage is taxed</Typography>
              <Typography variant="caption" color="text.secondary">
                {wageForm.mileage_taxed ? 'Added to gross pay and taxed with the wage.' : 'Not taxed: a reimbursement added to net pay.'}
              </Typography>
            </Box>}
          />
          <TextField
            label="Effective From"
            type="date" size="small" fullWidth
            value={wageForm.effective_from}
            InputLabelProps={{ shrink: true }}
            onChange={e => setWageForm((p: any) => ({ ...p, effective_from: e.target.value }))}
          />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setWageDlg({ open: false })}>Cancel</Button>
          <Button
            variant="contained"
            disabled={wageMut.isPending || (!wageForm.hourly_rate && !wageForm.base_salary)}
            onClick={() => wageMut.mutate({
              user_id: wageDlg.emp?.id,
              currency: wageForm.currency,
              hourly_rate: wageForm.hourly_rate ? Number(wageForm.hourly_rate) : null,
              base_salary: wageForm.base_salary ? Number(wageForm.base_salary) : 0,
              tax_percentage: wageForm.tax_percentage ? Number(wageForm.tax_percentage) : 0,
              mileage_rate: wageForm.mileage_rate !== '' && wageForm.mileage_rate != null ? Number(wageForm.mileage_rate) : null,
              mileage_taxed: Boolean(wageForm.mileage_taxed),
              pay_frequency: wageForm.pay_frequency,
              effective_from: wageForm.effective_from,
            })}
          >
            Save Wage
          </Button>
        </DialogActions>
      </Dialog>
    </Box>
  )
}

// ══════════════════════════════════════════════════════════════════════════════
// ORGANIZATION
// ══════════════════════════════════════════════════════════════════════════════

const HOLIDAY_TYPE_META: Record<string, { color: string; label: string }> = {
  public:   { color: '#2e7d32', label: 'Public' },
  company:  { color: '#6550BD', label: 'Company' },
  optional: { color: '#f57c00', label: 'Optional' },
}

function HolidaysTab() {
  const qc = useQueryClient()
  const year = new Date().getFullYear()
  const { data: holidays = [] } = useQuery({ queryKey: ['hr-holidays', year], queryFn: () => fetchHolidays(year) })
  const [dlg, setDlg] = useState<{ open: boolean; item?: any }>({ open: false })
  const FIELDS: FieldDef[] = [
    { key: 'name', label: 'Holiday Name', required: true },
    { key: 'date', label: 'Date', type: 'date', required: true },
    { key: 'type', label: 'Type', type: 'select', options: ['public', 'optional', 'company'] },
    { key: 'description', label: 'Description', type: 'textarea' },
  ]
  const mut = useMutation({
    mutationFn: (d: any) => dlg.item ? updateHoliday(dlg.item.id, d) : createHoliday(d),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['hr-holidays'] }); toast.success('Saved'); setDlg({ open: false }) },
  })
  const del = useMutation({ onError: showError, mutationFn: deleteHoliday, onSuccess: () => { qc.invalidateQueries({ queryKey: ['hr-holidays'] }); toast.success('Deleted') } })
  const list: any[] = Array.isArray(holidays) ? holidays : (holidays as any).items ?? []
  return (
    <Box>
      <Box sx={{ display: 'flex', justifyContent: 'flex-end', mb: 2 }}>
        <Button startIcon={<AddIcon />} variant="contained" onClick={() => setDlg({ open: true })}>Add Holiday</Button>
      </Box>
      {list.length === 0 ? (
        <Paper variant="outlined" sx={{ p: 6, textAlign: 'center', borderRadius: 3 }}>
          <Typography color="text.secondary">No holidays added yet.</Typography>
        </Paper>
      ) : (
        <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(min(280px, 100%), 1fr))', gap: 2 }}>
          {list.map((h: any) => {
            const type = h.type ?? h.holiday_type ?? 'public'
            const meta = HOLIDAY_TYPE_META[type] ?? { color: '#9e9e9e', label: type }
            return (
              <Paper key={h.id} variant="outlined" sx={{ p: 2.5, borderRadius: 3, borderLeft: `4px solid ${meta.color}`, display: 'flex', flexDirection: 'column', gap: 1 }}>
                <Box sx={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between' }}>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                    <Typography sx={{ fontSize: 20 }}>⭐</Typography>
                    <Typography fontWeight={700} variant="body1">{h.name}</Typography>
                  </Box>
                  <Box sx={{ display: 'flex', gap: 0.5 }}>
                    <CrudEditBtn onEdit={() => setDlg({ open: true, item: h })} />
                    <CrudDeleteBtn onDelete={() => del.mutate(h.id)} />
                  </Box>
                </Box>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
                  <Chip size="small" label={meta.label} sx={{ bgcolor: `${meta.color}18`, color: meta.color, fontWeight: 600, border: `1px solid ${meta.color}44` }} />
                  <Typography variant="body2" fontWeight={600} color="text.secondary">{fmt(h.date)}</Typography>
                </Box>
                {h.description && (
                  <Typography variant="caption" color="text.secondary" sx={{ mt: 0.5 }}>{h.description}</Typography>
                )}
              </Paper>
            )
          })}
        </Box>
      )}
      <SimpleDialog open={dlg.open} title={dlg.item ? 'Edit Holiday' : 'Add Holiday'}
        fields={FIELDS} initial={dlg.item ?? {}} onClose={() => setDlg({ open: false })}
        onSave={d => mut.mutateAsync(d)} />
    </Box>
  )
}

const PRIORITY_META: Record<string, { color: string; label: string; chipColor: 'error' | 'warning' | 'primary' | 'default' }> = {
  urgent: { color: '#c62828', label: 'Urgent',  chipColor: 'error'   },
  high:   { color: '#f57c00', label: 'High',    chipColor: 'warning' },
  normal: { color: '#6550BD', label: 'Normal',  chipColor: 'primary' },
  low:    { color: '#9e9e9e', label: 'Low',     chipColor: 'default' },
}

function AnnouncementsTab() {
  const qc = useQueryClient()
  const { data: announcements = [] } = useQuery({ queryKey: ['hr-announcements'], queryFn: () => fetchAnnouncements() })
  const [dlg, setDlg] = useState<{ open: boolean; item?: any }>({ open: false })
  const FIELDS: FieldDef[] = [
    { key: 'title', label: 'Title', required: true },
    { key: 'content', label: 'Body', type: 'textarea', required: true },
    { key: 'priority', label: 'Priority', type: 'select', options: ['low', 'normal', 'high', 'urgent'] },
    { key: 'expires_at', label: 'Expires on', type: 'date' },
  ]
  const mut = useMutation({
    mutationFn: (d: any) => {
      const data = { ...d, expires_at: d.expires_at ? `${String(d.expires_at).slice(0, 10)}T23:59:59` : null }
      return dlg.item ? updateAnnouncement(dlg.item.id, data) : createAnnouncement(data)
    },
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['hr-announcements'] }); toast.success('Saved'); setDlg({ open: false }) },
  })
  const del = useMutation({ onError: showError, mutationFn: deleteAnnouncement, onSuccess: () => { qc.invalidateQueries({ queryKey: ['hr-announcements'] }); toast.success('Deleted') } })
  const list: any[] = Array.isArray(announcements) ? announcements : (announcements as any).items ?? []
  const today = localIsoDate()
  return (
    <Box>
      <Box sx={{ display: 'flex', justifyContent: 'flex-end', mb: 2 }}>
        <Button startIcon={<AddIcon />} variant="contained" onClick={() => setDlg({ open: true })}>Add Announcement</Button>
      </Box>
      {list.length === 0 ? (
        <Paper variant="outlined" sx={{ p: 6, textAlign: 'center', borderRadius: 3 }}>
          <Typography color="text.secondary">No announcements yet.</Typography>
        </Paper>
      ) : (
        <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(min(300px, 100%), 1fr))', gap: 2 }}>
          {list.map((a: any) => {
            const p = a.priority ?? 'normal'
            const meta = PRIORITY_META[p] ?? PRIORITY_META.normal
            const expired = a.expires_at && a.expires_at < today
            return (
              <Paper key={a.id} variant="outlined" sx={{ p: 2.5, borderRadius: 3, borderLeft: `4px solid ${meta.color}`, display: 'flex', flexDirection: 'column', gap: 1, opacity: expired ? 0.6 : 1 }}>
                <Box sx={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 1 }}>
                  <Typography fontWeight={700} variant="body1" sx={{ flex: 1 }}>{a.title}</Typography>
                  <Box sx={{ display: 'flex', gap: 0.5, flexShrink: 0 }}>
                    <CrudEditBtn onEdit={() => setDlg({ open: true, item: a })} />
                    <CrudDeleteBtn onDelete={() => del.mutate(a.id)} />
                  </Box>
                </Box>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
                  <Chip size="small" color={meta.chipColor} label={meta.label} />
                  {a.expires_at && (
                    <Typography variant="caption" color={expired ? 'error' : 'text.secondary'}>
                      {expired ? 'Expired ' : 'Expires '}{fmt(a.expires_at)}
                    </Typography>
                  )}
                </Box>
                {a.content && (
                  <Typography variant="caption" color="text.secondary" sx={{ mt: 0.5, display: '-webkit-box', WebkitLineClamp: 3, WebkitBoxOrient: 'vertical', overflow: 'hidden' }}>
                    {a.content}
                  </Typography>
                )}
              </Paper>
            )
          })}
        </Box>
      )}
      <SimpleDialog open={dlg.open} title={dlg.item ? 'Edit Announcement' : 'Add Announcement'}
        fields={FIELDS} initial={dlg.item ?? {}} onClose={() => setDlg({ open: false })}
        onSave={d => mut.mutateAsync(d)} />
    </Box>
  )
}

function OrgSection() {
  const [tab, setTab] = useState(0)
  return (
    <Box>
      <Typography variant="h6" fontWeight={700} gutterBottom>Organization</Typography>
      <Tabs value={tab} onChange={(_, v) => setTab(v)} sx={{ mb: 2 }}>
        <Tab label="Holidays" /><Tab label="Announcements" />
      </Tabs>
      {tab === 0 && <HolidaysTab />}
      {tab === 1 && <AnnouncementsTab />}
    </Box>
  )
}

// ══════════════════════════════════════════════════════════════════════════════
// ATTENDANCE
// ══════════════════════════════════════════════════════════════════════════════

// Every verdict the register can return, plus not_added for a day it
// deliberately did not rule on (before enrolment, or a shift still open).
const STATUS_ICONS: Record<string, { icon: string; color: string; title: string }> = {
  full_day:    { icon: '✓', color: '#2e7d32', title: 'Full Day' },
  present:     { icon: '✓', color: '#2e7d32', title: 'Present' },
  early_leave: { icon: '◑', color: '#0288d1', title: 'Left Early' },
  half_day:    { icon: '½', color: '#ed6c02', title: 'Half Day' },
  absent:      { icon: '✗', color: '#d32f2f', title: 'Absent' },
  on_leave:    { icon: '⚑', color: '#7b1fa2', title: 'On Leave' },
  holiday:     { icon: '★', color: '#2e7d32', title: 'Holiday' },
  day_off:     { icon: '⊘', color: '#9e9e9e', title: 'Day Off' },
  not_added:   { icon: '○', color: '#9e9e9e', title: 'Not Recorded' },
}

function AttendanceRecordsTab() {
  const now = new Date()
  const [selYear, setSelYear] = useState(now.getFullYear())
  const [selMonth, setSelMonth] = useState(now.getMonth())

  const firstDate = `${selYear}-${String(selMonth + 1).padStart(2, '0')}-01`
  const lastDay = new Date(selYear, selMonth + 1, 0).getDate()
  const lastDate = `${selYear}-${String(selMonth + 1).padStart(2, '0')}-${String(lastDay).padStart(2, '0')}`

  // The register is classified on the server, by the same rules engine that
  // writes the timesheets payroll is paid from. The grid used to derive its
  // own verdicts from raw events, which is how a screen and a payslip came to
  // disagree about whether somebody had turned up.
  //
  // It lists only people the system can record -- enrolled for face
  // attendance, and active. Anyone else produced a row of empty circles every
  // day with no way to ever fill them in.
  const {
    data: registerData, isLoading: registerLoading,
    isError: registerFailed, error: registerError,
  } = useQuery({
    queryKey: ['attendance-register', firstDate, lastDate],
    queryFn: () => fetchAllAttendanceRegister({
      date_from: firstDate, date_to: lastDate, enrolled_only: true,
    }),
    staleTime: 0, // leave or a holiday just approved in another tab shows at once
  })

  const entries: RegisterEntry[] = (registerData as any)?.items ?? []
  const paged = usePagedRows(entries)
  const entryTotal: number = (registerData as any)?.total ?? entries.length
  const days = datesBetween(firstDate, lastDate)

  // date -> verdict, per employee, so a cell is a lookup rather than a scan.
  const byUser = useMemo(() => {
    const index = new Map<number, Map<string, RegisterDay>>()
    for (const entry of entries) {
      index.set(entry.user.id, new Map(entry.days.map(d => [d.date, d])))
    }
    return index
  }, [entries])

  const prevMonth = () => { if (selMonth === 0) { setSelMonth(11); setSelYear(y => y - 1) } else setSelMonth(m => m - 1) }
  const nextMonth = () => { if (selMonth === 11) { setSelMonth(0); setSelYear(y => y + 1) } else setSelMonth(m => m + 1) }

  return (
    <Box>
      {/* Legend */}
      <Paper variant="outlined" sx={{ p: 1.5, mb: 2, display: 'flex', gap: 2, flexWrap: 'wrap' }}>
        {Object.entries(STATUS_ICONS).map(([k, v]) => (
          <Box key={k} sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
            <Typography sx={{ color: v.color, fontWeight: 700, fontSize: 14 }}>{v.icon}</Typography>
            <Typography variant="caption">{v.title}</Typography>
          </Box>
        ))}
      </Paper>

      {/* Month nav */}
      <Box sx={{ display: 'flex', alignItems: 'center', mb: 2, gap: 1 }}>
        <IconButton size="small" onClick={prevMonth}><ChevronLeftIcon /></IconButton>
        <Typography fontWeight={700}>{MONTHS[selMonth]} {selYear}</Typography>
        <IconButton size="small" onClick={nextMonth}><ChevronRightIcon /></IconButton>
      </Box>

      {/* A request that failed must never be drawn as a month of absences.
          That is how a 422 on every page load passed for real attendance. */}
      {registerFailed && (
        <Paper variant="outlined" sx={{ p: 2, mb: 2, borderColor: '#DC2626', bgcolor: '#FEF2F2' }}>
          <Typography sx={{ fontWeight: 600, color: '#991B1B' }}>
            Attendance could not be loaded, so this grid is not a record of anything.
          </Typography>
          <Typography variant="body2" sx={{ color: '#991B1B', mt: 0.5 }}>
            {(registerError as any)?.message || 'The request to the attendance service failed.'}
          </Typography>
        </Paper>
      )}
      {registerLoading && (
        <Box sx={{ display: 'flex', justifyContent: 'center', p: 3 }}><CircularProgress /></Box>
      )}
      {!registerLoading && !registerFailed && entryTotal > entries.length && (
        <Typography variant="caption" sx={{ display: 'block', mb: 1, color: '#92400E', fontWeight: 700 }}>
          Showing {entries.length} of {entryTotal} enrolled employees. Use the Employee Sheet tab
          to look up anyone not listed here.
        </Typography>
      )}
      {!registerLoading && !registerFailed && !entries.length && (
        <Paper variant="outlined" sx={{ p: 4, textAlign: 'center', mb: 2 }}>
          <Typography color="text.secondary">
            Nobody is enrolled for face attendance yet, so there is nothing to show.
            Enrol employees from the Attendance screen.
          </Typography>
        </Paper>
      )}

      <TableContainer component={Paper} sx={{ maxHeight: 520, overflow: 'auto' }}>
        <Table size="small" stickyHeader>
          <TableHead>
            <TableRow>
              <TableCell sx={{ bgcolor: 'background.paper', minWidth: 200, fontWeight: 700, position: 'sticky', left: 0, zIndex: 3 }}>
                Employee
              </TableCell>
              {days.map(d => {
                const dow = dayOfWeek(d)
                const isWeekend = dow === 0 || dow === 6
                return (
                  <TableCell key={d} align="center" sx={{
                    bgcolor: isWeekend ? 'grey.100' : 'background.paper',
                    fontWeight: 600, minWidth: 36, px: 0.5,
                  }}>
                    <Typography variant="caption" display="block" sx={{ fontWeight: 700 }}>{Number(d.slice(8, 10))}</Typography>
                    <Typography variant="caption" display="block" color="text.secondary" sx={{ fontSize: 9 }}>{DAYS[dow].slice(0, 3)}</Typography>
                  </TableCell>
                )
              })}
              <TableCell sx={{ bgcolor: 'background.paper', fontWeight: 700, minWidth: 80 }}>Total</TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {paged.pageRows.map((entry: RegisterEntry) => {
              const verdicts = byUser.get(entry.user.id)
              return (
                <TableRow key={entry.user.id} hover>
                  <TableCell sx={{ position: 'sticky', left: 0, bgcolor: 'background.paper', zIndex: 1, borderRight: '1px solid', borderColor: 'divider' }}>
                    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                      <Avatar src={entry.user.avatar_url ?? undefined} sx={{ width: 28, height: 28, fontSize: 12 }}>
                        {(entry.user.full_name ?? entry.user.email)?.[0]?.toUpperCase()}
                      </Avatar>
                      <Box>
                        <Typography variant="body2" sx={{ lineHeight: 1.2 }}>{entry.user.full_name ?? entry.user.email}</Typography>
                        <Typography variant="caption" color="text.secondary">{entry.user.role}</Typography>
                      </Box>
                    </Box>
                  </TableCell>
                  {days.map(d => {
                    const verdict = verdicts?.get(d)
                    // No verdict means the server had no basis for one: a
                    // weekend, a day before this employee was enrolled, or a
                    // shift that has not finished yet.
                    const key = verdict?.status ?? (dayOfWeek(d) === 0 || dayOfWeek(d) === 6 ? 'day_off' : 'not_added')
                    const si = STATUS_ICONS[key] ?? STATUS_ICONS.not_added
                    const title = verdict?.status === 'holiday' && verdict.holiday_name
                      ? `${si.title} — ${verdict.holiday_name}`
                      : verdict?.note
                      ? `${si.title} — ${verdict.note}`
                      : verdict?.is_late
                        ? `${si.title} — ${verdict.late_minutes} min late`
                        : si.title
                    return (
                      <TableCell key={d} align="center" sx={{ px: 0.25, py: 0.5 }}>
                        <Tooltip title={title}>
                          <Typography sx={{ color: si.color, fontWeight: 700, fontSize: 14, lineHeight: 1 }}>
                            {si.icon}
                          </Typography>
                        </Tooltip>
                      </TableCell>
                    )
                  })}
                  <TableCell>
                    <Typography variant="body2" fontWeight={700}>
                      {Number.isInteger(entry.totals.present) ? entry.totals.present : entry.totals.present.toFixed(1)}
                      /{entry.totals.expected}
                    </Typography>
                  </TableCell>
                </TableRow>
              )
            })}
          </TableBody>
        </Table>
      </TableContainer>
      {paged.pager}
    </Box>
  )
}

// ── One employee, one date range ──────────────────────────────────────────────
// The month grid answers "who was in"; this answers "what this person actually
// did". Same register underneath, so the two cannot disagree.

function EmployeeAttendanceSheetTab() {
  // Today where the workforce is, not where the viewer is, so an HR user
  // abroad sees the same default range.
  const today = todayInZone()
  const monthStart = `${today.slice(0, 7)}-01`

  // The selected employee is held whole, not as a bare id, so the field keeps
  // showing who is chosen while the search box is listing other people.
  const [selected, setSelected] = useState<any | null>(null)
  const [searchInput, setSearchInput] = useState('')
  const [empSearch, setEmpSearch] = useState('')
  const [from, setFrom] = useState(monthStart)
  const [to, setTo] = useState(today)
  const userId: number | '' = selected?.user_id ?? ''

  useEffect(() => {
    const timer = window.setTimeout(() => setEmpSearch(searchInput.trim()), 300)
    return () => window.clearTimeout(timer)
  }, [searchInput])

  // Searched on the server, against the same enrolled-and-active register the
  // month grid shows. A page of the user table cannot hold this company, so a
  // picker listing the first N alphabetically does not contain most people.
  const { data: empData, isLoading: empLoading } = useQuery({
    queryKey: ['attendance-profiles', 'search', empSearch, EMPLOYEE_SEARCH_LIMIT],
    queryFn: () => fetchAttendanceProfiles({
      search: empSearch || undefined,
      enrolled_only: true,
      limit: EMPLOYEE_SEARCH_LIMIT,
    }),
  })
  const found: any[] = (empData as any)?.items ?? []
  const foundTotal: number = (empData as any)?.total ?? found.length
  const profiles: any[] = selected && !found.some((p: any) => p.user_id === selected.user_id)
    ? [selected, ...found]
    : found

  const rangeValid = Boolean(from && to && from <= to)

  const {
    data: registerData, isLoading: registerLoading,
    isError: registerFailed, error: registerError,
  } = useQuery({
    queryKey: ['attendance-register-employee', userId, from, to],
    queryFn: () => fetchAttendanceRegister({
      date_from: from, date_to: to, user_id: userId as number, enrolled_only: false,
    }),
    enabled: Boolean(userId) && rangeValid,
    staleTime: 0,
  })

  const entry: RegisterEntry | undefined = (registerData as any)?.items?.[0]
  const rows: RegisterDay[] = entry?.days ?? []
  const totals = entry?.totals
  const policy = entry?.policy

  const exportCsv = () => {
    const header = ['Date', 'Day', 'Status', 'Check in', 'Check out', 'Worked hours', 'Late minutes', 'Note']
    const body = rows.map(r => [
      r.date,
      DAYS[dayOfWeek(r.date)],
      (STATUS_ICONS[r.status] ?? STATUS_ICONS.not_added).title,
      r.check_in ? `${clock12(r.check_in)}${r.check_out_timezone ? ` ${zoneShortName(r.timezone)}` : ''}` : '',
      r.check_out ? `${clock12(r.check_out)}${r.check_out_next_day ? ' (next day)' : ''}${r.check_out_timezone ? ` ${zoneShortName(r.check_out_timezone)}` : ''}` : '',
      r.hours_worked ? String(r.hours_worked) : '',
      r.is_late ? String(r.late_minutes) : '',
      r.note || '',
    ])
    const csv = [header, ...body]
      .map(cells => cells.map(cell => `"${String(cell).replace(/"/g, '""')}"`).join(','))
      .join('\r\n')
    const url = window.URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8;' }))
    const link = document.createElement('a')
    link.href = url
    link.download = `attendance-${String(selected?.user?.full_name ?? 'employee').replace(/\s+/g, '-')}-${from}-to-${to}.csv`
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
    window.URL.revokeObjectURL(url)
  }

  const summaryCards = totals ? [
    { label: 'Present', value: `${Number.isInteger(totals.present) ? totals.present : totals.present.toFixed(1)}/${totals.expected}`, color: '#2e7d32' },
    { label: 'Half days', value: String(totals.half_days), color: '#ed6c02' },
    { label: 'Left early', value: String(totals.early_leave), color: '#0288d1' },
    { label: 'Absent', value: String(totals.absent), color: '#ef5350' },
    { label: 'On leave', value: String(totals.on_leave), color: '#7b1fa2' },
    { label: 'Late arrivals', value: String(totals.late), color: totals.late ? '#ed6c02' : '#9e9e9e' },
    { label: 'Hours worked', value: `${totals.hours_worked}h`, color: '#1E1B4B' },
    { label: 'Needs review', value: String(totals.needs_review), color: totals.needs_review ? '#ed6c02' : '#9e9e9e' },
  ] : []

  return (
    <Box>
      <Paper variant="outlined" sx={{ p: 2, mb: 2 }}>
        <Grid container spacing={2} alignItems="flex-start">
          <Grid item xs={12} md={5}>
            <SearchableSelect
              label="Employee"
              value={userId}
              loading={empLoading}
              serverFiltered
              onInputChange={setSearchInput}
              options={profiles.map((p: any) => ({
                value: p.user_id as number,
                label: p.user?.full_name || p.user?.email || `User ${p.user_id}`,
                // Email and role, because duplicate names are the norm in a
                // migrated directory and a name alone cannot be picked from.
                secondary: [p.user?.email, p.user?.role].filter(Boolean).join('  ·  '),
              }))}
              onChange={value => setSelected(
                value === '' ? null : profiles.find((p: any) => p.user_id === Number(value)) ?? null
              )}
              placeholder="Type a name or email"
              noOptionsText={empSearch ? 'No enrolled employee matches that' : 'Type to search'}
              helperText={foundTotal > found.length
                ? `Showing ${found.length} of ${foundTotal} matches — keep typing to narrow`
                : ' '}
            />
          </Grid>
          <Grid item xs={6} md={2.5}>
            <TextField
              label="From" type="date" size="small" fullWidth
              value={from} onChange={e => setFrom(e.target.value)}
              InputLabelProps={{ shrink: true }}
            />
          </Grid>
          <Grid item xs={6} md={2.5}>
            <TextField
              label="To" type="date" size="small" fullWidth
              value={to} onChange={e => setTo(e.target.value)}
              error={Boolean(from && to && from > to)}
              helperText={from && to && from > to ? 'Ends before it starts' : ' '}
              InputLabelProps={{ shrink: true }}
            />
          </Grid>
          <Grid item xs={12} md={2}>
            <Button
              fullWidth variant="outlined" startIcon={<DownloadIcon />}
              disabled={!rows.length} onClick={exportCsv}
            >
              Export
            </Button>
          </Grid>
        </Grid>
        {policy && (
          <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1 }}>
            Policy: {policy.name} · {policy.work_hours_per_day}h a day
            {policy.shift_start && policy.shift_end ? ` · ${policy.shift_start}–${policy.shift_end}` : ''}
            {' · '}{policy.late_grace_minutes} min arrival grace
          </Typography>
        )}
      </Paper>

      {!userId && (
        <Paper variant="outlined" sx={{ p: 4, textAlign: 'center' }}>
          <PeopleIcon sx={{ fontSize: 40, color: 'text.disabled' }} />
          <Typography color="text.secondary" sx={{ mt: 1 }}>
            Pick an employee to see their attendance sheet.
          </Typography>
        </Paper>
      )}

      {Boolean(userId) && registerFailed && (
        <Paper variant="outlined" sx={{ p: 2, mb: 2, borderColor: '#DC2626', bgcolor: '#FEF2F2' }}>
          <Typography sx={{ fontWeight: 600, color: '#991B1B' }}>
            Attendance could not be loaded for this employee.
          </Typography>
          <Typography variant="body2" sx={{ color: '#991B1B', mt: 0.5 }}>
            {(registerError as any)?.message || 'The request to the attendance service failed.'}
            {' '}Nothing below should be read as attendance.
          </Typography>
        </Paper>
      )}

      {Boolean(userId) && registerLoading && (
        <Box sx={{ display: 'flex', justifyContent: 'center', p: 4 }}><CircularProgress /></Box>
      )}

      {Boolean(userId) && !registerLoading && !registerFailed && (
        <>
          {/* Absent and "we hold no record" are different claims, and only one
              of them is safe to put in front of a payroll decision. */}
          {!rows.length && (
            <Paper variant="outlined" sx={{ p: 2, mb: 2, borderColor: '#F59E0B', bgcolor: '#FFFBEB' }}>
              <Typography sx={{ fontWeight: 700, color: '#92400E' }}>
                No attendance was recorded for {selected?.user?.full_name || 'this employee'} between {from} and {to}.
              </Typography>
              <Typography variant="body2" sx={{ color: '#92400E', mt: 0.5 }}>
                Nothing was captured, which is not the same as having been marked absent.
                Days before they were enrolled, weekends nobody worked, and shifts still in
                progress are not listed at all. Weekend and holiday work is paid once HR approves it.
              </Typography>
            </Paper>
          )}

          <Grid container spacing={2} sx={{ mb: 2 }}>
            {summaryCards.map(card => (
              <Grid item xs={6} sm={4} md={1.5} key={card.label}>
                <Card variant="outlined">
                  <CardContent sx={{ py: 1.5, '&:last-child': { pb: 1.5 } }}>
                    <Typography variant="caption" color="text.secondary">{card.label}</Typography>
                    <Typography variant="h6" fontWeight={600} sx={{ color: card.color }}>
                      {card.value}
                    </Typography>
                  </CardContent>
                </Card>
              </Grid>
            ))}
          </Grid>

          <TableContainer component={Paper} sx={{ maxHeight: 520 }}>
            <Table size="small" stickyHeader>
              <TableHead>
                <TableRow>
                  <TableCell sx={{ fontWeight: 700 }}>Date</TableCell>
                  <TableCell sx={{ fontWeight: 700 }}>Day</TableCell>
                  <TableCell sx={{ fontWeight: 700 }}>Status</TableCell>
                  <TableCell sx={{ fontWeight: 700 }}>Check in</TableCell>
                  <TableCell sx={{ fontWeight: 700 }}>Check out</TableCell>
                  <TableCell sx={{ fontWeight: 700 }}>Worked</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {rows.map(row => {
                  const si = STATUS_ICONS[row.status] ?? STATUS_ICONS.not_added
                  const dow = dayOfWeek(row.date)
                  const isWeekend = dow === 0 || dow === 6
                  return (
                    <TableRow key={row.date} hover sx={isWeekend ? { bgcolor: 'grey.50' } : undefined}>
                      <TableCell>{row.date}</TableCell>
                      <TableCell sx={{ color: 'text.secondary' }}>{DAYS[dow].slice(0, 3)}</TableCell>
                      <TableCell>
                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, flexWrap: 'wrap' }}>
                          <Typography sx={{ color: si.color, fontWeight: 700, fontSize: 14, lineHeight: 1 }}>
                            {si.icon}
                          </Typography>
                          <Typography variant="body2">{si.title}</Typography>
                          {row.is_late && (
                            <Tooltip title={`${row.late_minutes} minutes past the arrival grace`}>
                              <Chip label="late" size="small" color="warning" variant="outlined" />
                            </Tooltip>
                          )}
                          {row.needs_review && (
                            <Tooltip title="At least one scan on this day needs review">
                              <Chip label="review" size="small" color="warning" variant="outlined" />
                            </Tooltip>
                          )}
                          {row.off_day && (
                            <Tooltip title={row.note || 'Paid once HR approves it'}>
                              <Chip label={row.off_day === 'holiday' ? 'holiday work' : 'weekend work'} size="small" color="warning" variant="outlined" />
                            </Tooltip>
                          )}
                          {row.note && !row.off_day && (
                            <Tooltip title={row.note}>
                              <Chip label="check this" size="small" color="info" variant="outlined" />
                            </Tooltip>
                          )}
                        </Box>
                      </TableCell>
                      <TableCell>
                        {row.check_in ? clock12(row.check_in) : '—'}
                        {row.check_in && row.check_out_timezone && (
                          <Typography component="span" variant="caption" sx={{ ml: 0.5, color: 'text.secondary' }}>{zoneShortName(row.timezone)}</Typography>
                        )}
                      </TableCell>
                      <TableCell>
                        {row.check_out ? clock12(row.check_out) : '—'}
                        {row.check_out_next_day && (
                          <Tooltip title="Shift ran past midnight, so this check-out is on the next calendar day">
                            <Typography component="span" variant="caption" sx={{ ml: 0.5, color: 'text.secondary' }}>
                              next day
                            </Typography>
                          </Tooltip>
                        )}
                        {row.check_out_timezone && (
                          <Tooltip title="Checked out in a different time zone from the check-in">
                            <Typography component="span" variant="caption" sx={{ ml: 0.5, color: 'text.secondary' }}>{zoneShortName(row.check_out_timezone)}</Typography>
                          </Tooltip>
                        )}
                      </TableCell>
                      <TableCell sx={{ fontWeight: 600 }}>
                        {row.hours_worked ? `${row.hours_worked}h` : '—'}
                      </TableCell>
                    </TableRow>
                  )
                })}
              </TableBody>
            </Table>
          </TableContainer>

          <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1 }}>
            Times are shown where they were recorded. These are the same verdicts the
            timesheet generator writes, so this sheet and payroll agree by construction.
          </Typography>
        </>
      )}
    </Box>
  )
}

const SHIFT_PRESETS = [
  { label: 'Pakistan (6PM–3AM PKT)', start: '18:00', end: '03:00', tz: 'Asia/Karachi' },
  { label: 'US Central (9AM–5PM CT)', start: '09:00', end: '17:00', tz: 'America/Chicago' },
]

function AttendancePoliciesTab() {
  const qc = useQueryClient()
  const { data: rawPolicies = [] } = useQuery({ queryKey: ['hr-attendance-policies'], queryFn: fetchAttendancePolicies })
  const list: any[] = Array.isArray(rawPolicies) ? rawPolicies : (rawPolicies as any).items ?? []

  const [dlg, setDlg] = useState<{ open: boolean; item?: any }>({ open: false })
  const [form, setForm] = useState<any>({
    name: '', shift_start_time: '', shift_end_time: '', timezone: 'UTC',
    late_arrival_grace_minutes: 15, early_departure_grace_minutes: 15,
    work_hours_per_day: 8, break_minutes: 0,
    overtime_rate_per_hour: '', overtime_currency: 'USD', off_day_overtime: false, consecutive_late_limit: 3,
    late_strike_action: 'full_day', is_active: true, description: '',
  })
  const openAdd = () => { setForm({ name: '', shift_start_time: '', shift_end_time: '', timezone: 'UTC', late_arrival_grace_minutes: 15, early_departure_grace_minutes: 15, work_hours_per_day: 8, break_minutes: 0, overtime_rate_per_hour: '', overtime_currency: 'USD', off_day_overtime: false, consecutive_late_limit: 3, late_strike_action: 'full_day', is_active: true, description: '' }); setDlg({ open: true }) }
  const openEdit = (p: any) => { setForm({ ...p, overtime_rate_per_hour: p.overtime_rate_per_hour ?? '' }); setDlg({ open: true, item: p }) }
  const set = (k: string, v: any) => setForm((prev: any) => ({ ...prev, [k]: v }))

  const mut = useMutation({ onError: showError,
    mutationFn: (d: any) => dlg.item ? updateAttendancePolicy(dlg.item.id, d) : createAttendancePolicy(d),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['hr-attendance-policies'] }); toast.success('Saved'); setDlg({ open: false }) },
  })
  const del = useMutation({ onError: showError, mutationFn: deleteAttendancePolicy, onSuccess: () => { qc.invalidateQueries({ queryKey: ['hr-attendance-policies'] }); toast.success('Deleted') } })
  const setAsDefault = (p: any) => {
    updateAttendancePolicy(p.id, { is_default: true }).then(() => {
      qc.invalidateQueries({ queryKey: ['hr-attendance-policies'] })
      toast.success(`"${p.name}" is now the global policy`)
    })
  }

  // KPI summary
  const globalPolicy = list.find(p => p.is_default)
  const avgGrace = list.length ? Math.round(list.reduce((s, p) => s + (p.late_arrival_grace_minutes ?? 0), 0) / list.length) : 0
  // Rates in USD and PKR cannot be averaged together: count the policies that pay overtime.
  const withOT = list.filter(p => Number(p.overtime_rate_per_hour) > 0).length

  return (
    <Box>
      {/* KPI Cards */}
      <StatSummary ariaLabel="Attendance policies" tiles={[
        { label: 'Total Policies', value: <AnimatedNumber value={list.length} />, color: '#98A2B3', icon: <PolicyOutlinedIcon /> },
        { label: 'Global Policy', value: globalPolicy?.name ?? 'Not set', color: '#98A2B3', icon: <PublicOutlinedIcon /> },
        { label: 'Avg Late Grace', value: `${avgGrace} min`, color: '#98A2B3', icon: <ScheduleOutlinedIcon /> },
        { label: 'Pay Overtime', value: `${withOT} of ${list.length}`, color: '#98A2B3', icon: <PaymentsOutlinedIcon /> },
      ]} />

      {/* Add button */}
      <Box sx={{ display: 'flex', justifyContent: 'flex-end', mb: 2 }}>
        <Button startIcon={<AddIcon />} variant="contained" onClick={openAdd}>Add Policy</Button>
      </Box>

      {/* Policy Cards Grid */}
      <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(min(300px, 100%), 1fr))', gap: 2 }}>
        {list.map((p: any) => (
          <Card key={p.id} sx={{ position: 'relative', borderLeft: `4px solid ${p.is_default ? '#4E3D9E' : p.is_active ? '#8B7AD6' : '#e0e0e0'}` }}>
            <CardContent>
              {/* Header row */}
              <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', mb: 1 }}>
                <Box sx={{ display: 'flex', gap: 1.5, alignItems: 'flex-start' }}>
                  <Avatar sx={{ bgcolor: '#F2F0FA', color: '#6550BD', width: 40, height: 40, borderRadius: '10px' }}>
                    <PolicyOutlinedIcon fontSize="small" />
                  </Avatar>
                  <Typography variant="subtitle1" fontWeight={600} sx={{ lineHeight: 1.3 }}>{p.name}</Typography>
                </Box>
                {/* Action icons */}
                <Box sx={{ display: 'flex', gap: 0.5 }}>
                  <Tooltip title="Edit"><IconButton size="small" sx={{ color: 'warning.main' }} onClick={() => openEdit(p)}><EditIcon fontSize="small" /></IconButton></Tooltip>
                  <Tooltip title={p.is_default ? 'Currently applied to all employees' : 'Apply to all employees'}>
                    <IconButton size="small" sx={{ color: p.is_default ? 'primary.main' : 'text.disabled' }} onClick={() => !p.is_default && setAsDefault(p)}>
                      <CheckIcon fontSize="small" />
                    </IconButton>
                  </Tooltip>
                  <Tooltip title="Delete"><IconButton size="small" sx={{ color: 'error.main' }} onClick={() => del.mutate(p.id)}><DeleteIcon fontSize="small" /></IconButton></Tooltip>
                </Box>
              </Box>

              {/* Status badges */}
              <Box sx={{ display: 'flex', gap: 1, mb: 1.5, flexWrap: 'wrap' }}>
                <Chip size="small" label={p.is_active ? 'Active' : 'Inactive'} color={p.is_active ? 'success' : 'default'} />
                {p.is_default && <Chip size="small" label="Global" sx={{ bgcolor: 'primary.main', color: 'white', fontWeight: 700 }} />}
              </Box>

              {/* Shift info */}
              {p.shift_start_time && (
                <Typography variant="caption" sx={{ display: 'flex', alignItems: 'center', gap: 0.5, mb: 1, fontWeight: 600, color: '#475467' }}>
                  <ScheduleOutlinedIcon sx={{ fontSize: 16, color: '#667085' }} /> {p.shift_start_time} – {p.shift_end_time} ({p.timezone})
                </Typography>
              )}

              {/* Grace / Rate grid */}
              <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' }, gap: 1, mb: 1 }}>
                <Box>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                    <ScheduleOutlinedIcon sx={{ fontSize: 16, color: '#667085' }} />
                    <Typography variant="body2" fontWeight={700}>{p.late_arrival_grace_minutes ?? p.grace_period_minutes ?? 0} minutes</Typography>
                  </Box>
                  <Typography variant="caption" color="text.secondary">Late Arrival Grace</Typography>
                </Box>
                <Box>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                    <PaymentsOutlinedIcon sx={{ fontSize: 16, color: '#667085' }} />
                    <Typography variant="body2" fontWeight={700}>
                      {Number(p.overtime_rate_per_hour) > 0 ? `${moneyIn(p.overtime_rate_per_hour, p.overtime_currency)}/hr` : 'Not paid'}
                    </Typography>
                  </Box>
                  <Typography variant="caption" color="text.secondary">Overtime Rate</Typography>
                </Box>
                <Box>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                    <TimerIcon sx={{ fontSize: 16, color: '#667085' }} />
                    <Typography variant="body2" fontWeight={700}>{p.early_departure_grace_minutes ?? 0} minutes</Typography>
                  </Box>
                  <Typography variant="caption" color="text.secondary">Early Departure Grace</Typography>
                </Box>
                <Box>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                    <ReportProblemOutlinedIcon sx={{ fontSize: 16, color: '#667085' }} />
                    <Typography variant="body2" fontWeight={700}>{p.consecutive_late_limit ?? 3} days → {p.late_strike_action === 'full_day' ? '1 day deducted' : p.late_strike_action === 'half_day' ? 'half day deducted' : 'flagged'}</Typography>
                  </Box>
                  <Typography variant="caption" color="text.secondary">Consecutive Late Rule</Typography>
                </Box>
              </Box>

              {p.description && (
                <Typography variant="caption" color="text.secondary" sx={{ display: 'block', borderTop: '1px solid', borderColor: 'divider', pt: 1 }}>
                  {p.description.length > 80 ? p.description.slice(0, 80) + '…' : p.description}
                </Typography>
              )}
            </CardContent>
          </Card>
        ))}
      </Box>

      {/* Add/Edit Dialog */}
      <Dialog open={dlg.open} onClose={() => setDlg({ open: false })} fullWidth maxWidth="sm">
        <DialogTitle>{dlg.item ? 'Edit Policy' : 'Add Attendance Policy'}</DialogTitle>
        <DialogContent sx={{ display: 'flex', flexDirection: 'column', gap: 2, pt: '16px !important' }}>
          <TextField label="Policy Name" size="small" value={form.name} onChange={e => set('name', e.target.value)} />

          {/* Shift presets */}
          {!dlg.item && (
            <Box sx={{ display: 'flex', gap: 1 }}>
              {SHIFT_PRESETS.map(s => (
                <Button key={s.label} size="small" variant="outlined" onClick={() => setForm((p: any) => ({ ...p, shift_start_time: s.start, shift_end_time: s.end, timezone: s.tz }))}>
                  {s.label}
                </Button>
              ))}
            </Box>
          )}

          <Box sx={{ display: 'flex', gap: 1 }}>
            <TextField label="Shift Start" type="time" size="small" sx={{ flex: 1 }} value={form.shift_start_time ?? ''} onChange={e => set('shift_start_time', e.target.value)} InputLabelProps={{ shrink: true }} helperText="Leave empty for no fixed start" />
            <TextField label="Shift End" type="time" size="small" sx={{ flex: 1 }} value={form.shift_end_time ?? ''} onChange={e => set('shift_end_time', e.target.value)} InputLabelProps={{ shrink: true }} helperText="Leave empty for no fixed end" />
          </Box>
          <FormControl size="small" fullWidth>
            <InputLabel>Timezone</InputLabel>
            <Select label="Timezone" value={form.timezone ?? 'UTC'} onChange={e => set('timezone', e.target.value)}>
              {['UTC','Asia/Karachi','America/Chicago','America/New_York','America/Los_Angeles','Europe/London'].map(tz => <MenuItem key={tz} value={tz}>{tz}</MenuItem>)}
            </Select>
          </FormControl>
          <Box sx={{ display: 'flex', gap: 1 }}>
            <TextField label="Work Hours per Day" size="small" type="number" sx={{ flex: 1 }} value={form.work_hours_per_day ?? 8} onChange={e => set('work_hours_per_day', Number(e.target.value))} inputProps={{ min: 1, max: 24, step: 0.5 }} helperText="Hours for a full day, breaks not included" />
            <TextField label="Break (min)" size="small" type="number" sx={{ flex: 1 }} value={form.break_minutes ?? 0} onChange={e => set('break_minutes', Number(e.target.value))} inputProps={{ min: 0, max: 240, step: 5, 'data-policy-break': true }}
              helperText={`Shift length: ${((Number(form.work_hours_per_day) || 0) + (Number(form.break_minutes) || 0) / 60).toFixed(1).replace(/\.0$/, '')} hours`} />
          </Box>
          <Box sx={{ display: 'flex', gap: 1 }}>
            <TextField label="Late Arrival Grace (min)" size="small" type="number" sx={{ flex: 1 }} value={form.late_arrival_grace_minutes} onChange={e => set('late_arrival_grace_minutes', Number(e.target.value))} />
            <TextField label="Early Departure Grace (min)" size="small" type="number" sx={{ flex: 1 }} value={form.early_departure_grace_minutes} onChange={e => set('early_departure_grace_minutes', Number(e.target.value))} />
          </Box>
          <Box sx={{ display: 'flex', gap: 1 }}>
            <TextField label="Overtime Rate (per hour)" size="small" type="number" sx={{ flex: 1 }} value={form.overtime_rate_per_hour ?? ''}
              onChange={e => set('overtime_rate_per_hour', e.target.value)} inputProps={{ min: 0, step: 0.01 }}
              helperText={`Hours past ${Number(form.work_hours_per_day) || 8} a day, 15 minutes at least. Empty: recorded, not paid`} />
            <FormControl size="small" sx={{ width: 120 }}>
              <InputLabel id="overtime-currency-label">Currency</InputLabel>
              <Select labelId="overtime-currency-label" label="Currency" value={form.overtime_currency ?? 'USD'} onChange={e => set('overtime_currency', e.target.value)}>
                {OVERTIME_CURRENCIES.map(c => <MenuItem key={c} value={c}>{c}</MenuItem>)}
              </Select>
            </FormControl>
          </Box>
          <FormControlLabel sx={{ mt: -1 }}
            control={<Checkbox size="small" checked={Boolean(form.off_day_overtime)} onChange={e => set('off_day_overtime', e.target.checked)} />}
            label="Every hour worked on a weekend or holiday is overtime" />
          <Box sx={{ display: 'flex', gap: 1 }}>
            <TextField label="Consecutive Late Days Limit" size="small" type="number" sx={{ flex: 1 }} value={form.consecutive_late_limit} onChange={e => set('consecutive_late_limit', Number(e.target.value))} />
            <FormControl size="small" sx={{ flex: 1 }}>
              <InputLabel>Strike Action</InputLabel>
              <Select label="Strike Action" value={form.late_strike_action ?? 'full_day'} onChange={e => set('late_strike_action', e.target.value)}>
                <MenuItem value="none">Flag only (no deduction)</MenuItem>
                <MenuItem value="half_day">Deduct half day</MenuItem>
                <MenuItem value="full_day">Deduct full day</MenuItem>
              </Select>
            </FormControl>
          </Box>
          <TextField label="Description" size="small" multiline rows={2} value={form.description} onChange={e => set('description', e.target.value)} />
          <FormControl size="small" fullWidth>
            <InputLabel>Status</InputLabel>
            <Select label="Status" value={form.is_active ? 'active' : 'inactive'} onChange={e => set('is_active', e.target.value === 'active')}>
              <MenuItem value="active">Active</MenuItem>
              <MenuItem value="inactive">Inactive</MenuItem>
            </Select>
          </FormControl>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setDlg({ open: false })}>Cancel</Button>
          <Button variant="contained" onClick={() => mut.mutate(form)} disabled={mut.isPending}>Save</Button>
        </DialogActions>
      </Dialog>
    </Box>
  )
}

function PolicyAssignmentsTab() {
  const qc = useQueryClient()
  const { data: assignments = [] } = useQuery({ queryKey: ['hr-employee-policy-assignments'], queryFn: fetchEmployeePolicyAssignments })
  const { data: empData } = useQuery({
    queryKey: ['hr-employees', 'list', EMPLOYEE_PICKER_LIMIT],
    queryFn: () => fetchHREmployees({ limit: EMPLOYEE_PICKER_LIMIT }),
  })
  const { data: policyData = [] } = useQuery({ queryKey: ['hr-attendance-policies'], queryFn: fetchAttendancePolicies })
  const employees: any[] = Array.isArray(empData) ? empData : (empData as any)?.items ?? []
  const policies: any[] = Array.isArray(policyData) ? policyData : (policyData as any)?.items ?? []
  const list: any[] = Array.isArray(assignments) ? assignments : (assignments as any)?.items ?? []
  const paged = usePagedRows(employees)

  const globalPolicy = policies.find((p: any) => p.is_default)

  const [dlg, setDlg] = useState(false)
  const [form, setForm] = useState<any>({ user_id: '', policy_id: '', effective_from: localIsoDate() })

  const mut = useMutation({ onError: showError,
    mutationFn: (d: any) => createEmployeePolicyAssignment(d),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['hr-employee-policy-assignments'] }); toast.success('Policy assigned'); setDlg(false) },
  })
  const del = useMutation({ onError: showError,
    mutationFn: deleteEmployeePolicyAssignment,
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['hr-employee-policy-assignments'] }); toast.success('Removed — employee will use global policy') },
  })

  const assignedMap = Object.fromEntries(list.map((a: any) => [a.user_id, a]))

  return (
    <Box>
      {globalPolicy && (
        <Box sx={{ mb: 2, p: 1.5, borderRadius: 1, bgcolor: 'rgba(101,80,189,0.07)', border: '1px solid', borderColor: 'primary.light', display: 'flex', alignItems: 'center', gap: 1 }}>
          <PublicOutlinedIcon sx={{ fontSize: 18, color: '#6550BD' }} />
          <Typography variant="body2">
            Global default: <strong>{globalPolicy.name}</strong> — applies to all employees without a specific assignment.
          </Typography>
        </Box>
      )}
      <Box sx={{ display: 'flex', justifyContent: 'flex-end', mb: 2 }}>
        <Button startIcon={<AddIcon />} variant="contained" size="small" onClick={() => { setForm({ user_id: '', policy_id: '', effective_from: localIsoDate() }); setDlg(true) }}>Assign Policy</Button>
      </Box>
      <TableContainer component={Paper}>
        <Table size="small">
          <TableHead><TableRow>
            {['Employee', 'Assigned Policy', 'Shift', 'Effective From', ''].map(h => <Th key={h}>{h}</Th>)}
          </TableRow></TableHead>
          <TableBody>
            {paged.pageRows.map((emp: any) => {
              const a = assignedMap[emp.id]
              const effectivePolicy = a?.policy ?? globalPolicy
              const isOverride = !!a
              return (
                <TableRow key={emp.id} hover>
                  <TableCell>
                    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                      <Avatar src={emp.avatar_url} sx={{ width: 28, height: 28, fontSize: 11, background: '#6550BD' }}>
                        {(emp.full_name ?? emp.email)?.[0]?.toUpperCase()}
                      </Avatar>
                      <Typography variant="body2">{emp.full_name ?? emp.email}</Typography>
                    </Box>
                  </TableCell>
                  <TableCell>
                    {effectivePolicy
                      ? <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                          <Chip size="small" label={effectivePolicy.name} sx={{ bgcolor: isOverride ? 'secondary.main' : 'primary.main', color: 'white' }} />
                          {!isOverride && <Chip size="small" label="global" variant="outlined" />}
                        </Box>
                      : <Typography variant="caption" color="text.secondary">No policy</Typography>}
                  </TableCell>
                  <TableCell>
                    {effectivePolicy?.shift_start_time
                      ? <Typography variant="caption">{effectivePolicy.shift_start_time}–{effectivePolicy.shift_end_time} ({effectivePolicy.timezone})</Typography>
                      : '—'}
                  </TableCell>
                  <TableCell>{a ? new Date(a.effective_from).toLocaleDateString() : <Typography variant="caption" color="text.secondary">—</Typography>}</TableCell>
                  <TableCell>
                    {isOverride
                      ? <Tooltip title="Remove override (revert to global)">
                          <IconButton size="small" sx={{ color: 'error.main' }} onClick={() => del.mutate(a.id)}><DeleteIcon fontSize="small" /></IconButton>
                        </Tooltip>
                      : <Button size="small" variant="outlined" sx={{ fontSize: 11 }}
                          onClick={() => { setForm({ user_id: emp.id, policy_id: '', effective_from: localIsoDate() }); setDlg(true) }}>
                          Override
                        </Button>}
                  </TableCell>
                </TableRow>
              )
            })}
          </TableBody>
        </Table>
      </TableContainer>
      {paged.pager}

      <Dialog open={dlg} onClose={() => setDlg(false)} maxWidth="xs" fullWidth>
        <DialogTitle>Assign Attendance Policy</DialogTitle>
        <DialogContent sx={{ display: 'flex', flexDirection: 'column', gap: 2, pt: '16px !important' }}>
          <SearchableSelect<number>
            label="Employee"
            value={form.user_id || ''}
            options={employees.map((employee: any) => ({
              value: employee.id,
              label: employee.full_name || employee.email,
              secondary: employee.email,
              keywords: `${employee.employee_number || ''} ${employee.department || ''}`,
            }))}
            onChange={value => setForm((previous: any) => ({ ...previous, user_id: value }))}
            noOptionsText="No matching employees"
          />
          <SearchableSelect<number>
            label="Policy"
            value={form.policy_id || ''}
            options={policies.map((policy: any) => ({
              value: policy.id,
              label: policy.name,
              secondary: policy.is_default ? 'Global policy' : undefined,
              keywords: policy.description || '',
            }))}
            onChange={value => setForm((previous: any) => ({ ...previous, policy_id: value }))}
            noOptionsText="No matching policies"
          />
          <TextField label="Effective From" type="date" size="small" value={form.effective_from} InputLabelProps={{ shrink: true }}
            onChange={e => setForm((p: any) => ({ ...p, effective_from: e.target.value }))} />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setDlg(false)}>Cancel</Button>
          <Button variant="contained" onClick={() => mut.mutate(form)} disabled={mut.isPending}>Assign</Button>
        </DialogActions>
      </Dialog>
    </Box>
  )
}

// The face station, today's marks, review and tracking (once their own page).
const LiveAttendance = lazy(() => import('@/pages/Attendance'))

function AttendanceSection() {
  const user = useAuthStore((s) => s.user)
  // Each tab needs the permission its server calls need: attendance for the
  // marks, register and sheet; HR for the policies.
  const marks = canAccessModule(user, 'attendance')
  const hr = canAccessModule(user, 'hr')
  // Tracking: the super admin and HR managers only, as before.
  const tracking = marks && (user?.role === 'superadmin' || user?.role === 'hr_manager')
  const tabs = [
    { label: 'Today', live: 0, show: marks },
    { label: 'Employees', live: 1, show: marks },
    { label: 'History', live: 2, show: marks },
    { label: 'Tracking', live: 3, show: tracking },
    { label: 'Attendance Records', body: AttendanceRecordsTab, show: marks },
    { label: 'Employee Sheet', body: EmployeeAttendanceSheetTab, show: marks },
    { label: 'Policies', body: AttendancePoliciesTab, show: hr },
    { label: 'Policy Assignments', body: PolicyAssignmentsTab, show: hr },
  ].filter((t) => t.show)
  const [tab, setTab] = useState(0)
  const current = tabs[Math.min(tab, tabs.length - 1)]
  const Body = current?.body
  return (
    <Box>
      <Typography variant="h6" fontWeight={700} gutterBottom>Attendance</Typography>
      <Tabs value={Math.min(tab, tabs.length - 1)} onChange={(_, v) => setTab(v)} variant="scrollable" scrollButtons="auto" allowScrollButtonsMobile sx={{ mb: 2 }}>
        {tabs.map((t) => <Tab key={t.label} label={t.label} />)}
      </Tabs>
      {current?.live !== undefined && (
        <Suspense fallback={<CircularProgress size={24} />}>
          <LiveAttendance view={current.live} />
        </Suspense>
      )}
      {Body && <Body />}
    </Box>
  )
}

// ══════════════════════════════════════════════════════════════════════════════
// LEAVE MANAGEMENT
// ══════════════════════════════════════════════════════════════════════════════

function LeaveRequestsTab() {
  const qc = useQueryClient()
  const [statusFilter, setStatusFilter] = useState<string>('pending')
  const [reviewDlg, setReviewDlg] = useState<{ open: boolean; item?: any; action?: 'approved' | 'rejected' }>({ open: false })
  const [comments, setComments] = useState('')

  const { data: requests } = useQuery({
    queryKey: ['hr-leave-requests', statusFilter],
    queryFn: () => fetchLeaveRequests(statusFilter ? { status: statusFilter, limit: HR_LIST_LIMIT } : { limit: HR_LIST_LIMIT }),
    staleTime: 0,
    refetchOnWindowFocus: true,
  })

  const reviewMut = useMutation({
    mutationFn: ({ id, status, comments }: { id: number; status: string; comments: string }) =>
      updateLeaveRequest(id, { status, comments }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['hr-leave-requests'] })
      qc.invalidateQueries({ queryKey: ['hr-leave-requests', 'approved'] })
      toast.success(reviewDlg.action === 'approved' ? 'Leave approved' : 'Leave rejected')
      setReviewDlg({ open: false })
      setComments('')
    },
    onError: (e: any) => toast.error(e?.response?.data?.detail ?? 'Action failed'),
  })

  const list: any[] = (requests as any)?.items ?? (Array.isArray(requests) ? requests : [])
  const paged = usePagedRows(list, statusFilter)

  const sColor = (s: string) => s === 'approved' ? 'success' : s === 'rejected' ? 'error' : s === 'cancelled' ? 'default' : 'warning'

  const openReview = (item: any, action: 'approved' | 'rejected') => {
    setComments('')
    setReviewDlg({ open: true, item, action })
  }

  const STATUS_FILTERS = ['pending', 'approved', 'rejected', 'cancelled', '']
  const STATUS_LABELS  = ['Pending', 'Approved', 'Rejected', 'Cancelled', 'All']

  return (
    <Box>
      {/* Status filter chips */}
      <Box sx={{ display: 'flex', gap: 1, mb: 2, flexWrap: 'wrap' }}>
        {STATUS_FILTERS.map((s, i) => (
          <Chip
            key={s}
            label={STATUS_LABELS[i]}
            onClick={() => setStatusFilter(s)}
            color={statusFilter === s ? (s === 'approved' ? 'success' : s === 'rejected' ? 'error' : s === 'cancelled' ? 'default' : 'primary') : 'default'}
            variant={statusFilter === s ? 'filled' : 'outlined'}
            size="small"
          />
        ))}
      </Box>

      <TableContainer component={Paper}>
        <Table size="small">
          <TableHead><TableRow>
            {['Employee', 'Type', 'From', 'To', 'Days', 'Reason', 'Status', 'Reviewed By', ''].map(h => <Th key={h}>{h}</Th>)}
          </TableRow></TableHead>
          <TableBody>
            {list.length === 0
              ? <TableRow><TableCell colSpan={9} align="center" sx={{ py: 4, color: 'text.secondary' }}>No {statusFilter || ''} leave requests.</TableCell></TableRow>
              : paged.pageRows.map((r: any) => (
                <TableRow key={r.id} hover>
                  <TableCell>
                    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                      <Avatar sx={{ width: 26, height: 26, fontSize: 11, bgcolor: 'primary.light' }}>
                        {(r.user?.full_name ?? r.user?.email ?? '?')[0]?.toUpperCase()}
                      </Avatar>
                      <Typography variant="body2">{r.user?.full_name ?? r.user?.email ?? r.user_id}</Typography>
                    </Box>
                  </TableCell>
                  <TableCell>
                    <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                      <Box sx={{ width: 8, height: 8, borderRadius: '50%', bgcolor: r.leave_type?.color ?? '#6b7280', flexShrink: 0 }} />
                      <Typography variant="body2" sx={{ fontStyle: r.leave_type ? 'normal' : 'italic', color: r.leave_type ? 'text.primary' : 'text.secondary' }}>
                        {r.leave_type?.name ?? (r.reason ? r.reason.split(':')[0] : 'Custom')}
                      </Typography>
                      {!r.leave_type && <Chip size="small" label="Custom" sx={{ fontSize: 10, height: 16 }} />}
                    </Box>
                  </TableCell>
                  <TableCell>{fmt(r.start_date)}</TableCell>
                  <TableCell>{fmt(r.end_date)}</TableCell>
                  <TableCell><Typography variant="body2" fontWeight={600}>{r.total_days}</Typography></TableCell>
                  <TableCell>
                    {r.reason
                      ? <Tooltip title={r.reason}><Typography variant="caption" color="text.secondary" sx={{ maxWidth: 120, display: 'block', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{r.reason}</Typography></Tooltip>
                      : <Typography variant="caption" color="text.disabled">—</Typography>}
                  </TableCell>
                  <TableCell>
                    <Chip size="small" label={r.status} color={sColor(r.status) as any} sx={{ fontWeight: 600 }} />
                    {r.comments && (
                      <Tooltip title={`HR note: ${r.comments}`}>
                        <Typography variant="caption" color="text.secondary" display="block" sx={{ maxWidth: 100, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                          {r.comments}
                        </Typography>
                      </Tooltip>
                    )}
                  </TableCell>
                  <TableCell>
                    {r.approved_by
                      ? <Box>
                          <Typography variant="caption" fontWeight={500}>{r.approved_by.full_name ?? r.approved_by.email}</Typography>
                          <Typography variant="caption" color="text.secondary" display="block">
                            {r.approved_at ? new Date(r.approved_at).toLocaleDateString() : ''}
                          </Typography>
                        </Box>
                      : <Typography variant="caption" color="text.disabled">—</Typography>}
                  </TableCell>
                  <TableCell sx={{ whiteSpace: 'nowrap' }}>
                    {r.status === 'pending' && (
                      <>
                        <Tooltip title="Approve">
                          <IconButton aria-label="Approve" color="success" sx={{ mr: 0.5 }}
                            onClick={() => openReview(r, 'approved')}>
                            <CheckIcon fontSize="small" />
                          </IconButton>
                        </Tooltip>
                        <Tooltip title="Reject">
                          <IconButton aria-label="Reject" color="error"
                            onClick={() => openReview(r, 'rejected')}>
                            <CloseIcon fontSize="small" />
                          </IconButton>
                        </Tooltip>
                      </>
                    )}
                  </TableCell>
                </TableRow>
              ))}
          </TableBody>
        </Table>
      </TableContainer>
      {paged.pager}

      {/* Approve / Reject dialog */}
      <Dialog open={reviewDlg.open} onClose={() => setReviewDlg({ open: false })} maxWidth="xs" fullWidth>
        <DialogTitle sx={{ color: reviewDlg.action === 'approved' ? 'success.main' : 'error.main' }}>
          {reviewDlg.action === 'approved' ? 'Approve Leave' : 'Reject Leave'}
        </DialogTitle>
        <DialogContent sx={{ pt: '12px !important' }}>
          {reviewDlg.item && (
            <Box sx={{ mb: 2, p: 1.5, bgcolor: 'grey.50', borderRadius: 1 }}>
              <Typography variant="body2" fontWeight={600}>{reviewDlg.item.user?.full_name ?? reviewDlg.item.user?.email}</Typography>
              <Typography variant="caption" color="text.secondary">
                {reviewDlg.item.leave_type?.name ?? (reviewDlg.item.reason ? reviewDlg.item.reason.split(':')[0] : 'Custom Leave')} · {fmt(reviewDlg.item.start_date)} – {fmt(reviewDlg.item.end_date)} ({reviewDlg.item.total_days} day(s))
              </Typography>
            </Box>
          )}
          <TextField
            label="Comments (optional)"
            multiline rows={3} fullWidth size="small"
            value={comments}
            onChange={e => setComments(e.target.value)}
            placeholder={reviewDlg.action === 'rejected' ? 'Reason for rejection...' : 'Any notes for the employee...'}
          />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setReviewDlg({ open: false })}>Cancel</Button>
          <Button
            variant="contained"
            color={reviewDlg.action === 'approved' ? 'success' : 'error'}
            disabled={reviewMut.isPending}
            onClick={() => reviewMut.mutate({ id: reviewDlg.item.id, status: reviewDlg.action!, comments })}
          >
            {reviewDlg.action === 'approved' ? 'Approve' : 'Reject'}
          </Button>
        </DialogActions>
      </Dialog>
    </Box>
  )
}

function LeaveTypesTab() {
  const qc = useQueryClient()
  const { data: types = [] } = useQuery({ queryKey: ['hr-leave-types'], queryFn: fetchLeaveTypes })
  const [dlg, setDlg] = useState<{ open: boolean; item?: any }>({ open: false })
  const [form, setForm] = useState<any>({ name: '', max_days_per_year: 0, is_paid: true, color: '#6550BD', description: '', carry_forward_days: 0, is_active: true })

  const list: any[] = Array.isArray(types) ? types : (types as any).items ?? []
  const activeCount = list.filter((t: any) => t.is_active !== false).length
  const paidCount   = list.filter((t: any) => t.is_paid).length

  const openAdd  = () => { setForm({ name: '', max_days_per_year: 0, is_paid: true, color: '#6550BD', description: '', carry_forward_days: 0, is_active: true }); setDlg({ open: true }) }
  const openEdit = (t: any) => { setForm({ ...t }); setDlg({ open: true, item: t }) }
  const set = (k: string, v: any) => setForm((p: any) => ({ ...p, [k]: v }))

  const mut = useMutation({ onError: showError,
    mutationFn: (d: any) => dlg.item ? updateLeaveType(dlg.item.id, d) : createLeaveType(d),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['hr-leave-types'] }); qc.invalidateQueries({ queryKey: ['leave-types'] }); toast.success('Saved'); setDlg({ open: false }) },
  })
  const del = useMutation({ onError: showError, mutationFn: deleteLeaveType, onSuccess: () => { qc.invalidateQueries({ queryKey: ['hr-leave-types'] }); qc.invalidateQueries({ queryKey: ['leave-types'] }); toast.success('Deleted') } })

  return (
    <Box>
      {/* KPI Cards */}
      <StatSummary ariaLabel="Leave types" tiles={[
        { label: 'Total Leave Types', value: <AnimatedNumber value={list.length} />, color: '#98A2B3' },
        { label: 'Active Types', value: <AnimatedNumber value={activeCount} />, color: '#12B76A' },
        { label: 'Paid Leave Types', value: <AnimatedNumber value={paidCount} />, color: '#98A2B3' },
        { label: 'Unpaid Types', value: <AnimatedNumber value={list.length - paidCount} />, color: '#98A2B3' },
      ]} />

      <Box sx={{ display: 'flex', justifyContent: 'flex-end', mb: 2 }}>
        <Button startIcon={<AddIcon />} variant="contained" onClick={openAdd}>Add Leave Type</Button>
      </Box>

      {/* Cards Grid */}
      <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(min(280px, 100%), 1fr))', gap: 2 }}>
        {list.length === 0 ? (
          <Typography color="text.secondary" sx={{ gridColumn: '1/-1', py: 4, textAlign: 'center' }}>
            No leave types yet. Add one to let employees apply for leave.
          </Typography>
        ) : list.map((t: any) => (
          <Card key={t.id} sx={{ position: 'relative', borderLeft: `4px solid ${t.color ?? '#6550BD'}`, opacity: t.is_active === false ? 0.6 : 1 }}>
            <CardContent>
              <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', mb: 1 }}>
                <Box sx={{ display: 'flex', gap: 1.5, alignItems: 'center' }}>
                  <Box sx={{ width: 40, height: 40, borderRadius: 2, bgcolor: `${t.color ?? '#6550BD'}22`, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                    <Box sx={{ width: 18, height: 18, borderRadius: '50%', bgcolor: t.color ?? '#6550BD' }} />
                  </Box>
                  <Typography variant="subtitle1" fontWeight={600}>{t.name}</Typography>
                </Box>
                <Box sx={{ display: 'flex', gap: 0.5 }}>
                  <Tooltip title="Edit"><IconButton size="small" sx={{ color: 'warning.main' }} onClick={() => openEdit(t)}><EditIcon fontSize="small" /></IconButton></Tooltip>
                  <Tooltip title="Delete"><IconButton size="small" sx={{ color: 'error.main' }} onClick={() => del.mutate(t.id)}><DeleteIcon fontSize="small" /></IconButton></Tooltip>
                </Box>
              </Box>

              <Box sx={{ display: 'flex', gap: 1, mb: 1.5, flexWrap: 'wrap' }}>
                <Chip size="small" label={t.is_active !== false ? 'Active' : 'Inactive'} color={t.is_active !== false ? 'success' : 'default'} />
                <Chip size="small" label={t.is_paid ? 'Paid' : 'Unpaid'} color={t.is_paid ? 'primary' : 'default'} variant="outlined" />
              </Box>

              <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' }, gap: 1 }}>
                <Box>
                  <Typography variant="body2" fontWeight={700}>{t.max_days_per_year > 0 ? `${t.max_days_per_year} days` : 'Unlimited'}</Typography>
                  <Typography variant="caption" color="text.secondary">Per Year</Typography>
                </Box>
                <Box>
                  <Typography variant="body2" fontWeight={700}>{t.carry_forward_days ?? 0} days</Typography>
                  <Typography variant="caption" color="text.secondary">Carry Forward</Typography>
                </Box>
              </Box>

              {t.description && (
                <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1, borderTop: '1px solid', borderColor: 'divider', pt: 1 }}>
                  {t.description}
                </Typography>
              )}
            </CardContent>
          </Card>
        ))}
      </Box>

      {/* Add / Edit Dialog */}
      <Dialog open={dlg.open} onClose={() => setDlg({ open: false })} maxWidth="sm" fullWidth>
        <DialogTitle>{dlg.item ? 'Edit Leave Type' : 'Add Leave Type'}</DialogTitle>
        <DialogContent sx={{ display: 'flex', flexDirection: 'column', gap: 2, pt: '16px !important' }}>
          <TextField label="Name" size="small" fullWidth required value={form.name ?? ''} onChange={e => set('name', e.target.value)} />
          <TextField label="Max Days Per Year (0 = unlimited)" type="number" size="small" fullWidth value={form.max_days_per_year ?? 0} onChange={e => set('max_days_per_year', Number(e.target.value))} />
          <TextField label="Carry Forward Days" type="number" size="small" fullWidth value={form.carry_forward_days ?? 0} onChange={e => set('carry_forward_days', Number(e.target.value))} />
          <FormControl size="small" fullWidth>
            <InputLabel>Type</InputLabel>
            <Select label="Type" value={form.is_paid ? 'true' : 'false'} onChange={e => set('is_paid', e.target.value === 'true')}>
              <MenuItem value="true">Paid</MenuItem>
              <MenuItem value="false">Unpaid</MenuItem>
            </Select>
          </FormControl>
          <Box sx={{ display: 'flex', gap: 2, alignItems: 'center' }}>
            <TextField label="Color" size="small" type="color" value={form.color ?? '#6550BD'} onChange={e => set('color', e.target.value)} sx={{ width: 90 }} inputProps={{ style: { padding: 4, height: 32 } }} />
            <Box sx={{ width: 32, height: 32, borderRadius: 1, bgcolor: form.color ?? '#6550BD' }} />
            <Typography variant="caption" color="text.secondary">Colour shown on leave requests</Typography>
          </Box>
          <FormControl size="small" fullWidth>
            <InputLabel>Status</InputLabel>
            <Select label="Status" value={form.is_active !== false ? 'true' : 'false'} onChange={e => set('is_active', e.target.value === 'true')}>
              <MenuItem value="true">Active (visible to employees)</MenuItem>
              <MenuItem value="false">Inactive (hidden)</MenuItem>
            </Select>
          </FormControl>
          <TextField label="Description (optional)" size="small" fullWidth multiline rows={2} value={form.description ?? ''} onChange={e => set('description', e.target.value)} />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setDlg({ open: false })}>Cancel</Button>
          <Button variant="contained" onClick={() => mut.mutate(form)} disabled={mut.isPending || !form.name}>Save</Button>
        </DialogActions>
      </Dialog>
    </Box>
  )
}

function LeaveSection() {
  const [tab, setTab] = useState(0)
  return (
    <Box>
      <Typography variant="h6" fontWeight={700} gutterBottom>Leave Management</Typography>
      <Tabs value={tab} onChange={(_, v) => setTab(v)} sx={{ mb: 2 }}>
        <Tab label="Requests" /><Tab label="Leave Types" />
      </Tabs>
      {tab === 0 && <LeaveRequestsTab />}
      {tab === 1 && <LeaveTypesTab />}
    </Box>
  )
}

// ══════════════════════════════════════════════════════════════════════════════
// TIMESHEETS
// ══════════════════════════════════════════════════════════════════════════════

const DAY_STATUS_META: Record<string, { label: string; color: 'success'|'error'|'warning'|'info'|'default' }> = {
  full_day:    { label: 'Full Day',    color: 'success' },
  half_day:    { label: 'Half Day',    color: 'warning' },
  early_leave: { label: 'Early Leave', color: 'info' },
  absent:      { label: 'Absent',      color: 'error' },
  on_leave:    { label: 'On Leave',    color: 'default' },
  holiday:     { label: 'Holiday',     color: 'default' },
}

function EmployeeSubmissionsTab() {
  const qc = useQueryClient()
  const [statusFilter, setStatusFilter] = useState<string>('submitted')
  const [reviewDlg, setReviewDlg] = useState<{ open: boolean; item?: any; action?: 'approve' | 'reject' }>({ open: false })
  const [notes, setNotes] = useState('')

  // Always fetch all for KPI counts
  const { data: allRaw } = useQuery({
    queryKey: ['hr-employee-submissions-all'],
    queryFn: () => fetchEmployeeSubmissions({ limit: HR_LIST_LIMIT }),
    staleTime: 0,
  })
  const allList: any[] = (allRaw as any)?.items ?? (Array.isArray(allRaw) ? allRaw : [])

  // Filtered list for the table
  const { data: raw, isLoading } = useQuery({
    queryKey: ['hr-employee-submissions', statusFilter],
    queryFn: () => fetchEmployeeSubmissions(statusFilter ? { status: statusFilter, limit: HR_LIST_LIMIT } : { limit: HR_LIST_LIMIT }),
    staleTime: 0,
  })
  const list: any[] = (raw as any)?.items ?? (Array.isArray(raw) ? raw : [])
  const paged = usePagedRows(list, statusFilter)

  const reviewMut = useMutation({
    mutationFn: ({ id, status }: { id: number; status: string }) =>
      reviewEmployeeSubmission(id, { status, review_notes: notes || undefined }),
    onSuccess: (_, { status }) => {
      qc.invalidateQueries({ queryKey: ['hr-employee-submissions'] })
      toast.success(status === 'approved' ? 'Timesheet approved' : 'Timesheet rejected')
      setReviewDlg({ open: false })
      setNotes('')
    },
    onError: (e: any) => toast.error(e?.response?.data?.detail ?? 'Error'),
  })

  const pendingCnt  = allList.filter(i => i.status === 'submitted').length
  const approvedCnt = allList.filter(i => i.status === 'approved').length
  const totalHours  = allList.filter(i => i.status === 'approved').reduce((s: number, i: any) => s + (Number(i.hours) || 0), 0)

  const FILTERS = [
    { value: 'submitted', label: `Pending Review${pendingCnt > 0 ? ` (${pendingCnt})` : ''}`, color: 'warning' as const },
    { value: 'approved',  label: 'Approved',  color: 'success' as const },
    { value: 'rejected',  label: 'Rejected',  color: 'error' as const },
    { value: '',          label: 'All',       color: 'default' as const },
  ]

  return (
    <Box>
      {/* KPIs */}
      <StatSummary ariaLabel="Timesheets" tiles={[
        { label: 'Pending Review', value: <AnimatedNumber value={pendingCnt} />, color: '#F79009' },
        { label: 'Approved', value: <AnimatedNumber value={approvedCnt} />, color: '#12B76A' },
        { label: 'Total Approved Hours', value: `${totalHours.toFixed(1)}h`, color: '#98A2B3' },
        { label: 'Total Entries', value: <AnimatedNumber value={allList.length} />, color: '#98A2B3' },
      ]} />

      {/* Status filter chips + download */}
      <Box sx={{ display: 'flex', gap: 1, mb: 2, flexWrap: 'wrap', alignItems: 'center' }}>
        {FILTERS.map(f => (
          <Chip
            key={f.value}
            label={f.label}
            onClick={() => setStatusFilter(f.value)}
            color={statusFilter === f.value ? f.color : 'default'}
            variant={statusFilter === f.value ? 'filled' : 'outlined'}
            size="small"
          />
        ))}
        <Box sx={{ ml: 'auto' }}>
          <Button
            startIcon={<DownloadIcon />} variant="outlined" size="small" color="success"
            onClick={() => downloadTimesheetSubmissions(statusFilter ? { status: statusFilter } : {}, `timesheets_${statusFilter || 'all'}.csv`).catch(() => toast.error('Download failed'))}
          >
            Download CSV
          </Button>
        </Box>
      </Box>

      {isLoading ? <CircularProgress /> : (
        <>
        <TableContainer component={Paper}>
          <Table size="small">
            <TableHead><TableRow>
              {['Employee', 'Date', 'Task', 'Project', 'Hours', 'Submitted', 'Status', 'HR Notes', ''].map(h => <Th key={h}>{h}</Th>)}
            </TableRow></TableHead>
            <TableBody>
              {list.length === 0
                ? <TableRow><TableCell colSpan={9} align="center" sx={{ py: 4, color: 'text.secondary' }}>
                    {statusFilter === 'submitted' ? 'No pending submissions — all caught up!' : `No ${statusFilter || ''} timesheets found.`}
                  </TableCell></TableRow>
                : paged.pageRows.map((ts: any) => (
                  <TableRow key={ts.id} hover sx={ts.status === 'submitted' ? { bgcolor: 'rgba(245,158,11,0.04)' } : undefined}>
                    <TableCell>
                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                        <Avatar sx={{ width: 26, height: 26, fontSize: 11, background: '#6550BD' }}>
                          {(ts.user?.full_name ?? ts.user?.email ?? '?')[0]?.toUpperCase()}
                        </Avatar>
                        <Typography variant="body2">{ts.user?.full_name ?? ts.user?.email ?? ts.user_id}</Typography>
                      </Box>
                    </TableCell>
                    <TableCell>{fmt(ts.work_date)}</TableCell>
                    <TableCell>
                      <Typography variant="body2" fontWeight={600}>{ts.task_title ?? '—'}</Typography>
                      {ts.description && (
                        <Tooltip title={ts.description}>
                          <Typography variant="caption" color="text.secondary" sx={{ maxWidth: 160, display: 'block', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', cursor: 'help' }}>
                            {ts.description}
                          </Typography>
                        </Tooltip>
                      )}
                    </TableCell>
                    <TableCell>
                      {ts.project
                        ? <Chip size="small" label={ts.project} variant="outlined" sx={{ borderColor: 'primary.main', color: 'primary.main' }} />
                        : <Typography variant="caption" color="text.disabled">—</Typography>}
                    </TableCell>
                    <TableCell><Typography variant="body2" fontWeight={700}>{ts.hours}h</Typography></TableCell>
                    <TableCell>
                      <Typography variant="caption">{ts.submitted_at ? new Date(ts.submitted_at).toLocaleDateString() : '—'}</Typography>
                    </TableCell>
                    <TableCell>
                      <Chip size="small"
                        label={ts.status === 'submitted' ? 'Pending' : ts.status}
                        color={ts.status === 'approved' ? 'success' : ts.status === 'rejected' ? 'error' : ts.status === 'submitted' ? 'warning' : 'default'}
                        sx={{ fontWeight: 600 }}
                      />
                    </TableCell>
                    <TableCell sx={{ maxWidth: 130 }}>
                      {ts.review_notes
                        ? <Tooltip title={ts.review_notes}>
                            <Typography variant="caption" sx={{ maxWidth: 120, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', display: 'block', cursor: 'help', color: 'text.secondary' }}>
                              {ts.review_notes}
                            </Typography>
                          </Tooltip>
                        : <Typography variant="caption" color="text.disabled">—</Typography>}
                    </TableCell>
                    <TableCell sx={{ whiteSpace: 'nowrap' }}>
                      {ts.status === 'submitted' && (
                        <Box sx={{ display: 'flex', gap: 0.5 }}>
                          <Tooltip title="Approve">
                            <IconButton aria-label="Approve" color="success"
                              onClick={() => { setNotes(''); setReviewDlg({ open: true, item: ts, action: 'approve' }) }}>
                              <CheckIcon fontSize="small" />
                            </IconButton>
                          </Tooltip>
                          <Tooltip title="Reject">
                            <IconButton aria-label="Reject" color="error"
                              onClick={() => { setNotes(''); setReviewDlg({ open: true, item: ts, action: 'reject' }) }}>
                              <CloseIcon fontSize="small" />
                            </IconButton>
                          </Tooltip>
                        </Box>
                      )}
                    </TableCell>
                  </TableRow>
                ))}
            </TableBody>
          </Table>
        </TableContainer>
        {paged.pager}
        </>
      )}

      {/* Review Dialog */}
      <Dialog open={reviewDlg.open} onClose={() => setReviewDlg({ open: false })} maxWidth="xs" fullWidth>
        <DialogTitle sx={{ color: reviewDlg.action === 'approve' ? 'success.main' : 'error.main' }}>
          {reviewDlg.action === 'approve' ? 'Approve Timesheet' : 'Reject Timesheet'}
        </DialogTitle>
        <DialogContent sx={{ pt: '12px !important' }}>
          {reviewDlg.item && (
            <Box sx={{ mb: 2, p: 1.5, bgcolor: 'grey.50', borderRadius: 1 }}>
              <Typography variant="body2" fontWeight={600}>{reviewDlg.item.user?.full_name ?? reviewDlg.item.user?.email}</Typography>
              <Typography variant="caption" color="text.secondary">
                {reviewDlg.item.task_title} · {fmt(reviewDlg.item.work_date)} · {reviewDlg.item.hours}h
              </Typography>
              {reviewDlg.item.description && (
                <Typography variant="caption" color="text.secondary" display="block">{reviewDlg.item.description}</Typography>
              )}
            </Box>
          )}
          <TextField
            label={reviewDlg.action === 'reject' ? 'Reason for rejection (required)' : 'Notes for employee (optional)'}
            size="small" fullWidth multiline rows={3}
            value={notes} onChange={e => setNotes(e.target.value)}
            placeholder={reviewDlg.action === 'reject' ? 'Explain why this is being rejected...' : 'Any feedback for the employee...'}
          />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setReviewDlg({ open: false })}>Cancel</Button>
          <Button
            variant="contained"
            color={reviewDlg.action === 'approve' ? 'success' : 'error'}
            disabled={reviewMut.isPending || (reviewDlg.action === 'reject' && !notes.trim())}
            onClick={() => reviewMut.mutate({ id: reviewDlg.item!.id, status: reviewDlg.action === 'approve' ? 'approved' : 'rejected' })}
          >
            {reviewDlg.action === 'approve' ? 'Approve' : 'Reject'}
          </Button>
        </DialogActions>
      </Dialog>
    </Box>
  )
}

function AttendanceTimesheetsTab() {
  const qc = useQueryClient()
  const now = new Date()
  const [filterYear, setFilterYear]   = useState(now.getFullYear())
  const [filterMonth, setFilterMonth] = useState(now.getMonth() + 1)

  const dateFrom = `${filterYear}-${String(filterMonth).padStart(2,'0')}-01`
  const dateTo   = localIsoDate(new Date(filterYear, filterMonth, 0))

  // A month is often more rows than one page: the table pages through them,
  // and the totals come from the server for the whole month.
  const TS_PAGE_SIZE = 100
  const [tsPage, setTsPage] = useState(0)
  // Just the weekend and holiday work still waiting for HR.
  const [onlyAwaiting, setOnlyAwaiting] = useState(false)
  // Just the overtime still waiting for HR.
  const [onlyOvertime, setOnlyOvertime] = useState(false)
  useEffect(() => { setTsPage(0) }, [filterYear, filterMonth, onlyAwaiting, onlyOvertime])
  const { data: tsData, isLoading } = useQuery({
    queryKey: ['hr-timesheets', filterYear, filterMonth, tsPage, onlyAwaiting, onlyOvertime],
    queryFn: () => fetchTimesheets({
      date_from: dateFrom, date_to: dateTo, skip: tsPage * TS_PAGE_SIZE, limit: TS_PAGE_SIZE,
      ...(onlyAwaiting ? { awaiting_approval: true } : {}),
      ...(onlyOvertime ? { overtime_pending: true } : {}),
    }),
  })
  const list: any[] = (tsData as any)?.items ?? (Array.isArray(tsData) ? tsData : [])
  const tsTotal: number = (tsData as any)?.total ?? list.length
  const tsSummary = (tsData as any)?.summary

  // Manual add/edit dialog
  const [dlg, setDlg] = useState<{ open: boolean; item?: any }>({ open: false })
  const [form, setForm] = useState<any>({})
  const openAdd = () => { setForm({}); setDlg({ open: true }) }
  const openEdit = (ts: any) => { setForm({ ...ts, work_date: ts.work_date }); setDlg({ open: true, item: ts }) }

  // Generate from attendance dialog
  const [genDlg, setGenDlg] = useState(false)
  const [genYear, setGenYear]   = useState(now.getFullYear())
  const [genMonth, setGenMonth] = useState(now.getMonth() + 1)

  const mut = useMutation({
    mutationFn: (d: any) => dlg.item ? updateTimesheet(dlg.item.id, d) : createTimesheet(d),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['hr-timesheets'] }); toast.success('Saved'); setDlg({ open: false }) },
    onError: () => toast.error('Save failed'),
  })
  const del = useMutation({ onError: showError,
    mutationFn: deleteTimesheet,
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['hr-timesheets'] }); toast.success('Deleted') },
  })
  const genMut = useMutation({
    mutationFn: () => generateTimesheets({ year: genYear, month: genMonth }),
    onSuccess: (r: any) => {
      qc.invalidateQueries({ queryKey: ['hr-timesheets'] })
      toast.success(`Generated: ${r.created} new, ${r.updated} updated`)
      setGenDlg(false)
    },
    onError: () => toast.error('Generation failed'),
  })

  const approve = (id: number) => updateTimesheet(id, { status: 'approved' }).then(() => { qc.invalidateQueries({ queryKey: ['hr-timesheets'] }); toast.success('Approved') })
  const reject  = (id: number) => updateTimesheet(id, { status: 'rejected' }).then(() => { qc.invalidateQueries({ queryKey: ['hr-timesheets'] }); toast.success('Rejected') })
  const overtimeMut = useMutation({ onError: showError,
    mutationFn: ({ id, decision }: { id: number; decision: 'approved' | 'rejected' }) => decideOvertime(id, decision),
    onSuccess: (_: any, v: { id: number; decision: 'approved' | 'rejected' }) => { qc.invalidateQueries({ queryKey: ['hr-timesheets'] }); toast.success(v.decision === 'approved' ? 'Overtime approved' : 'Overtime rejected') },
  })

  const reviewColor = (s: string) => s === 'approved' ? 'success' : s === 'rejected' ? 'error' : s === 'submitted' ? 'warning' : 'default'

  // Monthly totals
  // The whole month, from the server. "Earned" is what payroll pays: not a
  // rejected day, and weekend or holiday work only once HR approves it.
  const totalWage    = Number(tsSummary?.paid_wages ?? 0)
  const awaiting     = Number(tsSummary?.awaiting_approval ?? 0)
  const overtimeWaiting = Number(tsSummary?.overtime_pending ?? 0)
  const totalHours   = Number(tsSummary?.hours ?? 0)
  const fullDays     = Number(tsSummary?.full_days ?? 0)
  const halfDays     = Number(tsSummary?.half_days ?? 0)
  const earlyLeaves  = Number(tsSummary?.early_leave ?? 0)
  const absences     = Number(tsSummary?.absent ?? 0)

  return (
    <Box>
      {/* Actions */}
      <Box sx={{ display: 'flex', justifyContent: 'flex-end', gap: 1, mb: 2 }}>
        <Button
          startIcon={<DownloadIcon />} variant="outlined" size="small" color="success"
          onClick={() => downloadAttendanceSheet({ date_from: dateFrom, date_to: dateTo }, `attendance_${filterYear}_${String(filterMonth).padStart(2,'0')}.csv`).catch(() => toast.error('Download failed'))}
        >
          Download CSV
        </Button>
        <Button variant="outlined" size="small" onClick={() => setGenDlg(true)}>Generate from Attendance</Button>
        <Button startIcon={<AddIcon />} variant="contained" size="small" onClick={openAdd}>Add Manual</Button>
      </Box>

      {/* Month filter */}
      <Box sx={{ display: 'flex', gap: 2, mb: 2, flexWrap: 'wrap', alignItems: 'center' }}>
        <FormControl size="small" sx={{ minWidth: 100 }}>
          <InputLabel>Month</InputLabel>
          <Select label="Month" value={filterMonth} onChange={e => setFilterMonth(Number(e.target.value))}>
            {MONTHS.map((m, i) => <MenuItem key={i} value={i+1}>{m}</MenuItem>)}
          </Select>
        </FormControl>
        <FormControl size="small" sx={{ minWidth: 90 }}>
          <InputLabel>Year</InputLabel>
          <Select label="Year" value={filterYear} onChange={e => setFilterYear(Number(e.target.value))}>
            {[now.getFullYear()-1, now.getFullYear(), now.getFullYear()+1].map(y => <MenuItem key={y} value={y}>{y}</MenuItem>)}
          </Select>
        </FormControl>

        {/* Summary chips */}
        {list.length > 0 && (
          <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
            <Chip size="small" label={`${fullDays} full`} color="success" />
            <Chip size="small" label={`${halfDays} half`} color="warning" />
            <Chip size="small" label={`${earlyLeaves} early`} color="info" />
            <Chip size="small" label={`${absences} absent`} color="error" />
            <Chip size="small" label={`${totalHours.toFixed(1)}h total`} sx={{ bgcolor: 'primary.main', color: 'white' }} />
            <Chip size="small" label={`$${totalWage.toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2})} earned`} sx={{ bgcolor: '#ECFDF3', color: '#067647' }} />
            {(awaiting > 0 || onlyAwaiting) && (
              <Chip
                size="small"
                color="warning"
                variant={onlyAwaiting ? 'filled' : 'outlined'}
                label={onlyAwaiting ? `Showing ${awaiting} that need approval · show all` : `${awaiting} need approval`}
                onClick={() => setOnlyAwaiting(value => !value)}
                aria-pressed={onlyAwaiting}
              />
            )}
            {(overtimeWaiting > 0 || onlyOvertime) && (
              <Chip
                size="small"
                color="warning"
                variant={onlyOvertime ? 'filled' : 'outlined'}
                label={onlyOvertime ? `Showing ${overtimeWaiting} overtime to approve · show all` : `${overtimeWaiting} overtime to approve`}
                onClick={() => setOnlyOvertime(value => !value)}
                aria-pressed={onlyOvertime}
              />
            )}
          </Box>
        )}
      </Box>

      {isLoading ? <CircularProgress /> : (
        <Paper>
        <TableContainer>
          <Table size="small">
            <TableHead><TableRow>
              {['#','Employee','Date','Day Status','Hours','Miles','Daily Wage','Overtime','Project','Review Status','Actions'].map(h => <Th key={h}>{h}</Th>)}
            </TableRow></TableHead>
            <TableBody>
              {list.length === 0
                ? <TableRow><TableCell colSpan={11} align="center" sx={{ py: 4 }}>No timesheet records for this month. Use "Generate from Attendance" to auto-populate.</TableCell></TableRow>
                : list.map((ts: any, i: number) => {
                  const rowNumber = tsPage * TS_PAGE_SIZE + i + 1
                  const ds = DAY_STATUS_META[ts.day_status] ?? { label: ts.day_status ?? '—', color: 'default' }
                  return (
                    <TableRow key={ts.id} hover>
                      <TableCell>{rowNumber}</TableCell>
                      <TableCell>
                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                          <Avatar sx={{ width: 26, height: 26, fontSize: 11, background: '#6550BD' }}>
                            {(ts.user?.full_name ?? ts.user?.email ?? '?')[0]?.toUpperCase()}
                          </Avatar>
                          <Typography variant="body2">{ts.user?.full_name ?? ts.user?.email ?? ts.user_id}</Typography>
                        </Box>
                      </TableCell>
                      <TableCell>{fmt(ts.work_date)}</TableCell>
                      <TableCell>
                        {ts.day_status
                          ? <Chip size="small" label={ds.label} color={ds.color} />
                          : <Typography variant="caption" color="text.secondary">Manual</Typography>}
                      </TableCell>
                      <TableCell sx={{ fontWeight: 700, color: 'primary.main' }}>
                        {(ts.hours_worked ?? ts.hours ?? 0).toFixed(2)}h
                      </TableCell>
                      <TableCell data-timesheet-miles sx={{ whiteSpace: 'nowrap' }}>
                        {Number(ts.miles) > 0
                          ? `${Number(ts.miles).toLocaleString(undefined, { maximumFractionDigits: 1 })} mi`
                          : <Typography variant="caption" color="text.disabled">—</Typography>}
                      </TableCell>
                      <TableCell sx={{ fontWeight: 700 }}>
                        {ts.daily_wage_earned != null
                          ? `$${Number(ts.daily_wage_earned).toFixed(2)}`
                          : '—'}
                      </TableCell>
                      <TableCell sx={{ whiteSpace: 'nowrap' }}>
                        {Number(ts.overtime_hours) > 0 ? (
                          <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                            <Box>
                              <Typography variant="body2" fontWeight={700}>{Number(ts.overtime_hours).toFixed(2)}h</Typography>
                              {ts.overtime_pay != null && <Typography variant="caption" sx={{ display: 'block' }}>{moneyIn(ts.overtime_pay, ts.overtime_currency)}</Typography>}
                              <Chip size="small" label={ts.overtime_pay != null ? OVERTIME_STATUS[ts.overtime_status]?.short ?? 'Overtime' : 'Not paid'}
                                color={ts.overtime_pay != null ? OVERTIME_STATUS[ts.overtime_status]?.color ?? 'default' : 'default'} sx={{ mt: 0.25 }} />
                            </Box>
                            {ts.overtime_status === 'pending' && (
                              <>
                                <Tooltip title="Approve overtime"><IconButton size="small" color="success" aria-label="Approve overtime" disabled={overtimeMut.isPending} onClick={() => overtimeMut.mutate({ id: ts.id, decision: 'approved' })}><CheckIcon fontSize="small" /></IconButton></Tooltip>
                                <Tooltip title="Reject overtime"><IconButton size="small" color="error" aria-label="Reject overtime" disabled={overtimeMut.isPending} onClick={() => overtimeMut.mutate({ id: ts.id, decision: 'rejected' })}><CloseIcon fontSize="small" /></IconButton></Tooltip>
                              </>
                            )}
                          </Box>
                        ) : <Typography variant="caption" color="text.disabled">—</Typography>}
                      </TableCell>
                      <TableCell>
                        {ts.project
                          ? <Chip size="small" label={ts.project} variant="outlined" sx={{ borderColor: 'primary.main', color: 'primary.main' }} />
                          : '—'}
                      </TableCell>
                      <TableCell>
                        {ts.needs_approval && ts.status === 'submitted'
                          ? (
                            <Tooltip title={ts.deduction_reason || 'Work on a weekend or holiday is paid once approved'}>
                              <Chip size="small" label="Needs approval" color="warning" />
                            </Tooltip>
                          )
                          : <Chip size="small" label={ts.status} color={reviewColor(ts.status) as any} />}
                      </TableCell>
                      <TableCell sx={{ whiteSpace: 'nowrap' }}>
                        <Tooltip title="Edit"><IconButton size="small" onClick={() => openEdit(ts)}><EditIcon fontSize="small" /></IconButton></Tooltip>
                        {ts.status === 'submitted' && (
                          <>
                            <Tooltip title="Approve"><IconButton size="small" color="success" onClick={() => approve(ts.id)}><CheckIcon fontSize="small" /></IconButton></Tooltip>
                            <Tooltip title="Reject"><IconButton size="small" color="error" onClick={() => reject(ts.id)}><CloseIcon fontSize="small" /></IconButton></Tooltip>
                          </>
                        )}
                        <CrudDeleteBtn onDelete={() => del.mutate(ts.id)} />
                      </TableCell>
                    </TableRow>
                  )
                })}
            </TableBody>
          </Table>
        </TableContainer>
          {/* Below the table's scroll area, so it stays centred on a phone. */}
          {tsTotal > TS_PAGE_SIZE && (
            <TablePagination
              component="div"
              count={tsTotal}
              page={tsPage}
              onPageChange={(_, page) => setTsPage(page)}
              rowsPerPage={TS_PAGE_SIZE}
              rowsPerPageOptions={[TS_PAGE_SIZE]}
            />
          )}
        </Paper>
      )}

      {/* Manual add/edit dialog */}
      <Dialog open={dlg.open} onClose={() => setDlg({ open: false })} fullWidth maxWidth="sm">
        <DialogTitle>{dlg.item ? 'Edit Timesheet Entry' : 'Add Manual Timesheet Entry'}</DialogTitle>
        <DialogContent sx={{ display: 'flex', flexDirection: 'column', gap: 2, pt: '16px !important' }}>
          {!dlg.item && (
            <TextField label="Employee ID" size="small" type="number" value={form.user_id ?? ''}
              onChange={e => setForm((p: any) => ({ ...p, user_id: Number(e.target.value) }))} />
          )}
          <TextField label="Work Date" size="small" type="date" value={form.work_date ?? ''} InputLabelProps={{ shrink: true }}
            onChange={e => setForm((p: any) => ({ ...p, work_date: e.target.value }))} />
          <TextField label="Hours Worked" size="small" type="number" value={form.hours ?? ''}
            onChange={e => setForm((p: any) => ({ ...p, hours: Number(e.target.value), hours_worked: Number(e.target.value) }))} />
          <FormControl size="small" fullWidth>
            <InputLabel>Day Status</InputLabel>
            <Select label="Day Status" value={form.day_status ?? ''} onChange={e => setForm((p: any) => ({ ...p, day_status: e.target.value }))}>
              {Object.entries(DAY_STATUS_META).map(([k, v]) => <MenuItem key={k} value={k}>{v.label}</MenuItem>)}
            </Select>
          </FormControl>
          <TextField label="Project" size="small" value={form.project ?? ''}
            onChange={e => setForm((p: any) => ({ ...p, project: e.target.value }))} />
          <TextField label="Description" size="small" multiline rows={2} value={form.description ?? ''}
            onChange={e => setForm((p: any) => ({ ...p, description: e.target.value }))} />
          <FormControl size="small" fullWidth>
            <InputLabel>Review Status</InputLabel>
            <Select label="Review Status" value={form.status ?? 'draft'} onChange={e => setForm((p: any) => ({ ...p, status: e.target.value }))}>
              {['draft','submitted','approved','rejected'].map(s => <MenuItem key={s} value={s}>{s}</MenuItem>)}
            </Select>
          </FormControl>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setDlg({ open: false })}>Cancel</Button>
          <Button variant="contained" onClick={() => mut.mutate(form)} disabled={mut.isPending}>Save</Button>
        </DialogActions>
      </Dialog>

      {/* Generate from Attendance dialog */}
      <Dialog open={genDlg} onClose={() => setGenDlg(false)} maxWidth="xs" fullWidth>
        <DialogTitle>Generate Timesheets from Attendance</DialogTitle>
        <DialogContent sx={{ display: 'flex', flexDirection: 'column', gap: 2, pt: '16px !important' }}>
          <Typography variant="body2" color="text.secondary">
            Reads each employee's clock-in / clock-out events and creates timesheet entries.<br />
            Rules: ≥9h = Full Day · &gt;4h = Early Leave (full pay, flagged) · ≤4h = Half Day · No punch = Absent
          </Typography>
          <FormControl size="small" fullWidth>
            <InputLabel>Month</InputLabel>
            <Select label="Month" value={genMonth} onChange={e => setGenMonth(Number(e.target.value))}>
              {MONTHS.map((m, i) => <MenuItem key={i} value={i+1}>{m}</MenuItem>)}
            </Select>
          </FormControl>
          <FormControl size="small" fullWidth>
            <InputLabel>Year</InputLabel>
            <Select label="Year" value={genYear} onChange={e => setGenYear(Number(e.target.value))}>
              {[now.getFullYear()-1, now.getFullYear(), now.getFullYear()+1].map(y => <MenuItem key={y} value={y}>{y}</MenuItem>)}
            </Select>
          </FormControl>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setGenDlg(false)}>Cancel</Button>
          <Button variant="contained" onClick={() => genMut.mutate()} disabled={genMut.isPending}>
            {genMut.isPending ? 'Generating…' : 'Generate'}
          </Button>
        </DialogActions>
      </Dialog>
    </Box>
  )
}

function TimesheetsSection() {
  const [tab, setTab] = useState(0)
  return (
    <Box>
      <Typography variant="h6" fontWeight={700} gutterBottom>Timesheets</Typography>
      <Tabs value={tab} onChange={(_, v) => setTab(v)} sx={{ mb: 2 }}>
        <Tab label="Attendance Records" />
        <Tab label="Employee Submissions" />
      </Tabs>
      {tab === 0 && <AttendanceTimesheetsTab />}
      {tab === 1 && <EmployeeSubmissionsTab />}
    </Box>
  )
}

// ══════════════════════════════════════════════════════════════════════════════
// RECRUITMENT
// ══════════════════════════════════════════════════════════════════════════════

function JobOpeningsTab() {
  const qc = useQueryClient()
  const { data } = useQuery({ queryKey: ['hr-job-openings'], queryFn: () => fetchJobOpenings({ limit: HR_LIST_LIMIT }) })
  const list: any[] = (data as any)?.items ?? (Array.isArray(data) ? data : [])
  const paged = usePagedRows(list)
  const [dlg, setDlg] = useState<{ open: boolean; item?: any }>({ open: false })
  const FIELDS: FieldDef[] = [
    { key: 'title', label: 'Job Title', required: true }, { key: 'department', label: 'Department' }, { key: 'location', label: 'Location' },
    { key: 'status', label: 'Status', type: 'select', options: ['open','closed','on_hold','filled'] },
    { key: 'description', label: 'Description', type: 'textarea' },
    { key: 'closes_at', label: 'Closing Date', type: 'date' },
  ]
  const mut = useMutation({ mutationFn: (d: any) => dlg.item ? updateJobOpening(dlg.item.id, d) : createJobOpening(d), onSuccess: () => { qc.invalidateQueries({ queryKey: ['hr-job-openings'] }); toast.success('Saved') } })
  const del = useMutation({ onError: showError, mutationFn: deleteJobOpening, onSuccess: () => { qc.invalidateQueries({ queryKey: ['hr-job-openings'] }); toast.success('Deleted') } })
  return (
    <Box>
      <Box sx={{ display: 'flex', justifyContent: 'flex-end', mb: 1 }}>
        <Button startIcon={<AddIcon />} variant="contained" size="small" onClick={() => setDlg({ open: true })}>Add Opening</Button>
      </Box>
      <TableContainer component={Paper}><Table size="small">
        <TableHead><TableRow>{['Title','Department','Location','Status','Closing',''].map(h => <Th key={h}>{h}</Th>)}</TableRow></TableHead>
        <TableBody>{paged.pageRows.map((o: any) => (
          <TableRow key={o.id} hover>
            <TableCell>{o.title}</TableCell><TableCell>{o.department ?? '—'}</TableCell><TableCell>{o.location ?? '—'}</TableCell>
            <TableCell><Chip size="small" label={o.status} color={o.status === 'open' ? 'success' : 'default'} /></TableCell>
            <TableCell>{fmt(o.closes_at)}</TableCell>
            <TableCell sx={{ whiteSpace: 'nowrap' }}><CrudEditBtn onEdit={() => setDlg({ open: true, item: o })} /><CrudDeleteBtn onDelete={() => del.mutate(o.id)} /></TableCell>
          </TableRow>
        ))}</TableBody>
      </Table></TableContainer>
      {paged.pager}
      <SimpleDialog open={dlg.open} title={dlg.item ? 'Edit Opening' : 'Add Opening'} fields={FIELDS} initial={dlg.item ?? {}} onClose={() => setDlg({ open: false })} onSave={d => mut.mutateAsync(d)} />
    </Box>
  )
}

function CandidatesTab() {
  const qc = useQueryClient()
  const { data } = useQuery({ queryKey: ['hr-candidates'], queryFn: () => fetchCandidates({ limit: HR_LIST_LIMIT }) })
  const { data: openingsData } = useQuery({ queryKey: ['hr-job-openings'], queryFn: () => fetchJobOpenings({ limit: HR_LIST_LIMIT }) })
  const openings: any[] = (openingsData as any)?.items ?? (Array.isArray(openingsData) ? openingsData : [])
  const openingTitle = (id: number) => openings.find((o: any) => o.id === id)?.title ?? '—'
  const list: any[] = (data as any)?.items ?? (Array.isArray(data) ? data : [])
  const paged = usePagedRows(list)
  const [dlg, setDlg] = useState<{ open: boolean; item?: any }>({ open: false })
  const FIELDS: FieldDef[] = [
    { key: 'job_opening_id', label: 'Job opening', type: 'select', required: true, options: openings.map((o: any) => ({ value: o.id, label: o.title })) },
    { key: 'first_name', label: 'First Name', required: true }, { key: 'last_name', label: 'Last Name', required: true },
    { key: 'email', label: 'Email', required: true }, { key: 'phone', label: 'Phone' },
    { key: 'status', label: 'Status', type: 'select', options: ['applied','screening','interview','offered','hired','rejected'] },
    { key: 'notes', label: 'Notes', type: 'textarea' },
  ]
  const mut = useMutation({ mutationFn: (d: any) => dlg.item ? updateCandidate(dlg.item.id, d) : createCandidate(d), onSuccess: () => { qc.invalidateQueries({ queryKey: ['hr-candidates'] }); toast.success('Saved') } })
  const del = useMutation({ onError: showError, mutationFn: deleteCandidate, onSuccess: () => { qc.invalidateQueries({ queryKey: ['hr-candidates'] }); toast.success('Deleted') } })
  const sColor = (s: string) => s === 'hired' ? 'success' : s === 'rejected' ? 'error' : 'default'
  return (
    <Box>
      <Box sx={{ display: 'flex', justifyContent: 'flex-end', mb: 1 }}><Button startIcon={<AddIcon />} variant="contained" size="small" onClick={() => setDlg({ open: true })}>Add Candidate</Button></Box>
      <TableContainer component={Paper}><Table size="small">
        <TableHead><TableRow>{['Name','Job opening','Email','Phone','Status',''].map(h => <Th key={h}>{h}</Th>)}</TableRow></TableHead>
        <TableBody>{paged.pageRows.map((c: any) => (
          <TableRow key={c.id} hover>
            <TableCell>{c.first_name} {c.last_name}</TableCell><TableCell>{openingTitle(c.job_opening_id)}</TableCell><TableCell>{c.email}</TableCell><TableCell>{formatUSPhone(c.phone) || '—'}</TableCell>
            <TableCell><Chip size="small" label={c.status} color={sColor(c.status) as any} /></TableCell>
            <TableCell sx={{ whiteSpace: 'nowrap' }}><CrudEditBtn onEdit={() => setDlg({ open: true, item: c })} /><CrudDeleteBtn onDelete={() => del.mutate(c.id)} /></TableCell>
          </TableRow>
        ))}</TableBody>
      </Table></TableContainer>
      {paged.pager}
      <SimpleDialog open={dlg.open} title={dlg.item ? 'Edit Candidate' : 'Add Candidate'} fields={FIELDS} initial={dlg.item ?? {}} onClose={() => setDlg({ open: false })} onSave={d => mut.mutateAsync(d)} />
    </Box>
  )
}

function RecruitmentSection() {
  const [tab, setTab] = useState(0)
  return (
    <Box>
      <Typography variant="h6" fontWeight={700} gutterBottom>Recruitment</Typography>
      <Tabs value={tab} onChange={(_, v) => setTab(v)} sx={{ mb: 2 }}>
        <Tab label="Job Openings" /><Tab label="Candidates" />
      </Tabs>
      {tab === 0 && <JobOpeningsTab />}
      {tab === 1 && <CandidatesTab />}
    </Box>
  )
}

// ══════════════════════════════════════════════════════════════════════════════
// LIFECYCLE
// ══════════════════════════════════════════════════════════════════════════════

function mkLifecycleTab(
  label: string, queryKey: string, fetcher: (params?: Record<string, any>) => Promise<any>,
  creator: (d: any) => Promise<any>, updater: (id: number, d: any) => Promise<any>,
  deleter: (id: number) => Promise<any>, fields: FieldDef[],
  columns: { key: string; label: string; render?: (row: any) => React.ReactNode }[]
) {
  return function Tab() {
    const qc = useQueryClient()
    const { data } = useQuery({ queryKey: [queryKey], queryFn: () => fetcher({ limit: HR_LIST_LIMIT }) })
    const list: any[] = (data as any)?.items ?? (Array.isArray(data) ? data : [])
    const paged = usePagedRows(list)
    const [dlg, setDlg] = useState<{ open: boolean; item?: any }>({ open: false })
    const mut = useMutation({ mutationFn: (d: any) => dlg.item ? updater(dlg.item.id, d) : creator(d), onSuccess: () => { qc.invalidateQueries({ queryKey: [queryKey] }); toast.success('Saved') } })
    const del = useMutation({ onError: showError, mutationFn: deleter, onSuccess: () => { qc.invalidateQueries({ queryKey: [queryKey] }); toast.success('Deleted') } })
    return (
      <Box>
        <Box sx={{ display: 'flex', justifyContent: 'flex-end', mb: 1 }}><Button startIcon={<AddIcon />} variant="contained" size="small" onClick={() => setDlg({ open: true })}>Add {label}</Button></Box>
        <TableContainer component={Paper}><Table size="small">
          <TableHead><TableRow>{[...columns.map(c => c.label), ''].map(h => <Th key={h}>{h}</Th>)}</TableRow></TableHead>
          <TableBody>{paged.pageRows.map((row: any) => (
            <TableRow key={row.id} hover>
              {columns.map(c => <TableCell key={c.key}>{c.render ? c.render(row) : (row[c.key] ?? '—')}</TableCell>)}
              <TableCell sx={{ whiteSpace: 'nowrap' }}><CrudEditBtn onEdit={() => setDlg({ open: true, item: row })} /><CrudDeleteBtn onDelete={() => del.mutate(row.id)} /></TableCell>
            </TableRow>
          ))}</TableBody>
        </Table></TableContainer>
        {paged.pager}
        <SimpleDialog open={dlg.open} title={dlg.item ? `Edit ${label}` : `Add ${label}`} fields={fields} initial={dlg.item ?? {}} onClose={() => setDlg({ open: false })} onSave={d => mut.mutateAsync(d)} />
      </Box>
    )
  }
}

const AwardsTab = mkLifecycleTab('Award', 'hr-awards', () => fetchAwards(), createAward, updateAward, deleteAward,
  [{ key: 'user_id', label: 'Employee', type: 'employee', required: true }, { key: 'title', label: 'Award Name', required: true }, { key: 'award_date', label: 'Award Date', type: 'date', required: true }, { key: 'description', label: 'Description', type: 'textarea' }],
  [{ key: 'emp', label: 'Employee', render: (r) => r.user?.full_name ?? r.user?.email ?? r.user_id }, { key: 'title', label: 'Award' }, { key: 'award_date', label: 'Date', render: (r) => fmt(r.award_date) }]
)

const PromotionsTab = mkLifecycleTab('Promotion', 'hr-promotions', () => fetchPromotions(), createPromotion, updatePromotion, deletePromotion,
  [{ key: 'user_id', label: 'Employee', type: 'employee', required: true }, { key: 'previous_title', label: 'Previous Title' }, { key: 'new_title', label: 'New Title', required: true }, { key: 'effective_date', label: 'Effective Date', type: 'date', required: true }],
  [{ key: 'emp', label: 'Employee', render: (r) => r.user?.full_name ?? r.user?.email ?? r.user_id }, { key: 'previous_title', label: 'From' }, { key: 'new_title', label: 'To' }, { key: 'effective_date', label: 'Effective', render: (r) => fmt(r.effective_date) }]
)

const ResignationsTab = mkLifecycleTab('Resignation', 'hr-resignations', () => fetchResignations(), createResignation, updateResignation, deleteResignation,
  [{ key: 'user_id', label: 'Employee', type: 'employee', required: true }, { key: 'last_working_day', label: 'Last Working Day', type: 'date' }, { key: 'reason', label: 'Reason', type: 'textarea' }, { key: 'status', label: 'Status', type: 'select', options: ['submitted','accepted','rejected','withdrawn'] }],
  [{ key: 'emp', label: 'Employee', render: (r) => r.user?.full_name ?? r.user?.email ?? r.user_id }, { key: 'submitted_at', label: 'Submitted', render: (r) => fmt(r.submitted_at) }, { key: 'last_working_day', label: 'Last Day', render: (r) => fmt(r.last_working_day) }, { key: 'status', label: 'Status', render: (r) => <Chip size="small" label={r.status} /> }]
)

const TerminationsTab = mkLifecycleTab('Termination', 'hr-terminations', () => fetchTerminations(), createTermination, updateTermination, deleteTermination,
  [{ key: 'user_id', label: 'Employee', type: 'employee', required: true }, { key: 'termination_date', label: 'Date', type: 'date', required: true }, { key: 'termination_type', label: 'Type', type: 'select', options: ['voluntary','involuntary','retirement','redundancy'] }, { key: 'reason', label: 'Reason', type: 'textarea' }],
  [{ key: 'emp', label: 'Employee', render: (r) => r.user?.full_name ?? r.user?.email ?? r.user_id }, { key: 'termination_date', label: 'Date', render: (r) => fmt(r.termination_date) }, { key: 'termination_type', label: 'Type', render: (r) => <Chip size="small" label={r.termination_type} /> }]
)

function LifecycleSection() {
  const [tab, setTab] = useState(0)
  return (
    <Box>
      <Typography variant="h6" fontWeight={700} gutterBottom>Employee Lifecycle</Typography>
      <Tabs value={tab} onChange={(_, v) => setTab(v)} sx={{ mb: 2 }}>
        <Tab label="Awards" /><Tab label="Promotions" /><Tab label="Resignations" /><Tab label="Terminations" />
      </Tabs>
      {tab === 0 && <AwardsTab />}
      {tab === 1 && <PromotionsTab />}
      {tab === 2 && <ResignationsTab />}
      {tab === 3 && <TerminationsTab />}
    </Box>
  )
}

// ══════════════════════════════════════════════════════════════════════════════
// PAYROLL
// ══════════════════════════════════════════════════════════════════════════════

function PayrollSection() {
  const qc = useQueryClient()
  const { data: runsData } = useQuery({ queryKey: ['hr-payroll-runs'], queryFn: () => fetchPayrollRuns({ limit: HR_LIST_LIMIT }) })
  const [runDlg, setRunDlg] = useState<{ open: boolean; item?: any }>({ open: false })
  const [runForm, setRunForm] = useState<any>({})
  const [slipRun, setSlipRun] = useState<any>(null)

  const runs: any[] = (runsData as any)?.items ?? (Array.isArray(runsData) ? runsData : [])
  const runsPaged = usePagedRows(runs)

  const runMut = useMutation({ onError: showError, mutationFn: (d: any) => runDlg.item?.id ? updatePayrollRun(runDlg.item.id, d) : createPayrollRun(d), onSuccess: () => { qc.invalidateQueries({ queryKey: ['hr-payroll-runs'] }); toast.success('Saved'); setRunDlg({ open: false }) } })
  const openRun = (item?: any) => { setRunForm(item ? { period_start: item.period_start, period_end: item.period_end, notes: item.notes ?? '' } : { period_start: '', period_end: '', notes: '' }); setRunDlg({ open: true, item }) }
  const saveRun = () => {
    if (!runForm.period_start || !runForm.period_end) return toast.error('Choose the period start and end')
    if (runForm.period_end < runForm.period_start) return toast.error('The period ends before it starts')
    runMut.mutate({ period_start: runForm.period_start, period_end: runForm.period_end, notes: runForm.notes || null })
  }
  const processMut = useMutation({
    mutationFn: processPayrollRun,
    onSuccess: (updated: any) => {
      qc.invalidateQueries({ queryKey: ['hr-payroll-runs'] })
      setSlipRun(updated)
      toast.success(`Payroll processed — ${updated.payslips?.length ?? 0} payslips generated`)
    },
    onError: (e: any) => toast.error(e?.response?.data?.detail ?? 'Processing failed'),
  })

  const sColor = (s: string) => s === 'paid' ? 'success' : s === 'approved' ? 'info' : s === 'processed' ? 'warning' : 'default'

  return (
    <Box>
      <Typography variant="h6" fontWeight={700} gutterBottom>Payroll</Typography>

      <Box sx={{ display: 'flex', justifyContent: 'flex-end', mb: 2 }}>
        <Button startIcon={<AddIcon />} variant="contained" size="small" onClick={() => openRun()}>New Payroll Run</Button>
      </Box>

      <TableContainer component={Paper}>
        <Table size="small">
          <TableHead><TableRow>
            {['Period', 'Employees', 'Total Gross', 'Deductions', 'Tax', 'Total Net', 'Status', 'Run Date', ''].map(h => <Th key={h}>{h}</Th>)}
          </TableRow></TableHead>
          <TableBody>
            {runs.length === 0
              ? <TableRow><TableCell colSpan={9} align="center" sx={{ py: 4, color: 'text.secondary' }}>No payroll runs yet. Create one and process it to generate payslips.</TableCell></TableRow>
              : runsPaged.pageRows.map((r: any) => {
                const totalDeductions = (r.payslips ?? []).reduce((s: number, p: any) => s + Number(p.deductions ?? 0), 0)
                return (
                  <TableRow key={r.id} hover>
                    <TableCell>
                      <Typography variant="body2" fontWeight={600}>{fmt(r.period_start)} – {fmt(r.period_end)}</Typography>
                    </TableCell>
                    <TableCell>{r.payslips?.length ?? 0}</TableCell>
                    <TableCell sx={{ fontWeight: 700 }}>{Number(r.total_gross ?? 0).toLocaleString(undefined, { minimumFractionDigits: 2 })}</TableCell>
                    <TableCell sx={{ color: 'error.main' }}>{totalDeductions > 0 ? `−${totalDeductions.toLocaleString(undefined, { minimumFractionDigits: 2 })}` : '—'}</TableCell>
                    <TableCell sx={{ color: 'warning.main' }}>{Number(r.total_tax ?? 0) > 0 ? `−${Number(r.total_tax).toLocaleString(undefined, { minimumFractionDigits: 2 })}` : '—'}</TableCell>
                    <TableCell sx={{ fontWeight: 700, color: 'success.main' }}>{Number(r.total_net ?? 0).toLocaleString(undefined, { minimumFractionDigits: 2 })}</TableCell>
                    <TableCell><Chip size="small" label={r.status} color={sColor(r.status) as any} /></TableCell>
                    <TableCell><Typography variant="caption">{r.run_date ? new Date(r.run_date).toLocaleDateString() : '—'}</Typography></TableCell>
                    <TableCell sx={{ whiteSpace: 'nowrap' }}>
                      {r.status === 'draft' && (
                        <Tooltip title="Process payroll — sums attendance timesheets for this period">
                          <Button size="small" variant="contained" sx={{ mr: 0.5, fontSize: 11 }}
                            disabled={processMut.isPending}
                            onClick={() => processMut.mutate(r.id)}>
                            Process
                          </Button>
                        </Tooltip>
                      )}
                      {(r.payslips?.length ?? 0) > 0 && (
                        <Tooltip title="View payslips">
                          <Button size="small" variant="outlined" sx={{ fontSize: 11 }} onClick={() => setSlipRun(r)}>
                            Payslips
                          </Button>
                        </Tooltip>
                      )}
                    </TableCell>
                  </TableRow>
                )
              })}
          </TableBody>
        </Table>
      </TableContainer>
      {runsPaged.pager}

      {/* New Run Dialog */}
      <Dialog open={runDlg.open} onClose={() => setRunDlg({ open: false })} maxWidth="xs" fullWidth>
        <DialogTitle>{runDlg.item ? 'Edit Payroll Run' : 'New Payroll Run'}</DialogTitle>
        <DialogContent sx={{ display: 'flex', flexDirection: 'column', gap: 2, pt: '16px !important' }}>
          <TextField label="Period Start" type="date" size="small" required InputLabelProps={{ shrink: true }}
            value={runForm.period_start ?? ''} onChange={e => setRunForm((p: any) => ({ ...p, period_start: e.target.value }))} />
          <TextField label="Period End" type="date" size="small" required InputLabelProps={{ shrink: true }}
            value={runForm.period_end ?? ''} onChange={e => setRunForm((p: any) => ({ ...p, period_end: e.target.value }))} />
          <TextField label="Notes" size="small" multiline rows={2}
            value={runForm.notes ?? ''} onChange={e => setRunForm((p: any) => ({ ...p, notes: e.target.value }))} />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setRunDlg({ open: false })}>Cancel</Button>
          <Button variant="contained" onClick={saveRun} disabled={runMut.isPending}>Save</Button>
        </DialogActions>
      </Dialog>

      {/* Payslips Dialog */}
      <Dialog open={!!slipRun} onClose={() => setSlipRun(null)} maxWidth="md" fullWidth>
        <DialogTitle>
          Payslips — {slipRun ? `${fmt(slipRun.period_start)} to ${fmt(slipRun.period_end)}` : ''}
          <Chip size="small" label={slipRun?.status} color={sColor(slipRun?.status ?? '')} sx={{ ml: 1 }} />
        </DialogTitle>
        <DialogContent sx={{ p: 0 }}>
          <TableContainer>
            <Table size="small">
              <TableHead><TableRow>
                {['Employee', 'Hours', 'Overtime', 'Mileage', 'Gross Pay', 'Deductions', 'Tax', 'Net Pay', ''].map(h => <Th key={h}>{h}</Th>)}
              </TableRow></TableHead>
              <TableBody>
                {(slipRun?.payslips ?? []).map((p: any) => (
                  <TableRow key={p.id} hover>
                    <TableCell>
                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                        <Avatar sx={{ width: 26, height: 26, fontSize: 11, background: '#6550BD' }}>
                          {(p.user?.full_name ?? p.user?.email ?? '?')[0]?.toUpperCase()}
                        </Avatar>
                        <Typography variant="body2">{p.user?.full_name ?? p.user?.email}</Typography>
                      </Box>
                    </TableCell>
                    <TableCell>{Number(p.work_hours ?? 0).toFixed(1)}h</TableCell>
                    <TableCell sx={{ whiteSpace: 'nowrap' }}>
                      {Number(p.overtime_hours) > 0 ? (
                        <Tooltip title={p.overtime_in_gross ? 'Included in gross pay' : Number(p.overtime_pay) > 0 ? 'Paid separately: not in gross pay, which is in another currency' : 'No overtime rate: not paid'}>
                          <Box>
                            <Typography variant="body2" fontWeight={600}>{Number(p.overtime_hours).toFixed(2)}h{Number(p.overtime_pay) > 0 ? ` · ${moneyIn(p.overtime_pay, p.overtime_currency)}` : ''}</Typography>
                            {Number(p.overtime_pay) > 0 && !p.overtime_in_gross && <Typography variant="caption" color="warning.main">Not in gross pay</Typography>}
                          </Box>
                        </Tooltip>
                      ) : <Typography variant="caption" color="text.disabled">—</Typography>}
                    </TableCell>
                    <TableCell sx={{ whiteSpace: 'nowrap' }} data-payslip-mileage>
                      {Number(p.mileage_miles) > 0 ? (
                        <Box>
                          <Typography variant="body2" fontWeight={600}>
                            {Number(p.mileage_miles).toLocaleString(undefined, { maximumFractionDigits: 1 })} mi
                            {Number(p.mileage_pay) > 0 ? ` · ${Number(p.mileage_pay).toLocaleString(undefined, { minimumFractionDigits: 2 })}` : ''}
                          </Typography>
                          <Typography variant="caption" color="text.secondary">
                            {Number(p.mileage_pay) > 0 ? (p.mileage_taxed ? 'Taxed, in gross pay' : 'Untaxed, added to net pay') : 'No per-mile rate: not paid'}
                          </Typography>
                        </Box>
                      ) : <Typography variant="caption" color="text.disabled">—</Typography>}
                    </TableCell>
                    <TableCell sx={{ fontWeight: 700 }}>{Number(p.gross_pay ?? 0).toLocaleString(undefined, { minimumFractionDigits: 2 })}</TableCell>
                    <TableCell sx={{ color: Number(p.deductions) > 0 ? 'error.main' : 'text.secondary' }}>
                      {Number(p.deductions ?? 0) > 0 ? `−${Number(p.deductions).toLocaleString(undefined, { minimumFractionDigits: 2 })}` : '—'}
                    </TableCell>
                    <TableCell>
                      {Number(p.tax_amount ?? 0) > 0
                        ? <Tooltip title={p.notes ?? ''}>
                            <Typography variant="body2" color="warning.main" sx={{ fontWeight: 600, cursor: p.notes ? 'help' : 'default' }}>
                              −{Number(p.tax_amount).toLocaleString(undefined, { minimumFractionDigits: 2 })}
                            </Typography>
                          </Tooltip>
                        : <Typography variant="caption" color="text.disabled">—</Typography>}
                    </TableCell>
                    <TableCell sx={{ fontWeight: 600, color: 'success.main' }}>
                      {Number(p.net_pay ?? 0).toLocaleString(undefined, { minimumFractionDigits: 2 })}
                    </TableCell>
                    <TableCell />
                  </TableRow>
                ))}
                {(slipRun?.payslips?.length ?? 0) > 0 && (() => {
                  const totalDed = (slipRun.payslips ?? []).reduce((s: number, p: any) => s + Number(p.deductions ?? 0), 0)
                  const totalHrs = (slipRun.payslips ?? []).reduce((s: number, p: any) => s + Number(p.work_hours ?? 0), 0)
                  return (
                    <TableRow sx={{ bgcolor: 'rgba(101,80,189,0.07)' }}>
                      <TableCell><Typography fontWeight={600}>Total</Typography></TableCell>
                      <TableCell><Typography fontWeight={700}>{totalHrs.toFixed(1)}h</Typography></TableCell>
                      <TableCell />
                      <TableCell />
                      <TableCell><Typography fontWeight={700}>{Number(slipRun.total_gross ?? 0).toLocaleString(undefined, { minimumFractionDigits: 2 })}</Typography></TableCell>
                      <TableCell><Typography fontWeight={700} color="error.main">{totalDed > 0 ? `−${totalDed.toLocaleString(undefined, { minimumFractionDigits: 2 })}` : '—'}</Typography></TableCell>
                      <TableCell><Typography fontWeight={700} color="warning.main">{Number(slipRun.total_tax ?? 0) > 0 ? `−${Number(slipRun.total_tax).toLocaleString(undefined, { minimumFractionDigits: 2 })}` : '—'}</Typography></TableCell>
                      <TableCell><Typography fontWeight={600} color="success.main">{Number(slipRun.total_net ?? 0).toLocaleString(undefined, { minimumFractionDigits: 2 })}</Typography></TableCell>
                      <TableCell />
                    </TableRow>
                  )
                })()}
              </TableBody>
            </Table>
          </TableContainer>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setSlipRun(null)}>Close</Button>
        </DialogActions>
      </Dialog>
    </Box>
  )
}

// ══════════════════════════════════════════════════════════════════════════════
// MEETINGS
// ══════════════════════════════════════════════════════════════════════════════

function MeetingsSection() {
  const qc = useQueryClient()
  const { data } = useQuery({ queryKey: ['hr-meetings'], queryFn: () => fetchMeetings({ limit: HR_LIST_LIMIT }) })
  const list: any[] = (data as any)?.items ?? (Array.isArray(data) ? data : [])
  const paged = usePagedRows(list)
  const [dlg, setDlg] = useState<{ open: boolean; item?: any }>({ open: false })
  const [minDlg, setMinDlg] = useState<{ open: boolean; meeting?: any }>({ open: false })
  const [minText, setMinText] = useState('')
  const mut = useMutation({ mutationFn: (d: any) => dlg.item ? updateMeeting(dlg.item.id, d) : createMeeting(d), onSuccess: () => { qc.invalidateQueries({ queryKey: ['hr-meetings'] }); toast.success('Saved') } })
  const del = useMutation({ onError: showError, mutationFn: deleteMeeting, onSuccess: () => { qc.invalidateQueries({ queryKey: ['hr-meetings'] }); toast.success('Deleted') } })
  const minMut = useMutation({ onError: showError, mutationFn: ({ id, content }: any) => upsertMeetingMinutes(id, { content }), onSuccess: () => { qc.invalidateQueries({ queryKey: ['hr-meetings'] }); toast.success('Minutes saved'); setMinDlg({ open: false }) } })
  const sColor = (s: string) => s === 'completed' ? 'success' : s === 'cancelled' ? 'error' : 'default'
  return (
    <Box>
      <Box sx={{ display: 'flex', justifyContent: 'space-between', mb: 2 }}>
        <Typography variant="h6" fontWeight={700}>Meetings</Typography>
        <Button startIcon={<AddIcon />} variant="contained" size="small" onClick={() => setDlg({ open: true })}>Schedule Meeting</Button>
      </Box>
      <TableContainer component={Paper}><Table size="small">
        <TableHead><TableRow>{['Title','Scheduled','Location','Status','Minutes',''].map(h => <Th key={h}>{h}</Th>)}</TableRow></TableHead>
        <TableBody>{paged.pageRows.map((m: any) => (
          <TableRow key={m.id} hover>
            <TableCell>{m.title}</TableCell>
            <TableCell>{fmt(m.scheduled_at)}</TableCell>
            <TableCell>{m.location ?? '—'}</TableCell>
            <TableCell><Chip size="small" label={m.status} color={sColor(m.status) as any} /></TableCell>
            <TableCell><Button size="small" variant="outlined" onClick={() => { setMinText(m.minutes?.content ?? ''); setMinDlg({ open: true, meeting: m }) }}>{m.minutes ? 'View/Edit' : 'Add'}</Button></TableCell>
            <TableCell sx={{ whiteSpace: 'nowrap' }}><CrudEditBtn onEdit={() => setDlg({ open: true, item: m })} /><CrudDeleteBtn onDelete={() => del.mutate(m.id)} /></TableCell>
          </TableRow>
        ))}</TableBody>
      </Table></TableContainer>
      {paged.pager}
      <SimpleDialog open={dlg.open} title={dlg.item ? 'Edit Meeting' : 'Schedule Meeting'}
        fields={[{ key: 'title', label: 'Title', required: true }, { key: 'scheduled_at', label: 'Date and time', type: 'datetime', required: true }, { key: 'location', label: 'Location' }, { key: 'status', label: 'Status', type: 'select', options: ['scheduled','in_progress','completed','cancelled'] }, { key: 'description', label: 'Description', type: 'textarea' }]}
        initial={dlg.item ?? {}} onClose={() => setDlg({ open: false })} onSave={d => mut.mutateAsync(d)} />
      <Dialog open={minDlg.open} onClose={() => setMinDlg({ open: false })} fullWidth maxWidth="md">
        <DialogTitle>Meeting Minutes — {minDlg.meeting?.title}</DialogTitle>
        <DialogContent sx={{ pt: '16px !important' }}>
          <TextField multiline rows={12} fullWidth value={minText} onChange={e => setMinText(e.target.value)} placeholder="Enter meeting minutes…" />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setMinDlg({ open: false })}>Cancel</Button>
          <Button variant="contained" onClick={() => minMut.mutate({ id: minDlg.meeting.id, content: minText })}>Save Minutes</Button>
        </DialogActions>
      </Dialog>
    </Box>
  )
}

// ══════════════════════════════════════════════════════════════════════════════
// DOCUMENTS (abbreviated but complete)
// ══════════════════════════════════════════════════════════════════════════════

const DOC_STATUS_META: Record<string, { label: string; color: 'default' | 'success' | 'error' | 'warning' | 'primary' }> = {
  draft:     { label: 'Draft',     color: 'default'  },
  published: { label: 'Published', color: 'success'  },
  expired:   { label: 'Expired',   color: 'error'    },
}

function DocumentsSection() {
  const qc = useQueryClient()
  const [tab, setTab] = useState(0)
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const fileInputRef = useRef<HTMLInputElement>(null)
  const [uploadTargetId, setUploadTargetId] = useState<number | null>(null)

  const docsParams: Record<string, any> = {}
  if (statusFilter) docsParams.status = statusFilter
  if (search) docsParams.search = search

  const { data: docsData } = useQuery({ queryKey: ['hr-employee-documents', docsParams], queryFn: () => fetchEmployeeDocuments({ ...docsParams, limit: HR_LIST_LIMIT }), staleTime: 0 })
  const { data: contractsData } = useQuery({ queryKey: ['hr-employee-contracts'], queryFn: () => fetchEmployeeContracts({ limit: HR_LIST_LIMIT }) })
  const { data: acksData } = useQuery({ queryKey: ['hr-acknowledgments'], queryFn: () => fetchAcknowledgments() })
  const { data: catsData = [] } = useQuery({ queryKey: ['hr-doc-categories'], queryFn: fetchDocumentCategories })
  const { data: ctypesData = [] } = useQuery({ queryKey: ['hr-contract-types'], queryFn: fetchContractTypes })
  const { data: empData } = useQuery({
    queryKey: ['hr-employees', 'list', EMPLOYEE_PICKER_LIMIT],
    queryFn: () => fetchHREmployees({ limit: EMPLOYEE_PICKER_LIMIT }),
  })

  const docs: any[] = (docsData as any)?.items ?? []
  const docsPaged = usePagedRows(docs, JSON.stringify(docsParams))
  const kpi: any = (docsData as any)?.kpi ?? { total: 0, published: 0, expiring_soon: 0, needs_acknowledgment: 0 }
  const contracts: any[] = (contractsData as any)?.items ?? (Array.isArray(contractsData) ? contractsData : [])
  const contractsPaged = usePagedRows(contracts)
  const acks: any[] = (acksData as any)?.items ?? (Array.isArray(acksData) ? acksData : [])
  const acksPaged = usePagedRows(acks)
  const cats: any[] = Array.isArray(catsData) ? catsData : []
  const ctypes: any[] = Array.isArray(ctypesData) ? ctypesData : []
  const employees: any[] = (empData as any)?.items ?? (Array.isArray(empData) ? empData : [])

  const [docDlg, setDocDlg] = useState<{ open: boolean; item?: any }>({ open: false })
  const [viewDlg, setViewDlg] = useState<{ open: boolean; item?: any }>({ open: false })
  const [ctrDlg, setCtrDlg] = useState<{ open: boolean; item?: any }>({ open: false })
  const [ackDlg, setAckDlg] = useState(false)
  const [catName, setCatName] = useState(''); const [catDlg, setCatDlg] = useState(false)
  const [ctName, setCtName] = useState(''); const [ctDlg, setCtDlg] = useState(false)

  const [docForm, setDocForm] = useState<any>({})

  const invalidateDocs = () => qc.invalidateQueries({ queryKey: ['hr-employee-documents'] })

  const docMut = useMutation({ onError: showError,
    mutationFn: (d: any) => docDlg.item ? updateEmployeeDocument(docDlg.item.id, d) : createEmployeeDocument(d),
    onSuccess: () => { invalidateDocs(); setDocDlg({ open: false }); toast.success('Saved') }
  })
  const docDel = useMutation({ onError: showError, mutationFn: deleteEmployeeDocument, onSuccess: () => { invalidateDocs(); toast.success('Deleted') } })
  const uploadMut = useMutation({
    mutationFn: ({ id, file }: { id: number; file: File }) => uploadEmployeeDocumentFile(id, file),
    onSuccess: () => { invalidateDocs(); toast.success('File uploaded') },
    onError: () => toast.error('Upload failed'),
  })
  const ctrMut = useMutation({ mutationFn: (d: any) => ctrDlg.item ? updateEmployeeContract(ctrDlg.item.id, d) : createEmployeeContract(d), onSuccess: () => { qc.invalidateQueries({ queryKey: ['hr-employee-contracts'] }); setCtrDlg({ open: false }); toast.success('Saved') } })
  const ctrDel = useMutation({ onError: showError, mutationFn: deleteEmployeeContract, onSuccess: () => { qc.invalidateQueries({ queryKey: ['hr-employee-contracts'] }); toast.success('Deleted') } })
  const ackMut = useMutation({ mutationFn: createAcknowledgment, onSuccess: () => { qc.invalidateQueries({ queryKey: ['hr-acknowledgments'] }); setAckDlg(false); toast.success('Saved') } })
  const catMut = useMutation({ onError: showError, mutationFn: () => createDocumentCategory({ name: catName }), onSuccess: () => { qc.invalidateQueries({ queryKey: ['hr-doc-categories'] }); setCatDlg(false); setCatName('') } })
  const catDel = useMutation({ onError: showError, mutationFn: deleteDocumentCategory, onSuccess: () => { qc.invalidateQueries({ queryKey: ['hr-doc-categories'] }); toast.success('Deleted') } })
  const ctMut = useMutation({ onError: showError, mutationFn: () => createContractType({ name: ctName }), onSuccess: () => { qc.invalidateQueries({ queryKey: ['hr-contract-types'] }); setCtDlg(false); setCtName('') } })
  const ctDel = useMutation({ onError: showError, mutationFn: deleteContractType, onSuccess: () => { qc.invalidateQueries({ queryKey: ['hr-contract-types'] }); toast.success('Deleted') } })

  const openCreate = () => { setDocForm({ status: 'draft', version: '1.0', doc_type: 'document', requires_acknowledgment: false }); setDocDlg({ open: true }) }
  const openEdit = (item: any) => { setDocForm({ ...item }); setDocDlg({ open: true, item }) }
  const saveDoc = () => {
    if (!String(docForm.title ?? '').trim()) return toast.error('Give the document a title')
    if (docForm.doc_type !== 'policy' && !docForm.user_id) return toast.error('Choose the employee this document belongs to')
    docMut.mutate(docForm.doc_type === 'policy' ? { ...docForm, user_id: null } : docForm)
  }

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (file && uploadTargetId != null) uploadMut.mutate({ id: uploadTargetId, file })
    e.target.value = ''
  }
  const triggerUpload = (id: number) => { setUploadTargetId(id); fileInputRef.current?.click() }

  const sColor = (s: string) => s === 'active' ? 'success' : s === 'expired' || s === 'terminated' ? 'error' : 'default'

  const KPI_CARDS = [
    { label: 'Total Documents', value: kpi.total, color: '#6550BD', icon: <ArticleIcon sx={{ fontSize: 28, color: '#6550BD' }} /> },
    { label: 'Published', value: kpi.published, color: '#2e7d32', icon: <CheckIcon sx={{ fontSize: 28, color: '#2e7d32' }} /> },
    { label: 'Expiring Soon', value: kpi.expiring_soon, color: '#f57c00', icon: <TimerIcon sx={{ fontSize: 28, color: '#f57c00' }} /> },
    { label: 'Needs Acknowledgment', value: kpi.needs_acknowledgment, color: '#0288d1', icon: <AssignmentIcon sx={{ fontSize: 28, color: '#0288d1' }} /> },
  ]

  return (
    <Box>
      <Typography variant="h6" fontWeight={700} gutterBottom>Documents</Typography>
      <Tabs value={tab} onChange={(_, v) => setTab(v)} sx={{ mb: 2 }} variant="scrollable">
        <Tab label="HR Documents" /><Tab label="Contracts" /><Tab label="Acknowledgments" /><Tab label="Categories & Types" />
      </Tabs>

      {tab === 0 && (
        <Box>
          {/* KPI Cards */}
          <StatSummary ariaLabel="HR documents" tiles={KPI_CARDS.map(k => ({
            label: k.label, color: k.color, value: typeof k.value === 'number' ? <AnimatedNumber value={k.value} /> : k.value,
          }))} />

          {/* Toolbar */}
          <Box sx={{ display: 'flex', gap: 1.5, mb: 2, flexWrap: 'wrap', alignItems: 'center' }}>
            <TextField
              size="small" placeholder="Search documents…" value={search} onChange={e => setSearch(e.target.value)}
              sx={{ flex: 1, minWidth: 200 }}
              InputProps={{ startAdornment: <InputAdornment position="start"><SearchIcon fontSize="small" /></InputAdornment> }}
            />
            <FormControl size="small" sx={{ minWidth: 140 }}>
              <InputLabel>Status</InputLabel>
              <Select value={statusFilter} label="Status" onChange={e => setStatusFilter(e.target.value)}>
                <MenuItem value="">All</MenuItem>
                <MenuItem value="draft">Draft</MenuItem>
                <MenuItem value="published">Published</MenuItem>
                <MenuItem value="expired">Expired</MenuItem>
              </Select>
            </FormControl>
            <Button startIcon={<UploadFileIcon />} variant="outlined" size="small" onClick={() => {
              if (docs.length === 0) { toast.info('Create a document first, then upload a file to it'); return }
              triggerUpload(docs[0].id)
            }}>Upload Template</Button>
            <Button startIcon={<AddIcon />} variant="contained" size="small" onClick={openCreate}>New Document</Button>
          </Box>

          {/* Document Cards */}
          {docs.length === 0 ? (
            <Paper variant="outlined" sx={{ p: 4, textAlign: 'center', borderRadius: 2 }}>
              <ArticleIcon sx={{ fontSize: 48, color: 'text.disabled', mb: 1 }} />
              <Typography color="text.secondary">No documents found. Create your first document.</Typography>
            </Paper>
          ) : (
            <><Grid container spacing={2}>
              {docsPaged.pageRows.map((d: any) => {
                const catColor = d.category?.color ?? '#6550BD'
                const statusMeta = DOC_STATUS_META[d.status] ?? DOC_STATUS_META.draft
                const isExpired = d.expires_at && new Date(d.expires_at) < new Date()
                return (
                  <Grid item xs={12} sm={6} md={4} key={d.id}>
                    <Card variant="outlined" sx={{ borderRadius: 2, borderLeft: `4px solid ${catColor}`, opacity: isExpired ? 0.75 : 1, height: '100%', display: 'flex', flexDirection: 'column' }}>
                      <CardContent sx={{ flex: 1, pb: '8px !important' }}>
                        <Box sx={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', mb: 0.5 }}>
                          <Typography fontWeight={700} sx={{ fontSize: '0.95rem', flex: 1, pr: 1, lineHeight: 1.3 }} noWrap title={d.title}>{d.title}</Typography>
                          <Chip size="small" label={`v${d.version ?? '1.0'}`} sx={{ fontSize: '0.7rem', height: 20, bgcolor: 'grey.100' }} />
                        </Box>
                        <Box sx={{ display: 'flex', gap: 0.5, mb: 1, flexWrap: 'wrap' }}>
                          <Chip size="small" label={statusMeta.label} color={statusMeta.color} sx={{ fontSize: '0.72rem', height: 20 }} />
                          {d.category && <Chip size="small" label={d.category.name} sx={{ fontSize: '0.72rem', height: 20, bgcolor: catColor + '22', color: catColor, fontWeight: 600 }} />}
                          {d.requires_acknowledgment && <Chip size="small" label="Ack. Required" color="info" sx={{ fontSize: '0.72rem', height: 20 }} />}
                        </Box>
                        <Typography variant="caption" color="text.secondary" display="block">
                          {d.user?.full_name ?? d.user?.email ?? `Employee #${d.user_id}`}
                        </Typography>
                        {d.description && (
                          <Typography variant="caption" color="text.secondary" display="block" sx={{ mt: 0.5, overflow: 'hidden', display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical' }}>
                            {d.description}
                          </Typography>
                        )}
                        {d.expires_at && (
                          <Typography variant="caption" color={isExpired ? 'error' : 'text.secondary'} display="block" sx={{ mt: 0.5 }}>
                            {isExpired ? 'Expired' : 'Expires'}: {fmt(d.expires_at)}
                          </Typography>
                        )}
                      </CardContent>
                      <Box sx={{ px: 2, pb: 1.5, pt: 0, display: 'flex', alignItems: 'center', justifyContent: 'space-between', borderTop: '1px solid', borderColor: 'divider', mt: 'auto' }}>
                        <Typography variant="caption" color="text.disabled">
                          Updated {fmt(d.updated_at)} · {d.download_count ?? 0} downloads
                        </Typography>
                        <Box sx={{ display: 'flex', gap: 0.5 }}>
                          {d.file_url && (
                            <Tooltip title="Download file">
                              <IconButton size="small" onClick={() => downloadEmployeeDocument(d.id, d.file_name)} sx={{ color: '#2e7d32' }}>
                                <DownloadIcon fontSize="small" />
                              </IconButton>
                            </Tooltip>
                          )}
                          <Tooltip title="View / Edit content">
                            <IconButton size="small" onClick={() => setViewDlg({ open: true, item: d })} sx={{ color: 'primary.main' }}>
                              <VisibilityIcon fontSize="small" />
                            </IconButton>
                          </Tooltip>
                          <Tooltip title="Edit">
                            <IconButton size="small" onClick={() => openEdit(d)}>
                              <EditIcon fontSize="small" />
                            </IconButton>
                          </Tooltip>
                          <Tooltip title="Upload file">
                            <IconButton size="small" onClick={() => triggerUpload(d.id)}>
                              <UploadFileIcon fontSize="small" />
                            </IconButton>
                          </Tooltip>
                          <Tooltip title="Delete">
                            <IconButton size="small" color="error" onClick={() => docDel.mutate(d.id)}>
                              <DeleteIcon fontSize="small" />
                            </IconButton>
                          </Tooltip>
                        </Box>
                      </Box>
                    </Card>
                  </Grid>
                )
              })}
            </Grid>{docsPaged.pager}</>
          )}

          {/* Hidden file input */}
          <input ref={fileInputRef} type="file" style={{ display: 'none' }} onChange={handleFileChange} />

          {/* Create / Edit Document Dialog */}
          <Dialog open={docDlg.open} onClose={() => setDocDlg({ open: false })} maxWidth="md" fullWidth>
            <DialogTitle>{docDlg.item ? 'Edit Document' : 'New Document'}</DialogTitle>
            <DialogContent sx={{ pt: '16px !important' }}>
              <Grid container spacing={2}>
                <Grid item xs={12} sm={8}>
                  <TextField fullWidth size="small" label="Title" value={docForm.title ?? ''} onChange={e => setDocForm((f: any) => ({ ...f, title: e.target.value }))} />
                </Grid>
                <Grid item xs={12} sm={4}>
                  <TextField fullWidth size="small" label="Version" value={docForm.version ?? '1.0'} onChange={e => setDocForm((f: any) => ({ ...f, version: e.target.value }))} />
                </Grid>
                <Grid item xs={12} sm={6}>
                  <SearchableSelect<number>
                    label={docForm.doc_type === 'policy' ? 'Employee (not needed for a company policy)' : 'Employee'}
                    required={docForm.doc_type !== 'policy'}
                    disabled={docForm.doc_type === 'policy'}
                    value={docForm.doc_type === 'policy' ? '' : docForm.user_id ?? ''}
                    options={employees.map((employee: any) => ({
                      value: employee.id,
                      label: employee.full_name || employee.email,
                      secondary: employee.email,
                      keywords: `${employee.employee_number || ''} ${employee.department || ''}`,
                    }))}
                    onChange={value => setDocForm((formValue: any) => ({ ...formValue, user_id: value }))}
                    noOptionsText="No matching employees"
                  />
                </Grid>
                <Grid item xs={12} sm={6}>
                  <SearchableSelect<number>
                    label="Category"
                    value={docForm.category_id ?? ''}
                    options={cats.map((category: any) => ({
                      value: category.id,
                      label: category.name,
                      keywords: category.description || '',
                    }))}
                    onChange={value => setDocForm((formValue: any) => ({ ...formValue, category_id: value || null }))}
                    noOptionsText="No matching categories"
                  />
                </Grid>
                <Grid item xs={12} sm={4}>
                  <FormControl fullWidth size="small">
                    <InputLabel id="doc-status-label">Status</InputLabel>
                    <Select labelId="doc-status-label" value={docForm.status ?? 'draft'} label="Status" onChange={e => setDocForm((f: any) => ({ ...f, status: e.target.value }))}>
                      <MenuItem value="draft">Draft</MenuItem>
                      <MenuItem value="published">Published</MenuItem>
                      <MenuItem value="expired">Expired</MenuItem>
                    </Select>
                  </FormControl>
                </Grid>
                <Grid item xs={12} sm={4}>
                  <FormControl fullWidth size="small">
                    <InputLabel id="doc-type-label">Type</InputLabel>
                    <Select labelId="doc-type-label" value={docForm.doc_type ?? 'document'} label="Type" onChange={e => setDocForm((f: any) => ({ ...f, doc_type: e.target.value }))}>
                      <MenuItem value="document">Document</MenuItem>
                      <MenuItem value="policy">Company policy (everyone)</MenuItem>
                      <MenuItem value="template">Template</MenuItem>
                    </Select>
                  </FormControl>
                </Grid>
                <Grid item xs={12} sm={4}>
                  <TextField fullWidth size="small" label="Expires At" type="date" InputLabelProps={{ shrink: true }} value={docForm.expires_at ?? ''} onChange={e => setDocForm((f: any) => ({ ...f, expires_at: e.target.value || null }))} />
                </Grid>
                <Grid item xs={12}>
                  <TextField fullWidth size="small" label="Description" multiline rows={2} value={docForm.description ?? ''} onChange={e => setDocForm((f: any) => ({ ...f, description: e.target.value }))} />
                </Grid>
                <Grid item xs={12}>
                  <Typography variant="caption" color="text.secondary" sx={{ mb: 0.5, display: 'block' }} id="doc-content-label">Document Content (editor)</Typography>
                  <TextField
                    inputProps={{ 'aria-labelledby': 'doc-content-label' }}
                    fullWidth multiline rows={10} size="small"
                    placeholder="Write your document content here…"
                    value={docForm.content ?? ''}
                    onChange={e => setDocForm((f: any) => ({ ...f, content: e.target.value }))}
                    sx={{ fontFamily: 'monospace', '& textarea': { fontFamily: 'inherit' } }}
                  />
                </Grid>
                <Grid item xs={12}>
                  <FormControl fullWidth size="small">
                    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                      <Typography variant="caption" id="doc-ack-label">Requires Acknowledgment</Typography>
                      <Select labelId="doc-ack-label" inputProps={{ 'aria-labelledby': 'doc-ack-label' }} value={docForm.requires_acknowledgment ? 'yes' : 'no'} size="small" sx={{ minWidth: 80 }}
                        onChange={e => setDocForm((f: any) => ({ ...f, requires_acknowledgment: e.target.value === 'yes' }))}>
                        <MenuItem value="no">No</MenuItem>
                        <MenuItem value="yes">Yes</MenuItem>
                      </Select>
                    </Box>
                  </FormControl>
                </Grid>
              </Grid>
            </DialogContent>
            <DialogActions>
              <Button onClick={() => setDocDlg({ open: false })}>Cancel</Button>
              <Button variant="contained" onClick={saveDoc} disabled={docMut.isPending}>Save</Button>
            </DialogActions>
          </Dialog>

          {/* View / Content Dialog */}
          <Dialog open={viewDlg.open} onClose={() => setViewDlg({ open: false })} maxWidth="md" fullWidth>
            <DialogTitle>
              <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                <Box>
                  <Typography fontWeight={700}>{viewDlg.item?.title}</Typography>
                  <Typography variant="caption" color="text.secondary">v{viewDlg.item?.version ?? '1.0'} · {viewDlg.item?.user?.full_name}</Typography>
                </Box>
                <Box sx={{ display: 'flex', gap: 1 }}>
                  {viewDlg.item?.file_url && (
                    <Button size="small" startIcon={<DownloadIcon />} variant="outlined" onClick={() => downloadEmployeeDocument(viewDlg.item.id, viewDlg.item.file_name)}>
                      Download
                    </Button>
                  )}
                  <Button size="small" startIcon={<EditIcon />} onClick={() => { setViewDlg({ open: false }); openEdit(viewDlg.item) }}>Edit</Button>
                </Box>
              </Box>
            </DialogTitle>
            <DialogContent sx={{ pt: '8px !important' }}>
              {viewDlg.item?.description && (
                <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>{viewDlg.item.description}</Typography>
              )}
              <Divider sx={{ mb: 2 }} />
              {viewDlg.item?.content ? (
                <Paper variant="outlined" sx={{ p: 2, borderRadius: 1, bgcolor: 'grey.50', minHeight: 200, whiteSpace: 'pre-wrap', fontFamily: 'inherit', fontSize: '0.875rem' }}>
                  {viewDlg.item.content}
                </Paper>
              ) : (
                <Box sx={{ textAlign: 'center', py: 4 }}>
                  <ArticleIcon sx={{ fontSize: 40, color: 'text.disabled' }} />
                  <Typography color="text.secondary">No content. {viewDlg.item?.file_url ? 'Download the attached file.' : 'Edit this document to add content.'}</Typography>
                </Box>
              )}
            </DialogContent>
            <DialogActions><Button onClick={() => setViewDlg({ open: false })}>Close</Button></DialogActions>
          </Dialog>
        </Box>
      )}

      {tab === 1 && (
        <Box>
          <Box sx={{ display: 'flex', justifyContent: 'flex-end', mb: 1 }}><Button startIcon={<AddIcon />} variant="contained" size="small" onClick={() => setCtrDlg({ open: true })}>New Contract</Button></Box>
          <TableContainer component={Paper}><Table size="small">
            <TableHead><TableRow>{['Title','Employee','Start','End','Status',''].map(h => <Th key={h}>{h}</Th>)}</TableRow></TableHead>
            <TableBody>{contractsPaged.pageRows.map((c: any) => (
              <TableRow key={c.id} hover>
                <TableCell>{c.title}</TableCell><TableCell>{c.user?.full_name ?? c.user?.email ?? c.user_id}</TableCell>
                <TableCell>{fmt(c.start_date)}</TableCell><TableCell>{fmt(c.end_date)}</TableCell>
                <TableCell><Chip size="small" label={c.status} color={sColor(c.status) as any} /></TableCell>
                <TableCell sx={{ whiteSpace: 'nowrap' }}><CrudEditBtn onEdit={() => setCtrDlg({ open: true, item: c })} /><CrudDeleteBtn onDelete={() => ctrDel.mutate(c.id)} /></TableCell>
              </TableRow>
            ))}</TableBody>
          </Table></TableContainer>
          {contractsPaged.pager}
          <SimpleDialog open={ctrDlg.open} title={ctrDlg.item ? 'Edit Contract' : 'New Contract'}
            fields={[{ key: 'user_id', label: 'Employee', type: 'employee', required: true }, { key: 'title', label: 'Title', required: true }, { key: 'contract_type_id', label: 'Contract type', type: 'select', options: ctypes.map((c: any) => ({ value: c.id, label: c.name })) }, { key: 'start_date', label: 'Start Date', type: 'date' }, { key: 'end_date', label: 'End Date', type: 'date' }, { key: 'status', label: 'Status', type: 'select', options: ['draft','active','expired','terminated'] }, { key: 'notes', label: 'Notes', type: 'textarea' }]}
            initial={ctrDlg.item ?? {}} onClose={() => setCtrDlg({ open: false })} onSave={d => ctrMut.mutateAsync(d)} />
        </Box>
      )}

      {tab === 2 && (
        <Box>
          <Box sx={{ display: 'flex', justifyContent: 'flex-end', mb: 1 }}><Button startIcon={<AddIcon />} variant="contained" size="small" onClick={() => setAckDlg(true)}>Record Acknowledgment</Button></Box>
          <TableContainer component={Paper}><Table size="small">
            <TableHead><TableRow>{['Employee','Acknowledged','Notes'].map(h => <Th key={h}>{h}</Th>)}</TableRow></TableHead>
            <TableBody>{acksPaged.pageRows.map((a: any) => (
              <TableRow key={a.id} hover>
                <TableCell>{a.user?.full_name ?? a.user?.email ?? a.user_id}</TableCell>
                <TableCell>{fmt(a.acknowledged_at)}</TableCell><TableCell>{a.notes ?? '—'}</TableCell>
              </TableRow>
            ))}</TableBody>
          </Table></TableContainer>
          {acksPaged.pager}
          <SimpleDialog open={ackDlg} title="Record Acknowledgment"
            fields={[
              { key: 'user_id', label: 'Employee', type: 'employee', required: true }, 
              { key: 'document_id', label: 'Document', type: 'select', required: true, options: docs.map((d: any) => ({ value: d.id, label: `${d.title}${d.doc_type === 'policy' ? ' (company policy)' : d.user?.full_name ? ` - ${d.user.full_name}` : ''}` })) },
              { key: 'notes', label: 'Notes', type: 'textarea' },
            ]}
            initial={{}} onClose={() => setAckDlg(false)} onSave={d => ackMut.mutateAsync(d)} />
        </Box>
      )}

      {tab === 3 && (
        <Grid container spacing={2}>
          <Grid item xs={12} md={6}>
            <Card><CardContent>
              <Box sx={{ display: 'flex', justifyContent: 'space-between', mb: 1 }}>
                <Typography fontWeight={700}>Document Categories</Typography>
                <Button size="small" startIcon={<AddIcon />} onClick={() => setCatDlg(true)}>Add</Button>
              </Box>
              {cats.map((c: any) => (
                <Box key={c.id} sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', py: 0.5 }}>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                    <Box sx={{ width: 12, height: 12, borderRadius: '50%', bgcolor: c.color ?? '#6550BD' }} />
                    <Typography variant="body2">{c.name}</Typography>
                  </Box>
                  <CrudDeleteBtn onDelete={() => catDel.mutate(c.id)} />
                </Box>
              ))}
            </CardContent></Card>
            <Dialog open={catDlg} onClose={() => setCatDlg(false)}><DialogTitle>Add Category</DialogTitle>
              <DialogContent sx={{ pt: '16px !important' }}><TextField autoFocus label="Name" size="small" fullWidth value={catName} onChange={e => setCatName(e.target.value)} /></DialogContent>
              <DialogActions><Button onClick={() => setCatDlg(false)}>Cancel</Button><Button variant="contained" onClick={() => catMut.mutate()}>Save</Button></DialogActions>
            </Dialog>
          </Grid>
          <Grid item xs={12} md={6}>
            <Card><CardContent>
              <Box sx={{ display: 'flex', justifyContent: 'space-between', mb: 1 }}>
                <Typography fontWeight={700}>Contract Types</Typography>
                <Button size="small" startIcon={<AddIcon />} onClick={() => setCtDlg(true)}>Add</Button>
              </Box>
              {ctypes.map((t: any) => (
                <Box key={t.id} sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', py: 0.5 }}>
                  <Typography variant="body2">{t.name}</Typography>
                  <CrudDeleteBtn onDelete={() => ctDel.mutate(t.id)} />
                </Box>
              ))}
            </CardContent></Card>
            <Dialog open={ctDlg} onClose={() => setCtDlg(false)}><DialogTitle>Add Contract Type</DialogTitle>
              <DialogContent sx={{ pt: '16px !important' }}><TextField autoFocus label="Name" size="small" fullWidth value={ctName} onChange={e => setCtName(e.target.value)} /></DialogContent>
              <DialogActions><Button onClick={() => setCtDlg(false)}>Cancel</Button><Button variant="contained" onClick={() => ctMut.mutate()}>Save</Button></DialogActions>
            </Dialog>
          </Grid>
        </Grid>
      )}
    </Box>
  )
}

// ══════════════════════════════════════════════════════════════════════════════
// MAIN
// ══════════════════════════════════════════════════════════════════════════════

const SECTIONS: Record<string, React.FC> = {
  dashboard: DashboardSection,
  calendar: CalendarSection,
  employees: EmployeesSection,
  org: OrgSection,
  attendance: AttendanceSection,
  leave: LeaveSection,
  timesheets: TimesheetsSection,
  recruitment: RecruitmentSection,
  lifecycle: LifecycleSection,
  payroll: PayrollSection,
  meetings: MeetingsSection,
  documents: DocumentsSection,
}

export default function HR() {
  const navigate = useNavigate()
  const { '*': rest = '' } = useParams()
  const user = useAuthStore((s) => s.user)
  // Attendance lives here: someone with attendance but not HR sees only that.
  const nav = canAccessModule(user, 'hr') ? NAV : NAV.filter((n) => n.key === 'attendance')
  const requested = rest.split('/')[0]
  const active = nav.some((n) => n.key === requested) ? requested : nav[0].key
  const setActive = (key: string) => navigate(`/hr/${key}`)
  const Active = SECTIONS[active]
  return (
    <Box sx={{ display: 'flex', height: '100%', minHeight: 0 }}>
      <Paper elevation={2} sx={{ width: 220, flexShrink: 0, display: 'flex', flexDirection: 'column', borderRadius: 0, borderRight: '1px solid', borderColor: 'divider' }}>
        <Box sx={{ p: 2, borderBottom: '1px solid', borderColor: 'divider' }}>
          <Typography variant="subtitle1" fontWeight={700} color="primary">HR Module</Typography>
        </Box>
        <Box sx={{ flex: 1, overflow: 'auto', py: 1 }}>
          {nav.map(n => (
            <Box key={n.key} onClick={() => setActive(n.key)} sx={{
              display: 'flex', alignItems: 'center', gap: 1.5, px: 2, py: 1, mx: 0.5, mb: 0.25,
              borderRadius: 1, cursor: 'pointer', transition: 'all .15s',
              bgcolor: active === n.key ? 'primary.main' : 'transparent',
              color: active === n.key ? 'white' : 'text.primary',
              '&:hover': { bgcolor: active === n.key ? 'primary.dark' : 'action.hover' },
              '& svg': { fontSize: 20, color: active === n.key ? 'white' : 'text.secondary' },
            }}>
              {n.icon}
              <Typography variant="body2" color="inherit">{n.label}</Typography>
            </Box>
          ))}
        </Box>
      </Paper>
      <Box sx={{ flex: 1, overflow: 'auto', p: 3 }}>
        {Active ? <Active /> : null}
      </Box>
    </Box>
  )
}
