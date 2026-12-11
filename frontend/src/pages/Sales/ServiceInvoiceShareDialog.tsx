import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Alert, Box, Button, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle,
  MenuItem, TextField, Typography,
} from '@mui/material'
import { toast } from 'react-toastify'
import { fetchServiceInvoiceShareOptions, shareServiceInvoice } from '@/api/serviceRequests'
import { fetchInspectionInvoiceShareOptions, shareInspectionInvoice } from '@/api/inspectionInvoiceLinks'
import { fetchCustomerInvoiceShareOptions, shareCustomerInvoice } from '@/api/customerInvoiceLinks'
import { fetchCustomerQuotationShareOptions, shareCustomerQuotation } from '@/api/customerQuotations'
import { fetchServiceQuotationShareOptions, shareServiceQuotation } from '@/api/serviceQuotationLinks'

export interface ServiceInvoiceShareTarget {
  invoiceId: number
  invoiceNumber: string
  channel: 'email' | 'link'
  /** Which invoice it is: a service invoice unless said otherwise. A quotation is a service or inspection quotation
   *  made before any request; a service quotation is one on a service request, sent once authorized. */
  kind?: 'service' | 'inspection' | 'sales' | 'rental' | 'quotation' | 'service-quotation'
}

const SHARE = {
  service: { options: fetchServiceInvoiceShareOptions, share: shareServiceInvoice },
  inspection: { options: fetchInspectionInvoiceShareOptions, share: shareInspectionInvoice },
  sales: {
    options: (id: number) => fetchCustomerInvoiceShareOptions('sales', id),
    share: (id: number, data: Parameters<typeof shareServiceInvoice>[1]) => shareCustomerInvoice('sales', id, data),
  },
  rental: {
    options: (id: number) => fetchCustomerInvoiceShareOptions('rental', id),
    share: (id: number, data: Parameters<typeof shareServiceInvoice>[1]) => shareCustomerInvoice('rental', id, data),
  },
  quotation: { options: fetchCustomerQuotationShareOptions, share: shareCustomerQuotation },
  'service-quotation': { options: fetchServiceQuotationShareOptions, share: shareServiceQuotation },
}
/** Another address: a sales or rental invoice can go to the customer on its agreement or quotation, not only to a facility user. */
const OTHER_ADDRESS = -1

const EMAIL_PATTERN = /^[^@\s]+@[^@\s]+\.[^@\s]+$/

const problem = (error: any, fallback: string) => {
  const detail = error?.response?.data?.detail
  return typeof detail === 'string' ? detail : fallback
}

/**
 * Send a service, inspection, sales or rental invoice by email, or copy its link
 * to send any other way. A service or inspection invoice: a facility with users,
 * confirm which one receives it; a facility with none, the sender is asked for
 * an address. A sales or rental invoice: the customer's address on its agreement
 * or quotation to start with, or one of the facility's users.
 */
const ServiceInvoiceShareDialog = ({ target, onClose }: { target: ServiceInvoiceShareTarget | null; onClose: () => void }) => {
  const queryClient = useQueryClient()
  const [userId, setUserId] = useState<number | ''>('')
  const [email, setEmail] = useState('')
  const [link, setLink] = useState('')
  const [copied, setCopied] = useState(false)
  const isEmail = target?.channel === 'email'
  const kind = target?.kind ?? 'service'
  const api = SHARE[kind]
  const anyAddress = kind === 'sales' || kind === 'rental' || kind === 'quotation'
  const noun = kind === 'quotation' || kind === 'service-quotation' ? 'quotation' : 'invoice'
  const Noun = noun === 'quotation' ? 'Quotation' : 'Invoice'

  const options = useQuery({
    queryKey: [`${kind}-invoice-share-options`, target?.invoiceId],
    queryFn: () => api.options(target!.invoiceId),
    enabled: Boolean(target && isEmail),
    staleTime: 0,
  })
  const recipients = options.data?.recipients ?? []
  const blocked = options.data && 'blocked' in options.data ? (options.data.blocked as string | null) : null
  // A sales or rental invoice may go to any address; a service or inspection one only to a facility user, when it has any.
  const hasUsers = recipients.length > 0 && !(anyAddress && userId === OTHER_ADDRESS)
  const chosen = recipients.find(person => person.user_id === userId)

  const refresh = () => {
    if (!target) return
    if (kind === 'quotation') {
      queryClient.invalidateQueries({ queryKey: ['customer-quotations'] })
      return
    }
    if (kind === 'inspection') {
      queryClient.invalidateQueries({ queryKey: ['billing-inspection-invoices'] })
      return
    }
    if (kind === 'service-quotation') {
      queryClient.invalidateQueries({ queryKey: ['billing-service-quotations'] })
      return
    }
    if (anyAddress) return // Nothing Billing shows of a sales or rental invoice changes.
    queryClient.invalidateQueries({ queryKey: ['service-invoice-document', target.invoiceId] })
    queryClient.invalidateQueries({ queryKey: ['billing-service-invoices'] })
  }

  const copy = async (value: string) => {
    try {
      await navigator.clipboard.writeText(value)
      setCopied(true)
      toast.success('Link copied')
    } catch {
      setCopied(false) // The link stays on screen to copy by hand.
    }
  }

  const issueLink = useMutation({
    mutationFn: () => api.share(target!.invoiceId, { channel: 'link' }),
    onSuccess: (result) => {
      setLink(result.share_url)
      refresh()
      void copy(result.share_url)
    },
  })

  const sendEmail = useMutation({
    mutationFn: () => api.share(target!.invoiceId, hasUsers
      ? { channel: 'email', recipient_user_id: Number(userId) }
      : { channel: 'email', email: email.trim() }),
    onSuccess: (result) => {
      toast.success(`${Noun} ${target?.invoiceNumber} sent to ${result.email}`)
      refresh()
      onClose()
    },
    onError: (error) => toast.error(problem(error, `The ${noun} could not be sent`)),
  })

  useEffect(() => {
    setLink('')
    setCopied(false)
    setEmail('')
    setUserId('')
    issueLink.reset()
    sendEmail.reset()
    if (target?.channel === 'link') issueLink.mutate()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [target])

  useEffect(() => {
    if (anyAddress && options.data && userId === '') {
      // The customer's own address first, when the agreement or quotation has one.
      const start = options.data.suggested_email || !recipients.length ? OTHER_ADDRESS : recipients[0].user_id
      setUserId(start)
      if (start === OTHER_ADDRESS && options.data.suggested_email && !email) setEmail(options.data.suggested_email)
      return
    }
    if (recipients.length && userId === '') setUserId(recipients[0].user_id)
    if (!recipients.length && options.data?.suggested_email && !email) setEmail(options.data.suggested_email)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [options.data])

  const emailValid = EMAIL_PATTERN.test(email.trim())

  return (
    <Dialog open={Boolean(target)} onClose={onClose} maxWidth="sm" fullWidth>
      <DialogTitle sx={{ fontWeight: 600 }}>
        {isEmail ? `Send ${Noun} via Email` : 'Copy Link'} · {target?.invoiceNumber}
      </DialogTitle>
      <DialogContent dividers>
        {!isEmail && (
          <Box sx={{ display: 'grid', gap: 1.5 }}>
            {issueLink.isPending && <CircularProgress size={24} />}
            {issueLink.isError && <Alert severity="error">{problem(issueLink.error, 'The link could not be created')}</Alert>}
            {link && (
              <>
                <Typography sx={{ color: '#475569' }}>
                  {copied ? 'The link is copied. Send it by text, chat or any other way.' : 'Copy this link and send it by text, chat or any other way.'}
                  {' '}{kind === 'quotation'
                    ? 'Anyone with it can view this quotation and save it as a PDF.'
                    : `Anyone with it can view this ${noun} and pay the balance, by card, ACH, MBMTS ACH or cheque.`} Nobody was emailed.
                </Typography>
                <TextField label={kind === 'quotation' ? 'Quotation link' : 'Payment link'} value={link} fullWidth InputProps={{ readOnly: true }} onFocus={event => event.target.select()} />
              </>
            )}
          </Box>
        )}
        {isEmail && (
          <Box sx={{ display: 'grid', gap: 1.5 }}>
            {options.isLoading && <CircularProgress size={24} />}
            {options.isError && <Alert severity="error">{problem(options.error, 'The recipients could not be loaded')}</Alert>}
            {blocked && <Alert severity="info">{blocked}</Alert>}
            {options.data && !blocked && anyAddress && recipients.length > 0 && (
              <TextField select label="Send to" value={userId} onChange={event => setUserId(Number(event.target.value))} fullWidth>
                {recipients.map(person => <MenuItem key={person.user_id} value={person.user_id}>{person.name} ({person.email})</MenuItem>)}
                <MenuItem value={OTHER_ADDRESS}>Another email address</MenuItem>
              </TextField>
            )}
            {options.data && !blocked && hasUsers && (
              <>
                {!anyAddress && recipients.length > 1 ? (
                  <TextField select label="Send to" value={userId} onChange={event => setUserId(Number(event.target.value))} fullWidth>
                    {recipients.map(person => <MenuItem key={person.user_id} value={person.user_id}>{person.name} ({person.email})</MenuItem>)}
                  </TextField>
                ) : null}
                <Typography sx={{ fontWeight: 700 }}>
                  Send this {noun} to {chosen?.name} at {chosen?.email}?
                </Typography>
              </>
            )}
            {options.data && !blocked && !hasUsers && (
              <>
                <Typography sx={{ fontWeight: 700 }}>
                  {anyAddress ? `Enter the email address to send the ${noun} to.` : `This facility has no user. Enter the email address to send the ${noun} to.`}
                </Typography>
                <TextField
                  autoFocus
                  type="email"
                  label="Email address"
                  value={email}
                  onChange={event => setEmail(event.target.value)}
                  error={Boolean(email.trim()) && !emailValid}
                  helperText={email.trim() && !emailValid ? 'Enter a valid email address' : ' '}
                  fullWidth
                />
              </>
            )}
          </Box>
        )}
      </DialogContent>
      <DialogActions sx={{ px: 3, py: 2 }}>
        <Button onClick={onClose}>{link ? 'Close' : 'Cancel'}</Button>
        {!isEmail && link && <Button variant="contained" onClick={() => void copy(link)} sx={{ fontWeight: 600 }}>Copy Link</Button>}
        {isEmail && options.data && !blocked && (
          <Button
            variant="contained"
            disabled={sendEmail.isPending || (hasUsers ? !chosen : !emailValid)}
            onClick={() => sendEmail.mutate()}
            sx={{ fontWeight: 600 }}
          >
            {hasUsers ? 'Confirm and Send' : `Send ${Noun}`}
          </Button>
        )}
      </DialogActions>
    </Dialog>
  )
}

export default ServiceInvoiceShareDialog
