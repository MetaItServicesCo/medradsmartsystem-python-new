/**
 * What a customer sees through a service or inspection quotation's link,
 * without signing in: the quotation, to print or download as a PDF, and to
 * accept or ask for changes. Nothing else.
 */
import { useState } from 'react'
import { useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Alert, Box, Button, Card, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, TextField, Typography,
} from '@mui/material'
import CheckCircleOutlineIcon from '@mui/icons-material/CheckCircleOutline'
import DownloadOutlinedIcon from '@mui/icons-material/DownloadOutlined'
import EditNoteOutlinedIcon from '@mui/icons-material/EditNoteOutlined'
import PrintIcon from '@mui/icons-material/Print'
import { toast } from 'react-toastify'
import {
  acceptPublicCustomerQuotation, fetchPublicCustomerQuotation, requestPublicCustomerQuotationChanges, type QuotationDocument,
} from '@/api/customerQuotations'
import ServiceInvoiceFrame from '@/components/Billing/ServiceInvoiceFrame'
import { asUtc } from '@/utils/attendanceTime'
import { downloadQuotationPdf, quotationHtml } from '@/utils/customerQuotationDocument'
import { printHtmlDocument } from '@/utils/printHtmlDocument'

const Notice = ({ children }: { children: React.ReactNode }) => (
  <Box sx={{ height: '100dvh', overflowY: 'auto', display: 'grid', placeItems: 'center', bgcolor: '#F1F5F9', p: 2 }}>
    <Card sx={{ p: 4, maxWidth: 480, borderRadius: '18px', textAlign: 'center' }}>{children}</Card>
  </Box>
)

const money = (amount: string) => `$${Number(amount || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
// As the server checks it (service_invoice_portal.EMAIL_PATTERN), the same as LinkPaymentReportDialog.
const EMAIL_PATTERN = /^[^@\s,;:<>()[\]"\\]+@[^@\s,;:<>()[\]"\\]+\.[^@\s,;:<>()[\]"\\]+$/
const answeredOn = (value: string | null | undefined) => (value ? new Date(asUtc(value)).toLocaleDateString('en-US') : '')
// Valid until is a calendar day, not a UTC midnight.
const calendarDay = (value: string | null) => (value ? new Date(`${value}T00:00:00`).toLocaleDateString('en-US') : '')

type Answer = 'accept' | 'changes'

/** Accept the quotation, or ask for changes, giving a name and an email. */
const AnswerDialog = ({ token, quotation, answer, onClose }: {
  token: string
  quotation: QuotationDocument
  answer: Answer | null
  onClose: () => void
}) => {
  const queryClient = useQueryClient()
  const [name, setName] = useState(quotation.customer_name || '')
  const [email, setEmail] = useState(quotation.customer_email || '')
  const [message, setMessage] = useState('')
  const [tried, setTried] = useState(false)
  const accepting = answer === 'accept'
  const nameProblem = !name.trim()
  const emailProblem = !EMAIL_PATTERN.test(email.trim())
  const messageProblem = !accepting && !message.trim()
  const send = useMutation({
    mutationFn: () => (accepting
      ? acceptPublicCustomerQuotation(token, { name: name.trim(), email: email.trim() })
      : requestPublicCustomerQuotationChanges(token, { name: name.trim(), email: email.trim(), message: message.trim() })),
    onSuccess: saved => {
      queryClient.setQueryData(['public-customer-quotation', token], saved)
      toast.success(accepting ? 'Thank you. The quotation is accepted.' : 'Thank you. Your request has been sent.')
      onClose()
    },
  })
  const submit = () => {
    setTried(true)
    if (nameProblem || emailProblem || messageProblem) return
    send.mutate()
  }
  const detail = (send.error as any)?.response?.data?.detail
  return (
    <Dialog open={Boolean(answer)} onClose={send.isPending ? undefined : onClose} maxWidth="sm" fullWidth PaperProps={{ sx: { borderRadius: '18px' } }}>
      <DialogTitle sx={{ fontWeight: 600 }}>{accepting ? 'Accept quotation' : 'Request changes'}</DialogTitle>
      <DialogContent sx={{ display: 'grid', gap: 1, pt: '8px !important' }}>
        <Typography sx={{ color: '#475569', mb: 1 }}>
          {accepting
            ? `You are accepting quotation ${quotation.quotation_number} for ${money(quotation.total_amount)}.`
            : `Tell us what you would like changed on quotation ${quotation.quotation_number}, and we will send you an updated one.`}
        </Typography>
        {send.isError && <Alert severity="error" sx={{ mb: 1 }}>{typeof detail === 'string' ? detail : 'Your answer could not be sent. Please try again.'}</Alert>}
        <TextField size="small" required label="Your name" value={name} onChange={e => setName(e.target.value)}
          error={tried && nameProblem} helperText={tried && nameProblem ? 'Enter your name' : ' '} inputProps={{ maxLength: 200 }} />
        <TextField size="small" required type="email" label="Your email" value={email} onChange={e => setEmail(e.target.value)}
          error={tried && emailProblem} helperText={tried && emailProblem ? 'Enter a valid email address' : ' '} inputProps={{ maxLength: 320 }} />
        {!accepting && (
          <TextField required multiline minRows={4} maxRows={12} label="Changes you would like" value={message} onChange={e => setMessage(e.target.value)}
            error={tried && messageProblem} helperText={tried && messageProblem ? 'Tell us what you would like changed' : ' '} inputProps={{ maxLength: 5000 }} />
        )}
      </DialogContent>
      <DialogActions sx={{ px: 3, pb: 2.5 }}>
        <Button onClick={onClose} disabled={send.isPending}>Cancel</Button>
        <Button variant="contained" onClick={submit} disabled={send.isPending} sx={{ fontWeight: 600, borderRadius: '12px' }}>
          {send.isPending ? <CircularProgress size={18} sx={{ color: '#fff' }} /> : accepting ? 'Accept quotation' : 'Send request'}
        </Button>
      </DialogActions>
    </Dialog>
  )
}

const PublicQuotation = () => {
  const { token = '' } = useParams()
  const [downloading, setDownloading] = useState(false)
  const [answer, setAnswer] = useState<Answer | null>(null)
  const quotationQ = useQuery({
    queryKey: ['public-customer-quotation', token],
    queryFn: () => fetchPublicCustomerQuotation(token),
    retry: false,
  })

  if (quotationQ.isLoading) return <Notice><CircularProgress /></Notice>
  if (quotationQ.isError || !quotationQ.data) {
    const detail = (quotationQ.error as any)?.response?.data?.detail
    return (
      <Notice>
        <Typography sx={{ fontWeight: 600, fontSize: 18, mb: 1 }}>This quotation is not available</Typography>
        <Typography sx={{ color: '#475569' }}>{typeof detail === 'string' ? detail : 'Please check the link, or ask for a new one.'}</Typography>
      </Notice>
    )
  }

  const quotation = quotationQ.data
  const accepted = quotation.response_status === 'accepted'
  const html = quotationHtml(quotation)
  const title = `Quotation ${quotation.quotation_number}`
  const download = async () => {
    setDownloading(true)
    try {
      await downloadQuotationPdf(quotation)
    } catch {
      toast.error('The PDF could not be made. Use Print and save as PDF instead.')
    } finally {
      setDownloading(false)
    }
  }

  return (
    // The app's body does not scroll, so this page scrolls itself.
    <Box sx={{ height: '100dvh', overflowY: 'auto', WebkitOverflowScrolling: 'touch', bgcolor: '#F1F5F9', p: { xs: 1, sm: 3 } }}>
      <Box sx={{ maxWidth: 960, mx: 'auto', display: 'grid', gap: 2 }}>
        <Card sx={{ p: 2, borderRadius: '16px', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 2, flexWrap: 'wrap' }}>
          <Box>
            <Typography sx={{ fontWeight: 600 }}>{title}</Typography>
            <Typography sx={{ color: '#475569' }}>Total {money(quotation.total_amount)}</Typography>
          </Box>
          <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
            <Button startIcon={<PrintIcon />} onClick={() => printHtmlDocument(title, html)} sx={{ fontWeight: 600 }}>Print</Button>
            {/* The main button, unless Accept is offered. */}
            <Button variant={accepted || quotation.expired ? 'contained' : 'text'} startIcon={<DownloadOutlinedIcon />} disabled={downloading}
              onClick={() => void download()} sx={{ fontWeight: 600, borderRadius: '12px' }}>
              {downloading ? 'Preparing...' : 'Download PDF'}
            </Button>
            {!accepted && (
              <Button variant="outlined" startIcon={<EditNoteOutlinedIcon />} onClick={() => setAnswer('changes')} sx={{ fontWeight: 600, borderRadius: '12px' }}>
                Request changes
              </Button>
            )}
            {!accepted && !quotation.expired && (
              <Button variant="contained" startIcon={<CheckCircleOutlineIcon />} onClick={() => setAnswer('accept')} sx={{ fontWeight: 600, borderRadius: '12px' }}>
                Accept quotation
              </Button>
            )}
          </Box>
        </Card>
        {accepted && (
          <Alert severity="success" sx={{ borderRadius: '14px' }}>
            Accepted by {quotation.response_name} on {answeredOn(quotation.responded_at)}. Our team has been told.
          </Alert>
        )}
        {quotation.response_status === 'changes_requested' && (
          <Alert severity="info" sx={{ borderRadius: '14px', '& .MuiAlert-message': { minWidth: 0 } }}>
            You asked for changes on {answeredOn(quotation.responded_at)}. We will send you an updated quotation.
            {!quotation.expired && ' You can still accept this one as it is.'}
            <Typography component="div" sx={{ mt: 0.75, whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', fontStyle: 'italic' }}>
              {quotation.response_message}
            </Typography>
          </Alert>
        )}
        {!accepted && quotation.expired && (
          <Alert severity="warning" sx={{ borderRadius: '14px' }}>
            This quotation expired on {calendarDay(quotation.valid_until)} and can no longer be accepted. Request changes to ask for an updated one.
          </Alert>
        )}
        <Card sx={{ borderRadius: '16px', overflow: 'hidden' }}>
          <ServiceInvoiceFrame html={html} title={title} />
        </Card>
      </Box>
      {/* Keyed so each opening starts from the quotation's own name and email. */}
      <AnswerDialog key={answer ?? 'closed'} token={token} quotation={quotation} answer={answer} onClose={() => setAnswer(null)} />
    </Box>
  )
}

export default PublicQuotation
