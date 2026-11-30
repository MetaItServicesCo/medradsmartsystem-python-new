/*
  What a person sees when they open a module that is locked for them: it is in
  their menu with a lock (set per person in Users > Edit Permissions), but it
  grants nothing, so the module itself never loads and its data is refused by
  the server. This page says so, and offers the way back to their work.
*/
import { Box, Button, Card, Typography } from '@mui/material'
import LockRoundedIcon from '@mui/icons-material/LockRounded'
import ArrowForwardRoundedIcon from '@mui/icons-material/ArrowForwardRounded'
import { useNavigate } from 'react-router-dom'

interface LockedModuleProps {
  /** The module's name as the menu shows it. */
  label: string
  /** Where "back to work" goes: the person's first open module. */
  fallbackPath: string
  fallbackLabel: string
}

const LockedModule = ({ label, fallbackPath, fallbackLabel }: LockedModuleProps) => {
  const navigate = useNavigate()
  return (
    <Box className="page-enter" sx={{ maxWidth: 640, mx: 'auto', py: { xs: 4, md: 8 } }}>
      <Card
        role="status"
        aria-labelledby="locked-module-title"
        sx={{
          p: { xs: 3, md: 5 }, textAlign: 'center', borderRadius: '24px', border: '1px solid #EEF0F6',
          background: 'linear-gradient(135deg, #F8FAFF 0%, #F5F3FF 100%)', boxShadow: '0 18px 45px rgba(49,46,129,0.08)',
        }}
      >
        <Box
          aria-hidden="true"
          sx={{
            width: 72, height: 72, mx: 'auto', mb: 2.5, borderRadius: '22px', display: 'grid', placeItems: 'center',
            color: '#fff', background: 'linear-gradient(135deg, #7161D8 0%, #F05D92 100%)',
            boxShadow: '0 16px 34px -12px rgba(113, 97, 216, 0.55)',
          }}
        >
          <LockRoundedIcon sx={{ fontSize: 34 }} />
        </Box>
        <Typography sx={{ fontSize: 12, fontWeight: 900, letterSpacing: '0.12em', textTransform: 'uppercase', color: '#7C3AED', mb: 1 }}>
          Subscription required
        </Typography>
        <Typography component="h1" id="locked-module-title" sx={{ fontSize: { xs: 24, md: 28 }, fontWeight: 900, color: '#1E1B4B', mb: 1.25 }}>
          {label} is locked
        </Typography>
        <Typography sx={{ color: '#475467', fontWeight: 600, fontSize: 15.5, lineHeight: 1.6, maxWidth: 440, mx: 'auto', mb: 3.5 }}>
          {label} is not part of your current plan. Ask your administrator to unlock it for you.
        </Typography>
        <Button
          variant="contained"
          endIcon={<ArrowForwardRoundedIcon />}
          onClick={() => navigate(fallbackPath)}
          sx={{ minHeight: 44, borderRadius: '14px', fontWeight: 900, textTransform: 'none', px: 3 }}
        >
          Go to {fallbackLabel}
        </Button>
      </Card>
    </Box>
  )
}

export default LockedModule
