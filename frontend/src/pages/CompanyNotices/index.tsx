/**
 * Policies and notices, as an employee sees them.
 *
 * Everything HR sets as policy, in one place an employee can read:
 * - notices HR publishes (Organization > Announcements),
 * - company policy documents (HR Documents of the type "Company policy"),
 *   with "I have read this" where HR asks for an acknowledgment,
 * - attendance policies, with the one that applies to this person marked,
 * - leave allowances per leave type,
 * - this year's holidays.
 *
 * Reads /hr/company/notices and /hr/company/policies, which are gated on the
 * company-policies module rather than on hr.
 */
import { PageHeader } from '@/components/ui'
import PoliciesHeaderIcon from '@mui/icons-material/PolicyOutlined'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Alert, Box, Button, Chip, CircularProgress, Divider, Paper, Stack, Tab, Tabs, Typography,
} from '@mui/material'
import PushPinIcon from '@mui/icons-material/PushPin'
import CampaignIcon from '@mui/icons-material/Campaign'
import DownloadIcon from '@mui/icons-material/Download'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import { toast } from 'react-toastify'

import {
  acknowledgeCompanyPolicy, downloadCompanyPolicy, fetchCompanyNotices, fetchCompanyPolicies,
  type CompanyAttendancePolicy,
} from '@/api/hr'
import { apiErrorMessage } from '@/utils/apiError'
import { localIsoDate } from '@/utils/localDate'

const PRIORITY: Record<string, { label: string; color: 'default' | 'info' | 'warning' | 'error' }> = {
  low:    { label: 'Low',    color: 'default' },
  normal: { label: 'Notice', color: 'info' },
  high:   { label: 'High',   color: 'warning' },
  urgent: { label: 'Urgent', color: 'error' },
}

/** Timestamps arrive as naive UTC; mark them so the browser localises them. */
const asUtc = (value: string) =>
  /[zZ]|[+-]\d{2}:?\d{2}$/.test(value) ? value : `${value}Z`

const published = (value?: string | null) => {
  if (!value) return ''
  return new Date(asUtc(value)).toLocaleString('en-US', {
    month: 'short', day: 'numeric', year: 'numeric', hour: '2-digit', minute: '2-digit',
  })
}

/** A calendar date ("2026-12-25") as the day it is, wherever the reader is. */
const calendarDay = (value?: string | null, withWeekday = false) => {
  if (!value) return ''
  const day = new Date(`${value.slice(0, 10)}T00:00:00`)
  return day.toLocaleDateString('en-US', { ...(withWeekday ? { weekday: 'short' } : {}), month: 'short', day: 'numeric', year: 'numeric' })
}

/** "09:00" as 9:00 AM. */
const clock = (value?: string | null) => {
  if (!value) return ''
  const [h, m] = value.split(':').map(Number)
  const suffix = h >= 12 ? 'PM' : 'AM'
  return `${((h + 11) % 12) + 1}:${String(m).padStart(2, '0')} ${suffix}`
}

const STRIKE: Record<string, string> = {
  none: 'flagged for HR, no deduction',
  half_day: 'half a day is deducted',
  full_day: 'a full day is deducted',
}

const SECTIONS = ['Notices', 'Company policies', 'Attendance', 'Leave', 'Holidays'] as const

function Empty({ text }: { text: string }) {
  return (
    <Paper variant="outlined" sx={{ p: 4, textAlign: 'center' }}>
      <Typography color="text.secondary">{text}</Typography>
    </Paper>
  )
}

function Failed({ what, error }: { what: string; error: unknown }) {
  return <Alert severity="error" sx={{ mb: 2 }}>{what} could not be loaded. {apiErrorMessage(error, '')}</Alert>
}

function AttendanceRules({ policy }: { policy: CompanyAttendancePolicy }) {
  const rows: Array<[string, string]> = [
    ['Working hours', policy.shift_start_time && policy.shift_end_time
      ? `${clock(policy.shift_start_time)} to ${clock(policy.shift_end_time)} (${policy.timezone})`
      : `No fixed start or end (${policy.timezone})`],
    ['Full day', `${policy.work_hours_per_day} hours${policy.break_minutes ? ` of work + a ${policy.break_minutes}-minute break` : ''}, ${policy.work_days_per_week} days a week`],
    ['Late arrival', `More than ${policy.late_arrival_grace_minutes} minutes after the start`],
    ['Early departure', `More than ${policy.early_departure_grace_minutes} minutes before the end`],
    ['Repeated lateness', `${policy.consecutive_late_limit} late days in a row: ${STRIKE[policy.late_strike_action] ?? policy.late_strike_action}`],
    ['Overtime', policy.overtime_rate_per_hour
      ? `After ${policy.overtime_threshold} hours, at $${policy.overtime_rate_per_hour.toFixed(2)} an hour`
      : `After ${policy.overtime_threshold} hours`],
    ['Weekends and holidays', 'Work on these days counts once HR approves it'],
  ]
  return (
    <Box component="dl" sx={{ m: 0, display: 'grid', gridTemplateColumns: { xs: '1fr', sm: '190px 1fr' }, columnGap: 2, rowGap: 1 }}>
      {rows.map(([term, detail]) => (
        <Box key={term} sx={{ display: 'contents' }}>
          <Typography component="dt" variant="body2" sx={{ fontWeight: 700, color: 'text.secondary' }}>{term}</Typography>
          <Typography component="dd" variant="body2" sx={{ m: 0 }}>{detail}</Typography>
        </Box>
      ))}
    </Box>
  )
}

const CompanyNotices = () => {
  const qc = useQueryClient()
  const [section, setSection] = useState(0)
  const noticesQ = useQuery({ queryKey: ['company-notices'], queryFn: () => fetchCompanyNotices() })
  const policiesQ = useQuery({ queryKey: ['company-policies'], queryFn: fetchCompanyPolicies })
  const acknowledge = useMutation({
    mutationFn: acknowledgeCompanyPolicy,
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['company-policies'] }); toast.success('Thank you. HR can see you have read it.') },
    onError: (error: unknown) => toast.error(apiErrorMessage(error)),
  })

  const notices: any[] = Array.isArray(noticesQ.data) ? noticesQ.data : (noticesQ.data as any)?.items ?? []
  const policies = policiesQ.data
  const toAcknowledge = (policies?.documents ?? []).filter(d => d.requires_acknowledgment && !d.acknowledged_at).length
  const mine = policies?.attendance_policies.find(p => p.is_mine)
  const others = (policies?.attendance_policies ?? []).filter(p => !p.is_mine)
  const today = localIsoDate()

  return (
    <Box>
      <PageHeader
        title="Policies & Notices"
        subtitle="Everything HR has published: notices, company policies, your attendance rules, leave allowances and holidays"
        icon={<PoliciesHeaderIcon />}
      />

      <Tabs value={section} onChange={(_, v) => setSection(v)} variant="scrollable" allowScrollButtonsMobile sx={{ mb: 2 }} aria-label="Policies and notices">
        {SECTIONS.map((label, index) => (
          <Tab
            key={label}
            label={index === 1 && toAcknowledge > 0 ? `${label} (${toAcknowledge} to read)` : label}
          />
        ))}
      </Tabs>

      {section === 0 && (
        <>
          {noticesQ.isError && <Failed what="Notices" error={noticesQ.error} />}
          {noticesQ.isLoading && <Box sx={{ display: 'flex', justifyContent: 'center', p: 4 }}><CircularProgress /></Box>}
          {!noticesQ.isLoading && !noticesQ.isError && !notices.length && (
            <Paper variant="outlined" sx={{ p: 5, textAlign: 'center' }}>
              <CampaignIcon sx={{ fontSize: 42, color: 'text.disabled' }} />
              <Typography color="text.secondary" sx={{ mt: 1 }}>Nothing has been published for you yet.</Typography>
            </Paper>
          )}
          <Stack spacing={2}>
            {notices.map((notice: any) => {
              const priority = PRIORITY[notice.priority] ?? PRIORITY.normal
              return (
                <Paper key={notice.id} variant="outlined" sx={{ p: 2.5, borderLeft: '4px solid', borderLeftColor: notice.is_pinned ? '#6366F1' : 'divider' }}>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap', mb: 0.5 }}>
                    {notice.is_pinned && <PushPinIcon sx={{ fontSize: 16, color: '#6366F1' }} />}
                    <Typography variant="h6" fontWeight={600} sx={{ flexGrow: 1 }}>{notice.title}</Typography>
                    <Chip label={priority.label} size="small" color={priority.color} variant="outlined" />
                  </Box>
                  <Typography variant="caption" color="text.secondary">
                    {notice.author?.full_name ? `${notice.author.full_name} · ` : ''}
                    {published(notice.published_at || notice.created_at)}
                  </Typography>
                  <Divider sx={{ my: 1.5 }} />
                  <Typography variant="body2" sx={{ whiteSpace: 'pre-wrap' }}>{notice.content}</Typography>
                  {notice.expires_at && (
                    <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1.5 }}>
                      Applies until {published(notice.expires_at)}
                    </Typography>
                  )}
                </Paper>
              )
            })}
          </Stack>
        </>
      )}

      {section > 0 && policiesQ.isError && <Failed what="Policies" error={policiesQ.error} />}
      {section > 0 && policiesQ.isLoading && <Box sx={{ display: 'flex', justifyContent: 'center', p: 4 }}><CircularProgress /></Box>}

      {section === 1 && policies && (
        policies.documents.length ? (
          <Stack spacing={2}>
            {policies.documents.map(doc => (
              <Paper key={doc.id} variant="outlined" sx={{ p: 2.5 }}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
                  <Typography variant="h6" fontWeight={600} sx={{ flexGrow: 1 }}>{doc.title}</Typography>
                  {doc.category && <Chip size="small" label={doc.category} variant="outlined" />}
                  {doc.version && <Chip size="small" label={`Version ${doc.version}`} variant="outlined" />}
                </Box>
                {doc.description && <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>{doc.description}</Typography>}
                {doc.content && (
                  <>
                    <Divider sx={{ my: 1.5 }} />
                    <Typography variant="body2" sx={{ whiteSpace: 'pre-wrap' }}>{doc.content}</Typography>
                  </>
                )}
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, flexWrap: 'wrap', mt: 2 }}>
                  {doc.has_file && (
                    <Button size="small" variant="outlined" startIcon={<DownloadIcon />}
                      onClick={() => downloadCompanyPolicy(doc.id, doc.file_name).catch(e => toast.error(apiErrorMessage(e, 'The file could not be downloaded')))}>
                      Download {doc.file_name || 'file'}
                    </Button>
                  )}
                  {doc.requires_acknowledgment && (doc.acknowledged_at ? (
                    <Chip color="success" icon={<CheckCircleIcon />} label={`You read this on ${published(doc.acknowledged_at)}`} />
                  ) : (
                    <Button size="small" variant="contained" disabled={acknowledge.isPending} onClick={() => acknowledge.mutate(doc.id)}>
                      I have read this
                    </Button>
                  ))}
                  {doc.expires_at && <Typography variant="caption" color="text.secondary">In force until {calendarDay(doc.expires_at)}</Typography>}
                </Box>
              </Paper>
            ))}
          </Stack>
        ) : <Empty text="HR has not published any company policies yet." />
      )}

      {section === 2 && policies && (
        policies.attendance_policies.length ? (
          <Stack spacing={2}>
            {mine && (
              <Paper variant="outlined" sx={{ p: 2.5, borderColor: 'primary.main' }}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1.5, flexWrap: 'wrap' }}>
                  <Typography variant="h6" fontWeight={600} sx={{ flexGrow: 1 }}>{mine.name}</Typography>
                  <Chip size="small" color="primary" label="Applies to you" />
                </Box>
                {mine.description && <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{mine.description}</Typography>}
                <AttendanceRules policy={mine} />
              </Paper>
            )}
            {others.map(policy => (
              <Paper key={policy.id} variant="outlined" sx={{ p: 2.5 }}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1.5, flexWrap: 'wrap' }}>
                  <Typography variant="h6" fontWeight={600} sx={{ flexGrow: 1 }}>{policy.name}</Typography>
                  {policy.is_default && <Chip size="small" variant="outlined" label="Company default" />}
                </Box>
                {policy.description && <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{policy.description}</Typography>}
                <AttendanceRules policy={policy} />
              </Paper>
            ))}
          </Stack>
        ) : <Empty text="HR has not set attendance policies yet." />
      )}

      {section === 3 && policies && (
        policies.leave_types.length ? (
          <Paper variant="outlined">
            {policies.leave_types.map((type, index) => (
              <Box key={type.id} sx={{ p: 2, borderTop: index ? '1px solid' : 'none', borderColor: 'divider', display: 'flex', gap: 2, alignItems: 'flex-start', flexWrap: 'wrap' }}>
                <Box sx={{ width: 10, height: 10, borderRadius: '50%', bgcolor: type.color || 'primary.main', mt: 0.8, flexShrink: 0 }} />
                <Box sx={{ flex: '1 1 220px', minWidth: 0 }}>
                  <Typography fontWeight={600}>{type.name}</Typography>
                  {type.description && <Typography variant="body2" color="text.secondary">{type.description}</Typography>}
                </Box>
                <Box sx={{ textAlign: { xs: 'left', sm: 'right' }, flex: '0 0 auto' }}>
                  <Typography fontWeight={600}>{type.max_days_per_year > 0 ? `${type.max_days_per_year} days a year` : 'No yearly limit'}</Typography>
                  <Typography variant="body2" color="text.secondary">
                    {type.is_paid ? 'Paid' : 'Unpaid'}
                    {type.carry_forward_days > 0 ? ` · up to ${type.carry_forward_days} days carry into next year` : ''}
                  </Typography>
                </Box>
              </Box>
            ))}
          </Paper>
        ) : <Empty text="HR has not set up leave types yet." />
      )}

      {section === 4 && policies && (
        policies.holidays.length ? (
          <Paper variant="outlined">
            {policies.holidays.map((holiday, index) => (
              <Box key={holiday.id} sx={{ p: 2, borderTop: index ? '1px solid' : 'none', borderColor: 'divider', display: 'flex', gap: 2, alignItems: 'center', flexWrap: 'wrap', opacity: holiday.date < today ? 0.55 : 1 }}>
                <Typography sx={{ fontWeight: 600, minWidth: 150 }}>{calendarDay(holiday.date, true)}</Typography>
                <Typography sx={{ flex: '1 1 160px' }}>{holiday.name}</Typography>
                {holiday.type && <Chip size="small" variant="outlined" label={holiday.type === 'optional' ? 'Optional' : holiday.type === 'company' ? 'Company' : 'Public'} />}
              </Box>
            ))}
          </Paper>
        ) : <Empty text="No holidays have been set for this year." />
      )}
    </Box>
  )
}

export default CompanyNotices
