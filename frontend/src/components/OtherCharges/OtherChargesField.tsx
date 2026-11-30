import { useEffect, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  Checkbox,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControlLabel,
  IconButton,
  InputAdornment,
  MenuItem,
  TextField,
  Tooltip,
  Typography,
} from '@mui/material'
import AddIcon from '@mui/icons-material/Add'
import DeleteOutlineIcon from '@mui/icons-material/DeleteOutline'

import { NumericField } from '@/components/NumericField'
import {
  MAX_OTHER_CHARGES,
  OTHER_CHARGE_BILL_ON,
  OTHER_CHARGE_LABEL_MAX,
  billOnLabel,
  newOtherCharge,
  otherChargesProblem,
  otherChargesTotal,
  type OtherCharge,
  type OtherChargeBillOn,
} from '@/utils/otherCharges'

const money = (value: number) => `$${value.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`

interface OtherChargesFieldProps {
  /** What the charges belong to, for the dialog title and labels ("Monitor MX-400"). */
  lineLabel: string
  charges: OtherCharge[] | undefined
  onChange: (charges: OtherCharge[]) => void
  /** Rental items also say which invoice bills each charge. */
  rental?: boolean
  readOnly?: boolean
}

/**
 * The "Others" cell of a line: a button that shows what is there ("Add", or
 * "2 · $75.00") and opens the charges to add, rename, price and remove.
 */
export const OtherChargesField = ({ lineLabel, charges, onChange, rental = false, readOnly = false }: OtherChargesFieldProps) => {
  const [open, setOpen] = useState(false)
  const [draft, setDraft] = useState<OtherCharge[]>([])
  const [tried, setTried] = useState(false)
  const list = charges || []
  const { total } = otherChargesTotal(list)

  useEffect(() => {
    if (open) {
      setDraft(list.length ? list.map(charge => ({ ...charge })) : [newOtherCharge(rental)])
      setTried(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])

  const problem = otherChargesProblem(draft, rental)
  const update = (index: number, patch: Partial<OtherCharge>) => setDraft(current => current.map((charge, at) => (at === index ? { ...charge, ...patch } : charge)))
  const save = () => {
    setTried(true)
    if (problem) return
    onChange(draft.map(charge => ({ ...charge, label: charge.label.replace(/\s+/g, ' ').trim() || 'Others' })))
    setOpen(false)
  }

  const summary = list.length
    ? `${list.length} · ${money(total)}`
    : readOnly ? '—' : 'Add'
  const description = list.map(charge => `${charge.label}: ${money(Number(charge.amount || 0))}${charge.taxable ? ' (taxed)' : ''}${rental ? ` · ${billOnLabel(charge)}` : ''}`).join('\n')

  return (
    <>
      <Tooltip title={description ? <Box component="span" sx={{ whiteSpace: 'pre-line' }}>{description}</Box> : ''} describeChild>
        <span>
          <Button
            size="small"
            variant={list.length ? 'outlined' : 'text'}
            startIcon={list.length || readOnly ? undefined : <AddIcon fontSize="small" />}
            disabled={readOnly && !list.length}
            onClick={() => setOpen(true)}
            aria-label={list.length ? `Other charges for ${lineLabel}: ${list.length}, ${money(total)}` : `Add other charges for ${lineLabel}`}
            sx={{ minWidth: 0, whiteSpace: 'nowrap', fontWeight: 800, borderRadius: '10px', textTransform: 'none' }}
          >
            {summary}
          </Button>
        </span>
      </Tooltip>
      <Dialog open={open} onClose={() => setOpen(false)} maxWidth="md" fullWidth PaperProps={{ sx: { borderRadius: '20px' } }}>
        <DialogTitle sx={{ fontWeight: 900, color: '#1E1B4B', pb: 0.5 }}>
          Other charges
          <Typography component="div" sx={{ fontSize: 13, color: '#64748B', fontWeight: 600 }}>{lineLabel}</Typography>
        </DialogTitle>
        <DialogContent dividers sx={{ display: 'grid', gap: 1.5 }}>
          <Typography sx={{ fontSize: 13, color: '#64748B' }}>
            Name each charge as it should print. A charge prints only when its amount is more than $0.00.
            {rental ? ' Choose which invoice bills it.' : ''}
          </Typography>
          {draft.map((charge, index) => (
            <Box
              key={charge.id || `new-${index}`}
              component="fieldset"
              aria-label={`Other charge ${index + 1}`}
              sx={{
                m: 0, p: 1.5, border: '1px solid #E5E7EB', borderRadius: '14px', display: 'grid', gap: 1.25, alignItems: 'start',
                // Name, amount, (bill on,) taxable, remove: one row from tablet width up.
                gridTemplateColumns: { xs: '1fr', sm: rental ? 'minmax(0, 1.3fr) 140px minmax(0, 1.3fr) auto auto' : 'minmax(0, 1.6fr) 160px auto auto' },
              }}
            >
              <TextField
                size="small"
                label="Name"
                value={charge.label}
                onChange={event => update(index, { label: event.target.value })}
                inputProps={{ maxLength: OTHER_CHARGE_LABEL_MAX }}
                InputProps={{ readOnly }}
                helperText={index === 0 ? 'Rename it, e.g. Rush fee' : ' '}
              />
              <NumericField
                showZero
                size="small"
                label="Amount"
                value={Number(charge.amount || 0)}
                onChange={value => update(index, { amount: value })}
                inputProps={{ min: 0, step: '0.01', 'aria-label': `Amount for ${charge.label || 'Others'}` }}
                InputProps={{ readOnly, startAdornment: <InputAdornment position="start">$</InputAdornment> }}
                error={tried && Number(charge.amount) < 0}
                helperText=" "
              />
              {rental && (
                <Box sx={{ display: 'grid', gridTemplateColumns: charge.bill_on === 'period' ? 'minmax(0, 1fr) 90px' : '1fr', gap: 1 }}>
                  <TextField
                    select
                    size="small"
                    label="Bill on"
                    value={charge.bill_on || 'first'}
                    onChange={event => {
                      const billOn = event.target.value as OtherChargeBillOn
                      update(index, { bill_on: billOn, period: billOn === 'period' ? (charge.period || 2) : null })
                    }}
                    InputProps={{ readOnly }}
                    helperText={charge.bill_on === 'last' ? 'With the final invoice' : charge.bill_on === 'every' ? 'Each period, with the rent' : ' '}
                  >
                    {OTHER_CHARGE_BILL_ON.map(option => <MenuItem key={option.value} value={option.value}>{option.label}</MenuItem>)}
                  </TextField>
                  {charge.bill_on === 'period' && (
                    <TextField
                      size="small"
                      type="number"
                      label="Invoice"
                      value={charge.period ?? ''}
                      onChange={event => update(index, { period: event.target.value === '' ? null : Number(event.target.value) })}
                      inputProps={{ min: 2, step: 1, 'aria-label': `Invoice number for ${charge.label || 'Others'}` }}
                      InputProps={{ readOnly }}
                      error={tried && Boolean(otherChargesProblem([charge], true))}
                      helperText="2 or later"
                    />
                  )}
                </Box>
              )}
              <FormControlLabel
                sx={{ m: 0, mt: { sm: 0.5 } }}
                control={<Checkbox size="small" checked={Boolean(charge.taxable)} disabled={readOnly} onChange={event => update(index, { taxable: event.target.checked })} />}
                label={<Typography sx={{ fontSize: 14, fontWeight: 700 }}>Taxable</Typography>}
              />
              {!readOnly && (
                <IconButton
                  aria-label={`Remove ${charge.label || 'Others'}`}
                  onClick={() => setDraft(current => current.filter((_, at) => at !== index))}
                  sx={{ color: '#DC2626', justifySelf: { xs: 'start', sm: 'auto' } }}
                >
                  <DeleteOutlineIcon fontSize="small" />
                </IconButton>
              )}
            </Box>
          ))}
          {!draft.length && <Typography sx={{ color: '#64748B', fontWeight: 700 }}>No other charges on this line.</Typography>}
          {!readOnly && (
            <Box>
              <Button
                startIcon={<AddIcon />}
                disabled={draft.length >= MAX_OTHER_CHARGES}
                onClick={() => setDraft(current => [...current, newOtherCharge(rental)])}
                sx={{ fontWeight: 800, textTransform: 'none' }}
              >
                Add other charge
              </Button>
              {draft.length >= MAX_OTHER_CHARGES && (
                <Typography component="span" sx={{ ml: 1, fontSize: 13, color: '#64748B' }}>Up to {MAX_OTHER_CHARGES} per line</Typography>
              )}
            </Box>
          )}
          {tried && problem && <Alert severity="error" sx={{ borderRadius: '12px' }}>{problem}</Alert>}
          <Typography sx={{ textAlign: 'right', fontWeight: 900, color: '#1E1B4B' }}>
            Total {money(otherChargesTotal(draft).total)}
          </Typography>
        </DialogContent>
        <DialogActions sx={{ px: 3, py: 1.5 }}>
          <Button onClick={() => setOpen(false)} sx={{ fontWeight: 800 }}>{readOnly ? 'Close' : 'Cancel'}</Button>
          {!readOnly && <Button variant="contained" onClick={save} sx={{ fontWeight: 800, borderRadius: '12px' }}>Save charges</Button>}
        </DialogActions>
      </Dialog>
    </>
  )
}

export default OtherChargesField
