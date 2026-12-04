/**
 * An employee's own attendance record.
 *
 * Reads /attendance/me/register, which is scoped on the authenticated user
 * rather than on their role, so no permission change can ever widen it. The
 * verdicts shown here are the same ones the timesheet generator writes to
 * payroll -- same rules engine, same answers -- which is the whole point of
 * showing this to the person being paid.
 */
import { Fragment, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Alert, Box, Button, Card, CardContent, Chip, CircularProgress, Collapse, Dialog, DialogActions,
  DialogContent, DialogTitle, Grid, IconButton, Paper, Table, TableBody,
  TableCell, TableContainer, TableHead, TableRow, TextField, Tooltip, Typography,
} from '@mui/material'
import { KeyboardArrowDown, KeyboardArrowUp } from '@mui/icons-material'

import {
  fetchMyAttendanceRegister, noteMyAttendanceEvent, type RegisterDay, type RegisterScan,
} from '@/api/attendance'
import { apiErrorMessage } from '@/utils/apiError'
import { clock12, eventClock12, eventLocalDate, zoneShortName } from '@/utils/attendanceTime'
import { useAuthStore } from '@/stores/authStore'
import { isCustomerAccount } from '@/utils/staffAccount'
import SelfCheckIn from './SelfCheckIn'

const DAY_NAMES = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']

const STATUS_LOOK: Record<string, { label: string; color: string; icon: string }> = {
  full_day:    { label: 'Full day',    color: '#2e7d32', icon: '✓' },
  early_leave: { label: 'Left early',  color: '#0288d1', icon: '◑' },
  half_day:    { label: 'Half day',    color: '#ed6c02', icon: '½' },
  absent:      { label: 'Absent',      color: '#d32f2f', icon: '✗' },
  on_leave:    { label: 'On leave',    color: '#7b1fa2', icon: '⚑' },
  holiday:     { label: 'Holiday',     color: '#2e7d32', icon: '★' },
}

const hoursLabel = (hours: number) => {
  if (!hours || hours <= 0) return '—'
  const whole = Math.floor(hours)
  const minutes = Math.round((hours - whole) * 60)
  if (minutes === 60) return `${whole + 1}h`
  return minutes ? `${whole}h ${minutes}m` : `${whole}h`
}

const SCAN_LABEL: Record<string, string> = {
  check_in: 'Check in', check_out: 'Check out', break_start: 'Break start', break_end: 'Break end',
}
const SOURCE_LABEL: Record<string, string> = { face: 'Face check', manual: 'Marked by hand', admin: 'Entered by HR' }
const SCAN_STATUS: Record<string, { label: string; color: 'success' | 'warning' | 'error' }> = {
  verified: { label: 'Verified', color: 'success' },
  needs_review: { label: 'Waiting for HR', color: 'warning' },
  rejected: { label: 'Rejected by HR', color: 'error' },
}

/** A day's check-in or check-out: 12-hour, "next day" past midnight, the zone named when it differs. */
const DayTime = ({ clock, nextDay, zone }: { clock: string | null; nextDay?: boolean; zone?: string | null }) => {
  if (!clock) return <>—</>
  return (
    <>
      {clock12(clock)}
      {nextDay && (
        <Tooltip title="Your shift ran past midnight, so this is on the next calendar day">
          <Typography component="span" variant="caption" sx={{ ml: 0.5, color: 'text.secondary' }}>next day</Typography>
        </Tooltip>
      )}
      {zone && (
        <Typography component="span" variant="caption" sx={{ ml: 0.5, color: 'text.secondary' }}>{zoneShortName(zone)}</Typography>
      )}
    </>
  )
}

/** Day of week for YYYY-MM-DD, read in UTC so it means the same everywhere. */
const dayOfWeek = (dateStr: string) => new Date(`${dateStr}T00:00:00Z`).getUTCDay()

const MyAttendance = () => {
  const user = useAuthStore(state => state.user)
  const now = new Date()
  const monthStart = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-01`
  const todayStr = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`

  const [from, setFrom] = useState(monthStart)
  const [to, setTo] = useState(todayStr)
  const [openDay, setOpenDay] = useState<string | null>(null)
  const [noting, setNoting] = useState<RegisterScan | null>(null)
  const [noteText, setNoteText] = useState('')
  const queryClient = useQueryClient()
  const saveNote = useMutation({
    mutationFn: () => noteMyAttendanceEvent(noting!.id, noteText.trim()),
    onSuccess: () => {
      setNoting(null)
      queryClient.invalidateQueries({ queryKey: ['my-attendance-register'] })
    },
  })
  const startNote = (scan: RegisterScan) => {
    setNoting(scan)
    setNoteText(scan.employee_note || '')
    saveNote.reset()
  }
  const rangeValid = Boolean(from && to && from <= to)

  const { data, isLoading, isError, error } = useQuery({
    queryKey: ['my-attendance-register', from, to],
    queryFn: () => fetchMyAttendanceRegister(from, to),
    enabled: rangeValid,
  })

  const entry = data?.items?.[0]
  const days: RegisterDay[] = useMemo(() => entry?.days ?? [], [entry])
  const totals = entry?.totals
  const policy = entry?.policy

  const cards = totals ? [
    { label: 'Days present', value: String(totals.present), color: '#2e7d32' },
    { label: 'Half days', value: String(totals.half_days), color: '#ed6c02' },
    { label: 'Absent', value: String(totals.absent), color: '#d32f2f' },
    { label: 'On leave', value: String(totals.on_leave), color: '#7b1fa2' },
    { label: 'Late arrivals', value: String(totals.late), color: totals.late ? '#ed6c02' : '#9e9e9e' },
    { label: 'Hours worked', value: hoursLabel(totals.hours_worked), color: '#1E1B4B' },
  ] : []

  return (
    <Box>
      <Typography variant="h5" fontWeight={800} gutterBottom>My Attendance</Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
        Your own check-ins and check-outs. These are the same records your timesheet is built from.
      </Typography>

      {/* Staff mark their own attendance here; customers' accounts do not. */}
      {!isCustomerAccount(user) && <SelfCheckIn />}

      <Paper variant="outlined" sx={{ p: 2, mb: 2 }}>
        <Grid container spacing={2} alignItems="flex-start">
          <Grid item xs={6} sm={3}>
            <TextField
              label="From" type="date" size="small" fullWidth
              value={from} onChange={e => setFrom(e.target.value)}
              InputLabelProps={{ shrink: true }}
            />
          </Grid>
          <Grid item xs={6} sm={3}>
            <TextField
              label="To" type="date" size="small" fullWidth
              value={to} onChange={e => setTo(e.target.value)}
              error={Boolean(from && to && from > to)}
              helperText={from && to && from > to ? 'Ends before it starts' : ' '}
              InputLabelProps={{ shrink: true }}
            />
          </Grid>
          {policy && (
            <Grid item xs={12} sm={6}>
              <Typography variant="caption" color="text.secondary">Your working hours</Typography>
              <Typography variant="body2" sx={{ fontWeight: 700 }}>
                {policy.shift_start && policy.shift_end
                  ? `${policy.shift_start} – ${policy.shift_end}`
                  : 'No fixed shift'}
                {' · '}{policy.work_hours_per_day}h a day{policy.break_minutes ? ` + ${policy.break_minutes} min break` : ''}
              </Typography>
              <Typography variant="caption" color="text.secondary">
                {policy.name} · {policy.late_grace_minutes} min grace on arrival
              </Typography>
            </Grid>
          )}
        </Grid>
      </Paper>

      {isError && (
        <Paper variant="outlined" sx={{ p: 2, mb: 2, borderColor: '#DC2626', bgcolor: '#FEF2F2' }}>
          <Typography sx={{ fontWeight: 800, color: '#991B1B' }}>
            Your attendance could not be loaded.
          </Typography>
          <Typography variant="body2" sx={{ color: '#991B1B', mt: 0.5 }}>
            {(error as any)?.message || 'The request failed.'} Nothing below should be read as a record.
          </Typography>
        </Paper>
      )}

      {isLoading && (
        <Box sx={{ display: 'flex', justifyContent: 'center', p: 4 }}><CircularProgress /></Box>
      )}

      {!isLoading && !isError && (
        <>
          <Grid container spacing={2} sx={{ mb: 2 }}>
            {cards.map(card => (
              <Grid item xs={6} sm={4} md={2} key={card.label}>
                <Card variant="outlined">
                  <CardContent sx={{ py: 1.5, '&:last-child': { pb: 1.5 } }}>
                    <Typography variant="caption" color="text.secondary">{card.label}</Typography>
                    <Typography variant="h6" fontWeight={800} sx={{ color: card.color }}>
                      {card.value}
                    </Typography>
                  </CardContent>
                </Card>
              </Grid>
            ))}
          </Grid>

          <TableContainer component={Paper} sx={{ maxHeight: 560 }}>
            <Table size="small" stickyHeader>
              <TableHead>
                <TableRow>
                  <TableCell sx={{ width: 40 }} />
                  <TableCell sx={{ fontWeight: 700 }}>Date</TableCell>
                  <TableCell sx={{ fontWeight: 700 }}>Day</TableCell>
                  <TableCell sx={{ fontWeight: 700 }}>Status</TableCell>
                  <TableCell sx={{ fontWeight: 700 }}>Check in</TableCell>
                  <TableCell sx={{ fontWeight: 700 }}>Check out</TableCell>
                  <TableCell sx={{ fontWeight: 700 }}>Worked</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {days.map(day => {
                  const look = STATUS_LOOK[day.status] ?? STATUS_LOOK.absent
                  const scans = day.scans ?? []
                  const open = openDay === day.date
                  return (
                    <Fragment key={day.date}>
                    <TableRow hover data-day={day.date} onClick={() => scans.length && setOpenDay(open ? null : day.date)}
                      sx={{ cursor: scans.length ? 'pointer' : 'default', '& > td': { borderBottom: open ? 'none' : undefined } }}>
                      <TableCell sx={{ px: 0.5 }}>
                        {scans.length > 0 && (
                          <IconButton size="small" aria-label={open ? 'Hide scans' : 'Show scans'}>
                            {open ? <KeyboardArrowUp fontSize="small" /> : <KeyboardArrowDown fontSize="small" />}
                          </IconButton>
                        )}
                      </TableCell>
                      <TableCell>{day.date}</TableCell>
                      <TableCell sx={{ color: 'text.secondary' }}>{DAY_NAMES[dayOfWeek(day.date)]}</TableCell>
                      <TableCell>
                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, flexWrap: 'wrap' }}>
                          <Typography sx={{ color: look.color, fontWeight: 700, fontSize: 14, lineHeight: 1 }}>
                            {look.icon}
                          </Typography>
                          <Typography variant="body2">{look.label}</Typography>
                          {day.is_late && (
                            <Tooltip title={`${day.late_minutes} minutes past the grace period`}>
                              <Chip label="late" size="small" color="warning" variant="outlined" />
                            </Tooltip>
                          )}
                          {day.off_day && (
                            <Tooltip title={day.note || 'Paid once HR approves it'}>
                              <Chip label={day.off_day === 'holiday' ? 'holiday work' : 'weekend work'} size="small" color="warning" variant="outlined" />
                            </Tooltip>
                          )}
                          {day.note && !day.off_day && (
                            <Tooltip title={day.note}>
                              <Chip label="check this" size="small" color="info" variant="outlined" />
                            </Tooltip>
                          )}
                        </Box>
                      </TableCell>
                      <TableCell data-check-in>
                        <DayTime clock={day.check_in} zone={day.check_out_timezone ? day.timezone : null} />
                      </TableCell>
                      <TableCell data-check-out>
                        <DayTime clock={day.check_out} nextDay={day.check_out_next_day} zone={day.check_out_timezone} />
                      </TableCell>
                      <TableCell sx={{ fontWeight: 600 }}>{hoursLabel(day.hours_worked)}</TableCell>
                    </TableRow>
                    {scans.length > 0 && (
                      <TableRow>
                        <TableCell colSpan={7} sx={{ py: 0, bgcolor: '#F8FAFC' }}>
                          <Collapse in={open} unmountOnExit>
                            <Box sx={{ py: 1.5, display: 'grid', gap: 1 }} data-scans={day.date}>
                              {day.note && (
                                <Typography variant="body2" sx={{ color: 'text.secondary' }}>{day.note}</Typography>
                              )}
                              {scans.map(scan => {
                                const status = SCAN_STATUS[scan.verification_status] ?? SCAN_STATUS.verified
                                const scanDay = eventLocalDate(scan.event_time, scan.timezone)
                                return (
                                  <Paper key={scan.id} variant="outlined" sx={{ p: 1.25 }} data-scan={scan.id}>
                                    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
                                      <Typography variant="body2" sx={{ fontWeight: 700, minWidth: 84 }}>
                                        {SCAN_LABEL[scan.event_type] ?? scan.event_type}
                                      </Typography>
                                      <Typography variant="body2" sx={{ fontWeight: 600 }}>
                                        {eventClock12(scan.event_time, scan.timezone)}
                                        {scanDay !== day.date && <Typography component="span" variant="caption" sx={{ ml: 0.5, color: 'text.secondary' }}>{scanDay}</Typography>}
                                        <Typography component="span" variant="caption" sx={{ ml: 0.5, color: 'text.secondary' }}>{zoneShortName(scan.timezone, new Date())}</Typography>
                                      </Typography>
                                      <Typography variant="caption" color="text.secondary">{SOURCE_LABEL[scan.source] ?? scan.source}</Typography>
                                      <Chip size="small" variant="outlined" label={status.label} color={status.color} />
                                      <Box sx={{ flex: 1 }} />
                                      {!scan.reviewed && (
                                        <Button size="small" onClick={e => { e.stopPropagation(); startNote(scan) }} data-add-note={scan.id}>
                                          {scan.employee_note ? 'Change note' : 'Add a note'}
                                        </Button>
                                      )}
                                    </Box>
                                    {scan.original_event_time && (
                                      <Typography variant="caption" sx={{ display: 'block', color: '#92400E', mt: 0.5 }}>
                                        Time corrected by HR. First recorded at {eventClock12(scan.original_event_time, scan.timezone)}
                                        {eventLocalDate(scan.original_event_time, scan.timezone) !== scanDay ? ` on ${eventLocalDate(scan.original_event_time, scan.timezone)}` : ''}.
                                      </Typography>
                                    )}
                                    {scan.location_place && (
                                      <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 0.5 }}>Marked at {scan.location_place}</Typography>
                                    )}
                                    {scan.event_type === 'check_out' && scan.break_minutes != null && (
                                      <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 0.5 }} data-my-break>
                                        {scan.break_minutes === 0 ? 'You said you took no break' : `You said your break was ${scan.break_minutes} minutes`}
                                      </Typography>
                                    )}
                                    {scan.employee_note && (
                                      <Typography variant="body2" sx={{ mt: 0.5 }} data-my-note><b>Your note:</b> {scan.employee_note}</Typography>
                                    )}
                                    {scan.remark && (
                                      <Typography variant="body2" sx={{ mt: 0.5, color: 'text.secondary' }} data-hr-note><b>HR:</b> {scan.remark}</Typography>
                                    )}
                                  </Paper>
                                )
                              })}
                            </Box>
                          </Collapse>
                        </TableCell>
                      </TableRow>
                    )}
                    </Fragment>
                  )
                })}
                {!days.length && (
                  <TableRow>
                    <TableCell colSpan={7} align="center" sx={{ py: 4, color: 'text.secondary' }}>
                      Nothing recorded in this range.
                    </TableCell>
                  </TableRow>
                )}
              </TableBody>
            </Table>
          </TableContainer>

          <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1 }}>
            Times are shown where they were recorded. Days before you were enrolled, and weekends
            you did not work, are not listed. Weekend and holiday work is paid once HR approves it.
            Open a day to see each scan; if one looks wrong, add a note to it for HR.
          </Typography>
        </>
      )}

      <Dialog open={Boolean(noting)} onClose={() => !saveNote.isPending && setNoting(null)} fullWidth maxWidth="sm">
        <DialogTitle>{noting?.employee_note ? 'Change your note' : 'Add a note'}</DialogTitle>
        <DialogContent>
          {noting && (
            <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
              {SCAN_LABEL[noting.event_type] ?? noting.event_type} at {eventClock12(noting.event_time, noting.timezone)} on {eventLocalDate(noting.event_time, noting.timezone)}.
              HR sees your note and reviews the scan. You can change it until HR decides.
            </Typography>
          )}
          <TextField
            autoFocus fullWidth multiline minRows={3} label="Your note"
            placeholder="For example: I left at 5:30 PM, the scanner did not respond"
            value={noteText} onChange={e => setNoteText(e.target.value)}
            inputProps={{ maxLength: 2000, 'data-note-input': true }}
          />
          {saveNote.isError && (
            <Alert severity="error" sx={{ mt: 1.5 }}>{apiErrorMessage(saveNote.error, 'The note could not be saved.')}</Alert>
          )}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setNoting(null)} disabled={saveNote.isPending}>Cancel</Button>
          <Button variant="contained" onClick={() => saveNote.mutate()} disabled={noteText.trim().length < 3 || saveNote.isPending} data-save-note>
            Save note
          </Button>
        </DialogActions>
      </Dialog>
    </Box>
  )
}

export default MyAttendance
