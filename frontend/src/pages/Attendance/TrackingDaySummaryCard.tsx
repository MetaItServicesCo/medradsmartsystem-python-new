import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Box, Button, CircularProgress, Typography } from '@mui/material'
import AutoAwesomeOutlinedIcon from '@mui/icons-material/AutoAwesomeOutlined'
import { writeTrackingDaySummary, type TrackingPersonDay } from '@/api/tracking'
import { formatMinutes } from './TrackingDayDialog'

interface Props {
  userId: number
  date: string
  tz: string
  day: TrackingPersonDay
  queryKey: unknown[]
}

const CATEGORY_LABELS: Record<string, string> = {
  development: 'Development',
  communication: 'Communication',
  meetings: 'Meetings',
  research: 'Research',
  documentation: 'Documentation',
  admin: 'Admin',
  idle: 'Idle',
  locked: 'Locked',
  offline: 'Offline',
  uncategorized: 'Other',
}

const errorText = (error: unknown) => {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  return typeof detail === 'string' ? detail : 'The AI summary could not be written just now. Try again in a minute.'
}

/**
 * Claude's plain account of the day's desktop activity, as Tracker wrote it.
 * Written the first time a finished day is opened; it only describes the
 * activity below and never judges it. Tracking never affects pay.
 */
const TrackingDaySummaryCard = ({ userId, date, tz, day, queryKey }: Props) => {
  const queryClient = useQueryClient()
  const summary = day.summary
  const stillOpen = day.shifts.some((shift) => shift.open)
  const hasActivity = day.blocks.length > 0
  const writeAndKeep = async () => {
    const written = await writeTrackingDaySummary(userId, date, tz)
    // Put it into the day already loaded, rather than reloading the day (each load is audited).
    queryClient.setQueryData<TrackingPersonDay>(queryKey, (old) => (old ? { ...old, summary: written } : old))
    return written
  }
  // A finished day with activity and no summary yet gets one, once (a query, so it is never sent twice).
  const auto = useQuery({
    queryKey: ['tracking-day-summary-auto', userId, date, tz],
    queryFn: writeAndKeep,
    enabled: !summary && !stillOpen && hasActivity && day.summary_enabled,
    staleTime: Infinity,
    retry: false,
    refetchOnWindowFocus: false,
  })
  const regenerate = useMutation({ mutationFn: writeAndKeep })
  const busy = regenerate.isPending || auto.isFetching
  const failure = regenerate.error || auto.error

  if (!hasActivity) return null
  if (!day.summary_enabled) {
    return (
      <Typography sx={{ color: '#9CA3AF', fontSize: '0.8rem' }} data-ai-summary-off>
        AI summaries are switched off on this server.
      </Typography>
    )
  }
  const stale = summary && (summary.block_count !== day.blocks.length || summary.minutes !== day.totals.minutes)

  return (
    <Box sx={{ border: '1px solid #E4E0F5', borderRadius: '14px', p: 2, bgcolor: '#FBFAFF' }} data-ai-summary>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1, flexWrap: 'wrap' }}>
        <AutoAwesomeOutlinedIcon sx={{ fontSize: 18, color: '#6550BD' }} />
        <Typography sx={{ fontWeight: 600, color: '#1E1B4B' }}>AI summary</Typography>
        <Box sx={{ flex: 1 }} />
        {(summary || stillOpen || failure) && (
          <Button size="small" onClick={() => regenerate.mutate()} disabled={busy} data-ai-summary-write
            startIcon={busy ? <CircularProgress size={14} /> : undefined}>
            {summary ? 'Regenerate' : stillOpen ? 'Summarise so far' : 'Try again'}
          </Button>
        )}
      </Box>

      {busy && !summary && (
        <Typography sx={{ color: '#6B7280', fontSize: '0.875rem' }}>Writing the summary...</Typography>
      )}
      {failure && !busy && (
        <Typography sx={{ color: '#B91C1C', fontSize: '0.875rem', mb: summary ? 1 : 0 }}>{errorText(failure)}</Typography>
      )}
      {!summary && !busy && !failure && stillOpen && (
        <Typography sx={{ color: '#6B7280', fontSize: '0.875rem' }}>
          Written once they check out. You can have it summarise the shift so far.
        </Typography>
      )}

      {summary && (
        <Box sx={{ display: 'grid', gap: 1.5 }}>
          <Typography sx={{ fontSize: '0.925rem', color: '#1F2937', lineHeight: 1.55 }} data-ai-summary-text>{summary.summary}</Typography>
          {summary.entries.length > 0 && (
            <Box sx={{ display: 'grid', gap: 0.75 }}>
              {summary.entries.map((entry, index) => (
                <Box key={`${entry.start}-${index}`} sx={{
                  display: 'grid', gridTemplateColumns: { xs: '1fr', sm: '110px 130px 1fr 60px' }, gap: 1.5, alignItems: 'baseline',
                }} data-ai-summary-entry>
                  <Typography sx={{ fontSize: '0.8rem', color: '#4B5563', whiteSpace: 'nowrap' }}>{entry.start}-{entry.end}</Typography>
                  <Typography sx={{ fontSize: '0.8rem', fontWeight: 600, color: '#4E3D9E' }}>{CATEGORY_LABELS[entry.category] || 'Other'}</Typography>
                  <Typography sx={{ fontSize: '0.85rem', color: entry.confidence === 'low' ? '#6B7280' : '#1F2937' }}>
                    {entry.description}
                    {entry.confidence === 'low' && <Box component="span" sx={{ color: '#9CA3AF' }}> (not certain)</Box>}
                  </Typography>
                  <Typography sx={{ fontSize: '0.8rem', color: '#4B5563', textAlign: { sm: 'right' } }}>{formatMinutes(entry.minutes)}</Typography>
                </Box>
              ))}
            </Box>
          )}
          {summary.not_captured.length > 0 && (
            <Typography sx={{ fontSize: '0.8rem', color: '#6B7280' }}>
              Not visible to the desktop app: {summary.not_captured.join(', ')}.
            </Typography>
          )}
          <Typography sx={{ fontSize: '0.75rem', color: '#9CA3AF' }} data-ai-summary-meta>
            {stale ? 'New activity has arrived since this was written. ' : ''}
            Written by AI from the activity below, which stays the record. It does not affect pay.
          </Typography>
        </Box>
      )}
    </Box>
  )
}

export default TrackingDaySummaryCard
