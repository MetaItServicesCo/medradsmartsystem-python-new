import { Box, Typography } from '@mui/material'

import { billOnLabel, otherChargesFrom } from '@/utils/otherCharges'

const money = (value: number) => `$${value.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`

/**
 * A line's other charges, read-only: only the ones with a value, each with its
 * amount, whether it is taxed and, on a rental, which invoice bills it.
 */
export const OtherChargesList = ({ charges, rental = false, empty = '—' }: { charges: unknown; rental?: boolean; empty?: string }) => {
  const shown = otherChargesFrom(charges, rental).filter(charge => charge.amount > 0)
  if (!shown.length) return <Typography component="span" sx={{ color: '#94A3B8' }}>{empty}</Typography>
  return (
    <Box sx={{ display: 'grid', gap: 0.35 }}>
      {shown.map((charge, index) => (
        <Typography key={charge.id || index} sx={{ fontSize: 12.5, color: '#334155', whiteSpace: 'nowrap' }}>
          <Box component="span" sx={{ fontWeight: 800 }}>{charge.label}</Box> {money(charge.amount)}
          <Box component="span" sx={{ ml: 0.5, fontSize: 11, color: '#64748B' }}>
            {[charge.taxable ? 'taxed' : 'not taxed', rental ? billOnLabel(charge) : ''].filter(Boolean).join(' · ')}
          </Box>
        </Typography>
      ))}
    </Box>
  )
}

export default OtherChargesList
