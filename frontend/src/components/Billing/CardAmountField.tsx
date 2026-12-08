import { TextField } from '@mui/material'

const money = (value?: string | number | null) =>
  `$${Number(value || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`

/** How much of the balance to pay by card: all of it, or part, as with any other method. */
const CardAmountField = ({ value, onChange, balance, problem, disabled }: {
  value: string
  onChange: (value: string) => void
  balance: string | number
  problem: string
  disabled?: boolean
}) => (
  <TextField
    label="Amount to pay ($)"
    value={value}
    onChange={event => onChange(event.target.value)}
    disabled={disabled}
    fullWidth
    error={Boolean(problem)}
    helperText={problem || `The whole balance of ${money(balance)}, or part of it. The rest stays due.`}
    inputProps={{ inputMode: 'decimal', 'data-card-amount': true }}
    sx={{ mb: 2 }}
  />
)

export default CardAmountField
