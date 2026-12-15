import { useEffect, useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { Alert, Box, Button, Dialog, DialogActions, DialogContent, DialogTitle, Typography } from '@mui/material'
import DownloadOutlinedIcon from '@mui/icons-material/DownloadOutlined'
import LaunchOutlinedIcon from '@mui/icons-material/LaunchOutlined'
import {
  agentPairingLink, createMyPairingCode, createPersonPairingCode, DESKTOP_AGENT_DOWNLOAD, type PairingCode,
} from '@/api/tracking'
import { apiErrorMessage } from '@/utils/apiError'

interface Props {
  open: boolean
  onClose: () => void
  /** A super admin connecting someone else's laptop; omitted for one's own. */
  person?: { id: number; name: string }
}

const stepSx = { display: 'grid', gridTemplateColumns: '28px 1fr', gap: 1.25, alignItems: 'start' }
const numberSx = {
  width: 28, height: 28, borderRadius: '50%', bgcolor: '#F2F0FA', color: '#6550BD',
  display: 'grid', placeItems: 'center', fontWeight: 700, fontSize: 13,
}

/**
 * Connect a laptop's MedRad Agent to a person with a one-time code: no password
 * is typed into the app. The code works once, for two minutes.
 */
const ConnectLaptopDialog = ({ open, onClose, person }: Props) => {
  const [now, setNow] = useState(() => Date.now())
  const codeMut = useMutation<PairingCode, unknown>({
    mutationFn: () => (person ? createPersonPairingCode(person.id) : createMyPairingCode()),
  })
  const { mutate, reset } = codeMut

  useEffect(() => {
    if (!open) { reset(); return }
    mutate()
  }, [open, mutate, reset])

  useEffect(() => {
    if (!open) return
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [open])

  const pairing = codeMut.data
  const secondsLeft = pairing ? Math.max(0, Math.round((new Date(pairing.expires_at).getTime() - now) / 1000)) : 0
  const expired = Boolean(pairing) && secondsLeft === 0
  const server = window.location.origin

  return (
    <Dialog open={open} onClose={onClose} fullWidth PaperProps={{ sx: { maxWidth: 'min(520px, calc(100vw - 24px))' } }} data-connect-laptop>
      <DialogTitle sx={{ fontWeight: 600 }}>{person ? `Connect ${person.name}'s laptop` : 'Connect this laptop'}</DialogTitle>
      <DialogContent sx={{ display: 'grid', gap: 2.25 }}>
        <Box sx={stepSx}>
          <Box sx={numberSx}>1</Box>
          <Box>
            <Typography sx={{ fontWeight: 600, fontSize: 14 }}>Install the MedRad Agent</Typography>
            <Typography sx={{ color: '#667085', fontSize: 13, mb: 1 }}>
              On the laptop, download and run it once. It installs for that Windows user and starts with Windows. Skip this if it is installed.
            </Typography>
            <Button size="small" variant="outlined" startIcon={<DownloadOutlinedIcon />} href={DESKTOP_AGENT_DOWNLOAD} download data-agent-download>
              Download MedRad Agent
            </Button>
          </Box>
        </Box>

        <Box sx={stepSx}>
          <Box sx={numberSx}>2</Box>
          <Box sx={{ minWidth: 0 }}>
            <Typography sx={{ fontWeight: 600, fontSize: 14 }}>Connect it with this code</Typography>
            <Typography sx={{ color: '#667085', fontSize: 13, mb: 1.25 }}>
              On that laptop, press Open MedRad Agent and then Connect. Or type the address and code into the app.
            </Typography>
            {codeMut.isError ? (
              <Alert severity="error">{apiErrorMessage(codeMut.error, 'A code could not be made.')}</Alert>
            ) : (
              <Box sx={{ border: '1px solid #E6E3F3', borderRadius: '12px', p: 1.75, bgcolor: '#FBFAFE', display: 'grid', gap: 1 }}>
                <Box>
                  <Typography sx={{ color: '#667085', fontSize: 12 }}>MedRad address</Typography>
                  <Typography sx={{ fontSize: 14, fontWeight: 500, wordBreak: 'break-all' }} data-pairing-server>{server}</Typography>
                </Box>
                <Box>
                  <Typography sx={{ color: '#667085', fontSize: 12 }}>Pairing code</Typography>
                  <Typography
                    data-pairing-code
                    sx={{ fontFamily: 'Consolas, ui-monospace, monospace', fontSize: 30, fontWeight: 700, letterSpacing: '0.08em', color: expired ? '#98A2B3' : '#1E1B4B', textDecoration: expired ? 'line-through' : 'none' }}
                  >
                    {pairing?.code || '····-····'}
                  </Typography>
                  <Typography sx={{ fontSize: 12.5, color: expired ? '#B42318' : '#667085' }} data-pairing-expiry>
                    {!pairing ? 'Making a code…' : expired ? 'This code has expired. Make a new one.'
                      : `Works once, for ${Math.floor(secondsLeft / 60)}:${String(secondsLeft % 60).padStart(2, '0')} more`}
                  </Typography>
                </Box>
                <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
                  <Button
                    variant="contained" size="small" startIcon={<LaunchOutlinedIcon />}
                    disabled={!pairing || expired} href={pairing && !expired ? agentPairingLink(pairing.code, server) : undefined}
                    data-open-agent
                  >
                    Open MedRad Agent
                  </Button>
                  <Button size="small" onClick={() => mutate()} disabled={codeMut.isPending} data-new-code>
                    New code
                  </Button>
                </Box>
              </Box>
            )}
          </Box>
        </Box>

        <Typography sx={{ color: '#667085', fontSize: 12.5 }}>
          Tracking then follows attendance: it runs only while the person is checked in, and never during breaks.
          {person ? '' : ' A newer code replaces this one.'}
        </Typography>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Done</Button>
      </DialogActions>
    </Dialog>
  )
}

export default ConnectLaptopDialog
