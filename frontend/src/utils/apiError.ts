/**
 * The server's reason a request failed, as a sentence a person can act on.
 *
 * FastAPI answers a refused form with a list of field problems, like
 * `{loc: ['body', 'user_id'], type: 'missing'}`; those become
 * "Employee is required". A plain `detail` string is shown as it is.
 */
const FIELD_NAMES: Record<string, string> = {
  user_id: 'Employee',
  job_opening_id: 'Job opening',
  leave_type_id: 'Leave type',
  policy_id: 'Policy',
  candidate_id: 'Candidate',
  document_id: 'Document',
  scheduled_at: 'Date and time',
  expires_at: 'Expiry date',
  effective_from: 'Effective from',
  effective_date: 'Effective date',
  award_date: 'Award date',
  termination_date: 'Termination date',
  period_start: 'Period start',
  period_end: 'Period end',
  shift_start_time: 'Shift start',
  shift_end_time: 'Shift end',
  work_date: 'Date',
}

const fieldName = (loc: unknown): string => {
  const key = Array.isArray(loc) ? String(loc[loc.length - 1] ?? '') : ''
  if (!key || key === 'body') return ''
  return FIELD_NAMES[key] ?? key.replace(/_id$/, '').replace(/_/g, ' ').replace(/^./, c => c.toUpperCase())
}

export const apiErrorMessage = (error: any, fallback = 'Something went wrong. Try again.'): string => {
  const detail = error?.response?.data?.detail
  if (typeof detail === 'string' && detail.trim()) return detail
  if (Array.isArray(detail)) {
    const lines = detail.map((item: any) => {
      const name = fieldName(item?.loc)
      const message = String(item?.msg || '').replace(/^Value error,\s*/i, '')
      if (item?.type === 'missing') return name ? `${name} is required` : 'A required field is missing'
      if (/datetime|date_from|date_parsing|date_type/.test(String(item?.type))) return name ? `${name} is not a valid date` : message
      return name && !message.toLowerCase().startsWith(name.toLowerCase()) ? `${name}: ${message}` : message
    }).filter(Boolean)
    return [...new Set(lines)].join('. ') || fallback
  }
  if (!error?.response) return 'Could not reach the server. Check the connection and try again.'
  if (error.response.status >= 500) return 'The server could not save this. Try again, and tell support if it keeps happening.'
  return fallback
}
