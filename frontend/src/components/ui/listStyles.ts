/*
  The one look every module page shares (the system first used on Inspections
  and Leads): a header card, counted tiles that filter, a card to find things
  and a card holding the list. These are the shared measures; the components
  beside this file are built from them.
*/
import { keyframes } from '@emotion/react'

/** Below this width a list shows cards instead of a table. */
export const COMPACT_LIST_QUERY = '(max-width:899.95px)'

export const cardSx = { borderRadius: '16px', border: '1px solid #EAECF0', boxShadow: 'none' } as const

/** The one accent (the sidebar purple), its darker shade for text, and the muted ink for icons. */
export const ACCENT = '#6550BD'
export const ACCENT_INK = '#4E3D9E'
export const MUTED_INK = '#667085'

const riseIn = keyframes`
  from { opacity: 0; transform: translateY(8px); }
  to { opacity: 1; transform: none; }
`
/** A page's blocks rise in once (8px, 320ms); still under reduced motion. */
export const enterSx = {
  animation: `${riseIn} 320ms cubic-bezier(0.22, 1, 0.36, 1) backwards`,
  '@media (prefers-reduced-motion: reduce)': { animation: 'none' },
} as const

/** A table that fits its card: fixed layout, long text clipped with the whole of it on hover. */
export const listTableSx = { width: '100%', tableLayout: 'fixed' as const, '& .MuiTableCell-root': { px: 1.5 } }
export const listHeadCellSx = { fontWeight: 600, color: '#475467', fontSize: 13, letterSpacing: 0, py: 1.5 } as const

/** A column shown only from this breakpoint up (secondary columns drop away as space runs out). */
export const hideBelow = (breakpoint: 'sm' | 'md' | 'lg' | 'xl') => ({ display: { xs: 'none', [breakpoint]: 'table-cell' } })

export const rowIconButtonSx = { bgcolor: '#F2F4F7', color: '#475467', '&:hover': { bgcolor: '#EAECF0' } } as const
export const primaryActionSx = { minHeight: 44, borderRadius: '10px', fontWeight: 600, textTransform: 'none', whiteSpace: 'nowrap', px: 2.5 } as const
