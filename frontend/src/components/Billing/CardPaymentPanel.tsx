import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { Alert, Box, CircularProgress, Typography } from '@mui/material'
import { toast } from 'react-toastify'
import { fetchCardPayment, payByCard, type CardPaymentTarget } from '@/api/cardPayments'
import { cardChargeFor } from '@/utils/cardCharge'
import CardAmountField from './CardAmountField'
import CardChargeBreakdown from './CardChargeBreakdown'
import SquareCardCheckout, { clearSquarePaymentKey } from './SquareCardCheckout'

const money = (value?: string | number | null) =>
  `$${Number(value || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`

interface Props {
  target: CardPaymentTarget
  onPaid: () => void
}

/**
 * Pay an invoice or a service quotation by card through Square: an invoice in
 * full or in part, as with any other method; a quotation in full.
 *
 * The server says what is owed, the card processing fee on it and the total;
 * the payer sees all three before paying, Square charges the total, and the
 * server charges only if that is still what is owed. A retry after an
 * uncertain answer reuses its key, so it can never charge twice.
 */
const CardPaymentPanel = ({ target, onPaid }: Props) => {
  const query = useQuery({
    queryKey: ['card-payment', target.kind, target.id],
    queryFn: () => fetchCardPayment(target),
    staleTime: 0,
    gcTime: 0,
    retry: false,
  })
  const data = query.data
  // null until edited: the whole balance, as it is now.
  const [amount, setAmount] = useState<string | null>(null)
  const typed = amount ?? data?.balance_due ?? ''
  const part = data && target.kind !== 'quotation'
    ? cardChargeFor(typed, data.balance_due, data.card_fee_percent, data.card_fee_label)
    : null
  const charge = part ? part.charge : data
  const scope = charge ? `${target.kind}-${target.number}-${charge.charge_amount}` : ''
  const square = data?.square_payment

  const pay = useMutation({
    mutationFn: ({ sourceId, idempotencyKey }: { sourceId: string; idempotencyKey: string }) => (
      payByCard(target, {
        source_id: sourceId,
        idempotency_key: idempotencyKey,
        charge_amount: charge!.charge_amount,
        ...(part?.partial ? { amount: typed.trim() } : {}),
      })
    ),
    onSuccess: () => {
      clearSquarePaymentKey(scope)
      toast.success(`Payment completed: ${money(charge?.charge_amount)} charged by card. The invoice and ledger are updated.`)
      onPaid()
    },
    onError: (error: any) => {
      const detail = error.response?.data?.detail
      const message = typeof detail === 'string' ? detail : error.message || 'Square could not complete the payment'
      if (/has changed/i.test(message)) {
        // Nothing was charged: show the new amount and start a fresh payment.
        clearSquarePaymentKey(scope)
        void query.refetch()
      } else if (!(error.response?.status === 409 || /pending|verif|processed/i.test(message))) {
        // Declined: nothing was charged, so the next card gets a fresh key. An
        // uncertain result keeps its key, so a retry can never charge twice.
        clearSquarePaymentKey(scope)
      }
      toast.error(message)
    },
  })

  if (query.isLoading) {
    return <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}><CircularProgress size={20} /><Typography sx={{ color: '#64748B' }}>Loading the card payment…</Typography></Box>
  }
  if (query.isError || !data || !charge) {
    const problem = (query.error as any)?.response?.data?.detail
    return <Alert severity="error">{typeof problem === 'string' ? problem : 'This cannot be paid by card right now.'}</Alert>
  }

  return (
    <Box sx={{ display: 'grid', gap: 2 }} data-card-payment>
      {part && <CardAmountField value={typed} onChange={setAmount} balance={data.balance_due} problem={part.problem} disabled={pay.isPending} />}
      <CardChargeBreakdown charge={charge} baseLabel={part?.partial ? 'Amount paid now' : undefined} />
      {data.can_pay && square?.application_id && square.location_id ? (
        <SquareCardCheckout
          applicationId={square.application_id}
          locationId={square.location_id}
          sdkUrl={square.sdk_url}
          amount={Number(charge.charge_amount)}
          currency={square.currency}
          payerName={data.payer_name}
          payerEmail={data.payer_email}
          processing={pay.isPending}
          disabled={Boolean(part?.problem)}
          idempotencyScope={scope}
          submitLabel={`Pay ${money(charge.charge_amount)} by card`}
          onPaymentToken={(sourceId, idempotencyKey) => pay.mutate({ sourceId, idempotencyKey })}
        />
      ) : (
        <Alert severity="info">Card payment is not available right now. Square is not set up.</Alert>
      )}
    </Box>
  )
}

export default CardPaymentPanel
