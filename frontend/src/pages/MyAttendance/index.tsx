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
  Alert, Box, Button, Chip, CircularProgress, Collapse, Dialog, DialogActions,
  DialogContent, DialogTitle, Grid, IconButton, Paper, Table, TableBody,
  TableCell, TableContainer, TableHead, TableRow, TextField, Tooltip, Typography, useMediaQuery,
} from '@mui/material'
import { EventAvailable, KeyboardArrowDown, KeyboardArrowUp, LaptopWindowsOutlined } from '@mui/icons-material'

import { FilterCard, ListCard, PageHeader, StatSummary, StatusChip, cardSx, hideBelow, listHeadCellSx, listTableSx } from '@/components/ui'

import {
  fetchMyAttendanceRegister, noteMyAttendanceEvent, parseMiles, requestMyMilesChange, type RegisterDay, type RegisterScan,
} from '@/api/attendance'
import { apiErrorMessage } from '@/utils/apiError'
import { clock12, eventClock12, eventLocalDate, zoneShortName } from '@/utils/attendanceTime'
import { useAuthStore } from '@/stores/authStore'
import { isCustomerAccount } from '@/utils/staffAccount'
import SelfCheckIn from './SelfCheckIn'
import ConnectLaptopDialog from '@/components/ConnectLaptopDialog'
import { fetchMyTracking } from '@/api/tracking'

const STATUS_LOOK: Record<string, { label: string; color: string; bg: string }> = {
  full_day:    { label: 'Full day',    color: '#067647', bg: '#ECFDF3' },
  early_leave: { label: 'Left early',  color: '#175CD3', bg: '#EFF8FF' },
  half_day:    { label: 'Half day',    color: '#B54708', bg: '#FFFAEB' },
  absent:      { label: 'Absent',      color: '#B42318', bg: '#FEF3F2' },
  on_leave:    { label: 'On leave',    color: '#5925DC', bg: '#F4F3FF' },
  holiday:     { label: 'Holiday',     color: '#067647', bg: '#ECFDF3' },
}

/** "Mon, Nov 30" for YYYY-MM-DD, read in UTC so it means the same everywhere. */
const dayLabel = (dateStr: string) => new Date(`${dateStr}T00:00:00Z`).toLocaleDateString('en-US', {
  weekday: 'short', month: 'short', day: 'numeric', timeZone: 'UTC',
})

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
  // The time columns are hidden on a phone; a spanning row must not count them.
  const phone = useMediaQuery('(max-width:599.95px)')
  const columns = phone ? 4 : 6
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
  // Changing my miles: it waits for HR, and the recorded miles are paid until HR approves.
  const [milesScan, setMilesScan] = useState<RegisterScan | null>(null)
  const [milesText, setMilesText] = useState('')
  const saveMiles = useMutation({
    mutationFn: () => requestMyMilesChange(milesScan!.id, parseMiles(milesText)!),
    onSuccess: () => {
      setMilesScan(null)
      queryClient.invalidateQueries({ queryKey: ['my-attendance-register'] })
    },
  })
  const startMiles = (scan: RegisterScan) => {
    setMilesScan(scan)
    setMilesText(String(scan.miles_requested ?? scan.miles ?? ''))
    saveMiles.reset()
  }
  const rangeValid = Boolean(from && to && from <= to)

  const staff = Boolean(user) && !isCustomerAccount(user)
  const [connectOpen, setConnectOpen] = useState(false)
  // Same query as the consent notice, so it is read once.
  const myTracking = useQuery({
    queryKey: ['tracking-me', user?.id],
    queryFn: fetchMyTracking,
    enabled: staff,
    staleTime: 5 * 60_000,
    retry: false,
  })
  const desktopTracked = Boolean(myTracking.data?.features.desktop_activity || myTracking.data?.features.screen_view)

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
    { label: 'Worked', value: hoursLabel(totals.hours_worked), color: '#1E1B4B' },
  ] : []

  return (
    <Box>
      <PageHeader
        title="My Attendance"
        subtitle="Your check-ins and check-outs: the same records your timesheet is built from"
        icon={<EventAvailable />}
        actions={desktopTracked ? (
          <Button variant="outlined" startIcon={<LaptopWindowsOutlined />} onClick={() => setConnectOpen(true)} data-connect-laptop-open>
            Connect this laptop
          </Button>
        ) : undefined}
      />
      <ConnectLaptopDialog open={connectOpen} onClose={() => setConnectOpen(false)} />

      {/* Staff mark their own attendance here; customers' accounts do not. */}
      {!isCustomerAccount(user) && <SelfCheckIn />}

      <FilterCard ariaLabel="Dates and working hours">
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
      </FilterCard>

      {isError && (
        <Paper role="alert" variant="outlined" sx={{ ...cardSx, p: 2, mb: 2, borderColor: '#FECACA', bgcolor: '#FEF2F2' }}>
          <Typography sx={{ fontWeight: 600, color: '#991B1B' }}>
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
          {cards.length > 0 && (
            <StatSummary ariaLabel="Totals for these dates" tiles={cards.map(card => ({ label: card.label, value: card.value, color: card.color }))} />
          )}

          <ListCard ariaLabel="Your days" title="Days" count={days.length}>
          <TableContainer className="list-scroll-panel">
            <Table size="small" stickyHeader sx={listTableSx}>
              <TableHead>
                <TableRow>
                  <TableCell sx={{ ...listHeadCellSx, width: 48, px: '4px !important' }} />
                  <TableCell sx={{ ...listHeadCellSx, width: { xs: 104, sm: '18%' } }}>Date</TableCell>
                  <TableCell sx={listHeadCellSx}>Status</TableCell>
                  <TableCell sx={{ ...listHeadCellSx, ...hideBelow('sm'), width: '16%' }}>Check in</TableCell>
                  <TableCell sx={{ ...listHeadCellSx, ...hideBelow('sm'), width: '20%' }}>Check out</TableCell>
                  <TableCell align="right" sx={{ ...listHeadCellSx, width: { xs: 72, sm: '12%' } }}>Worked</TableCell>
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
                      <TableCell sx={{ px: '4px !important' }}>
                        {scans.length > 0 && (
                          <IconButton aria-label={open ? 'Hide scans' : 'Show scans'} aria-expanded={open}>
                            {open ? <KeyboardArrowUp fontSize="small" /> : <KeyboardArrowDown fontSize="small" />}
                          </IconButton>
                        )}
                      </TableCell>
                      <TableCell sx={{ fontWeight: 600, color: '#1E1B4B', whiteSpace: 'nowrap' }} title={day.date}>{dayLabel(day.date)}</TableCell>
                      <TableCell>
                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, flexWrap: 'wrap' }}>
                          <StatusChip label={look.label} dot={look.color} bg={look.bg} ink={look.color} />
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
                              <Chip label="See note" size="small" variant="outlined" />
                            </Tooltip>
                          )}
                        </Box>
                        {/* On a phone the times sit under the status instead of in their own columns. */}
                        {(day.check_in || day.check_out) && (
                          <Typography variant="caption" sx={{ display: { xs: 'block', sm: 'none' }, color: '#475467', mt: 0.5 }}>
                            <DayTime clock={day.check_in} zone={day.check_out_timezone ? day.timezone : null} />
                            {' – '}
                            <DayTime clock={day.check_out} nextDay={day.check_out_next_day} zone={day.check_out_timezone} />
                          </Typography>
                        )}
                      </TableCell>
                      <TableCell data-check-in sx={hideBelow('sm')}>
                        <DayTime clock={day.check_in} zone={day.check_out_timezone ? day.timezone : null} />
                      </TableCell>
                      <TableCell data-check-out sx={hideBelow('sm')}>
                        <DayTime clock={day.check_out} nextDay={day.check_out_next_day} zone={day.check_out_timezone} />
                      </TableCell>
                      <TableCell align="right" sx={{ fontWeight: 600, color: '#1E1B4B' }}>{hoursLabel(day.hours_worked)}</TableCell>
                    </TableRow>
                    {scans.length > 0 && (
                      <TableRow>
                        <TableCell colSpan={columns} sx={{ py: 0, bgcolor: '#F8FAFC' }}>
                          <Collapse in={open} unmountOnExit>
                            <Box sx={{ py: 1.5, display: 'grid', gap: 1 }} data-scans={day.date}>
                              {day.note && (
                                <Typography variant="body2" sx={{ color: 'text.secondary' }}>{day.note}</Typography>
                              )}
                              {scans.map(scan => {
                                const status = SCAN_STATUS[scan.verification_status] ?? SCAN_STATUS.verified
                                const scanDay = eventLocalDate(scan.event_time, scan.timezone)
                                return (
                                  <Paper key={scan.id} variant="outlined" sx={{ p: 1.25, borderRadius: '12px', borderColor: '#EEF0F6' }} data-scan={scan.id}>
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
                                    {scan.event_type === 'check_out' && (
                                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap', mt: 0.5 }} data-my-miles={scan.id}>
                                        <Typography variant="caption" color="text.secondary">
                                          {scan.miles == null ? 'No miles recorded' : `Miles driven: ${formatMiles(scan.miles)}`}
                                        </Typography>
                                        {scan.miles_requested != null && (
                                          <Chip size="small" color="warning" variant="outlined" label={`Change to ${formatMiles(scan.miles_requested)} waiting for HR`} />
                                        )}
                                        <Button size="small" onClick={e => { e.stopPropagation(); startMiles(scan) }} data-change-miles={scan.id}
                                          sx={{ minHeight: 28, py: 0, textTransform: 'none' }}>
                                          Change miles
                                        </Button>
                                      </Box>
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
                    <TableCell colSpan={columns} align="center" sx={{ py: 4, color: 'text.secondary' }}>
                      Nothing recorded in this range.
                    </TableCell>
                  </TableRow>
                )}
              </TableBody>
            </Table>
          </TableContainer>
          </ListCard>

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
      <Dialog open={Boolean(milesScan)} onClose={() => !saveMiles.isPending && setMilesScan(null)} fullWidth maxWidth="xs">
        <DialogTitle>Change your miles</DialogTitle>
        <DialogContent>
          {milesScan && (
            <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
              Check-out at {eventClock12(milesScan.event_time, milesScan.timezone)} on {eventLocalDate(milesScan.event_time, milesScan.timezone)}.
              Recorded: {milesScan.miles == null ? 'none' : formatMiles(milesScan.miles)}.
            </Typography>
          )}
          <Alert severity="info" sx={{ mb: 2 }} data-miles-hr-note>
            HR will review this change before it is paid. Until then, the miles already recorded are paid.
          </Alert>
          <TextField
            autoFocus fullWidth size="small" type="number" label="Miles driven"
            value={milesText} onChange={e => setMilesText(e.target.value)}
            inputProps={{ min: 0, max: 1000, step: 0.1, inputMode: 'decimal', 'data-miles-change-input': true }}
            helperText="0 to 1,000 a day"
          />
          {saveMiles.isError && (
            <Alert severity="error" sx={{ mt: 1.5 }}>{apiErrorMessage(saveMiles.error, 'The change could not be sent.')}</Alert>
          )}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setMilesScan(null)} disabled={saveMiles.isPending}>Cancel</Button>
          <Button variant="contained" onClick={() => saveMiles.mutate()} data-save-miles
            disabled={parseMiles(milesText) === null || saveMiles.isPending}>
            Send to HR
          </Button>
        </DialogActions>
      </Dialog>
    </Box>
  )
}

const formatMiles = (miles: number) => `${Number(miles).toLocaleString(undefined, { maximumFractionDigits: 1 })} mi`

export default MyAttendance
