import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Box,
  Button,
  Chip,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  IconButton,
  InputAdornment,
  Switch,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TextField,
  ToggleButton,
  ToggleButtonGroup,
  Tooltip,
  Typography,
} from '@mui/material'
import TrackingOverviewPanel from './TrackingOverviewPanel'
import CloseIcon from '@mui/icons-material/Close'
import DevicesIcon from '@mui/icons-material/Devices'
import DownloadOutlinedIcon from '@mui/icons-material/DownloadOutlined'
import LaptopWindowsOutlinedIcon from '@mui/icons-material/LaptopWindowsOutlined'
import SearchIcon from '@mui/icons-material/Search'
import { toast } from 'react-toastify'
import ConnectLaptopDialog from '@/components/ConnectLaptopDialog'
import {
  DESKTOP_AGENT_DOWNLOAD,
  fetchTrackedPeople,
  fetchTrackingDevices,
  revokeTrackingDevice,
  updateTrackingSwitches,
  type TrackedPerson,
  type TrackingSwitches,
} from '@/api/tracking'
import { asUtc } from '@/utils/attendanceTime'

const SWITCHES: { key: keyof TrackingSwitches; label: string; hint: string }[] = [
  { key: 'desktop_activity', label: 'Desktop activity', hint: 'Apps, window titles and input counts from the desktop agent. Never what is typed.' },
  { key: 'location', label: 'Location', hint: "The phone's location, kept as one point every few minutes." },
  { key: 'screen_view', label: 'Screen view', hint: 'Live view of the screen from the desktop agent. Not recorded.' },
]

const errorMessage = (error: unknown, fallback: string) => {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  return typeof detail === 'string' ? detail : fallback
}

const when = (value: string | null) => (value ? new Date(asUtc(value)).toLocaleString() : '-')

interface PanelProps {
  /** Sets the switches and watches screens. HR sees the overview only. */
  isSuperAdmin: boolean
}

/**
 * The Tracking tab. HR and the super admin see who is tracked and what came
 * in; only the super admin sets who is tracked and for what. Tracking never
 * affects pay and collects nothing outside the person's attendance shift; the
 * person must consent before anything is collected.
 */
const TrackingPanel = ({ isSuperAdmin }: PanelProps) => {
  const [view, setView] = useState<'overview' | 'switches'>('overview')
  return (
    <Box sx={{ p: 3 }}>
      <Box sx={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 2, flexWrap: 'wrap', mb: 2 }}>
        <Box>
          <Typography sx={{ fontWeight: 600, color: '#1E1B4B' }}>Tracking</Typography>
          <Typography sx={{ color: '#6B7280', fontSize: '0.875rem', maxWidth: 760 }}>
            Nothing is collected until the person agrees, and nothing outside their attendance shift.
            Tracking does not affect pay; pay comes only from attendance hours.
          </Typography>
        </Box>
        <Box sx={{ display: 'flex', gap: 1, alignItems: 'center', flexWrap: 'wrap' }}>
        <Tooltip title="The MedRad Agent for Windows laptops. Run it once on the laptop to install it, then connect it with a code.">
          <Button size="small" variant="outlined" startIcon={<DownloadOutlinedIcon />} href={DESKTOP_AGENT_DOWNLOAD} download data-agent-download
            sx={{ fontWeight: 600, textTransform: 'none' }}>
            Desktop app
          </Button>
        </Tooltip>
        {isSuperAdmin && (
          <ToggleButtonGroup
            size="small"
            exclusive
            value={view}
            onChange={(_, next) => next && setView(next)}
            sx={{ '& .MuiToggleButton-root': { fontWeight: 600, textTransform: 'none', px: 2 } }}
          >
            <ToggleButton value="overview">Overview</ToggleButton>
            <ToggleButton value="switches">Who is tracked</ToggleButton>
          </ToggleButtonGroup>
        )}
        </Box>
      </Box>
      {isSuperAdmin && view === 'switches'
        ? <TrackingSwitchesView />
        : <TrackingOverviewPanel canWatchScreens={isSuperAdmin} />}
    </Box>
  )
}

/** Super admin only: who is tracked, and for what. */
const TrackingSwitchesView = () => {
  const queryClient = useQueryClient()
  const [search, setSearch] = useState('')
  const [devicesFor, setDevicesFor] = useState<TrackedPerson | null>(null)
  const [connectFor, setConnectFor] = useState<TrackedPerson | null>(null)

  const peopleQuery = useQuery({
    queryKey: ['tracking-people', search.trim()],
    queryFn: () => fetchTrackedPeople(search.trim() || undefined),
  })

  const switchMut = useMutation({
    mutationFn: ({ person, switches }: { person: TrackedPerson; switches: TrackingSwitches }) =>
      updateTrackingSwitches(person.user_id, switches),
    onSuccess: (updated) => {
      queryClient.invalidateQueries({ queryKey: ['tracking-people'] })
      toast.success(updated.tracked ? `Tracking updated for ${updated.full_name}` : `Tracking switched off for ${updated.full_name}`)
    },
    onError: (error) => toast.error(errorMessage(error, 'Could not update tracking')),
  })

  const devicesQuery = useQuery({
    queryKey: ['tracking-devices', devicesFor?.user_id],
    queryFn: () => fetchTrackingDevices(devicesFor!.user_id),
    enabled: Boolean(devicesFor),
  })

  const revokeMut = useMutation({
    mutationFn: revokeTrackingDevice,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['tracking-devices'] })
      queryClient.invalidateQueries({ queryKey: ['tracking-people'] })
      toast.success('Device signed out')
    },
    onError: (error) => toast.error(errorMessage(error, 'Could not sign the device out')),
  })

  const toggle = (person: TrackedPerson, key: keyof TrackingSwitches) => {
    const switches: TrackingSwitches = {
      desktop_activity: person.desktop_activity,
      location: person.location,
      screen_view: person.screen_view,
      [key]: !person[key],
    }
    switchMut.mutate({ person, switches })
  }

  const people = peopleQuery.data ?? []

  return (
    <Box>
      <TextField
        placeholder="Search people..."
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        InputProps={{ startAdornment: <InputAdornment position="start"><SearchIcon /></InputAdornment> }}
        sx={{ mb: 2, maxWidth: 420, '& .MuiOutlinedInput-root': { borderRadius: '16px' } }}
      />
      <TableContainer className="list-scroll-panel">
        <Table stickyHeader size="small">
          <TableHead>
            <TableRow>
              <TableCell>Person</TableCell>
              {SWITCHES.map((item) => (
                <TableCell key={item.key} align="center">
                  <Tooltip title={item.hint}><span>{item.label}</span></Tooltip>
                </TableCell>
              ))}
              <TableCell>Consent</TableCell>
              <TableCell align="center">Devices</TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {peopleQuery.isLoading && (
              <TableRow><TableCell colSpan={6} sx={{ color: '#6B7280' }}>Loading...</TableCell></TableRow>
            )}
            {peopleQuery.isError && (
              <TableRow><TableCell colSpan={6} sx={{ color: '#B91C1C' }}>Could not load people.</TableCell></TableRow>
            )}
            {!peopleQuery.isLoading && !peopleQuery.isError && people.length === 0 && (
              <TableRow><TableCell colSpan={6} sx={{ color: '#6B7280' }}>No one matches.</TableCell></TableRow>
            )}
            {people.map((person) => (
              <TableRow key={person.user_id} hover>
                <TableCell>
                  <Typography sx={{ fontWeight: 600, fontSize: '0.875rem' }}>{person.full_name}</Typography>
                  <Typography sx={{ color: '#6B7280', fontSize: '0.75rem' }}>
                    {person.username}{person.role ? ` · ${person.role.replace(/_/g, ' ')}` : ''}{person.is_active ? '' : ' · inactive'}
                  </Typography>
                </TableCell>
                {SWITCHES.map((item) => (
                  <TableCell key={item.key} align="center">
                    <Switch
                      checked={person[item.key]}
                      onChange={() => toggle(person, item.key)}
                      disabled={switchMut.isPending}
                      inputProps={{ 'aria-label': `${item.label} for ${person.full_name}` }}
                    />
                  </TableCell>
                ))}
                <TableCell>
                  {!person.tracked ? (
                    <Typography sx={{ color: '#9CA3AF', fontSize: '0.8rem' }}>Not tracked</Typography>
                  ) : person.consent_required ? (
                    <Chip size="small" label="Waiting for consent" sx={{ bgcolor: '#FEF3C7', color: '#92400E', fontWeight: 600 }} />
                  ) : (
                    <Tooltip title={`Agreed ${when(person.consent_at)}`}>
                      <Chip size="small" label="Agreed" sx={{ bgcolor: '#DCFCE7', color: '#166534', fontWeight: 600 }} />
                    </Tooltip>
                  )}
                </TableCell>
                <TableCell align="center">
                  <Button
                    size="small"
                    startIcon={<DevicesIcon />}
                    onClick={() => setDevicesFor(person)}
                    sx={{ fontWeight: 600, color: '#4E3D9E' }}
                  >
                    {person.active_devices}
                  </Button>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </TableContainer>

      <Dialog open={Boolean(devicesFor)} onClose={() => setDevicesFor(null)} maxWidth="md" fullWidth>
        <DialogTitle sx={{ fontWeight: 600, pr: 6 }}>
          Devices · {devicesFor?.full_name}
          <IconButton aria-label="Close" onClick={() => setDevicesFor(null)} sx={{ position: 'absolute', right: 12, top: 12 }}>
            <CloseIcon />
          </IconButton>
        </DialogTitle>
        <DialogContent dividers>
          {devicesQuery.isLoading ? (
            <Typography sx={{ color: '#6B7280' }}>Loading...</Typography>
          ) : (devicesQuery.data ?? []).length === 0 ? (
            <Typography sx={{ color: '#6B7280' }}>
              No devices yet. Connect a laptop with a one-time code below; the phone app signs in with the person's MedRad username and password.
            </Typography>
          ) : (
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>Device</TableCell>
                  <TableCell>Kind</TableCell>
                  <TableCell>Signed in</TableCell>
                  <TableCell>Last seen</TableCell>
                  <TableCell />
                </TableRow>
              </TableHead>
              <TableBody>
                {(devicesQuery.data ?? []).map((device) => (
                  <TableRow key={device.id}>
                    <TableCell>
                      {device.name}
                      {device.os_name && <Typography component="span" sx={{ color: '#6B7280', fontSize: '0.75rem' }}> · {device.os_name}</Typography>}
                    </TableCell>
                    <TableCell sx={{ textTransform: 'capitalize' }}>{device.kind}</TableCell>
                    <TableCell>{when(device.created_at)}</TableCell>
                    <TableCell>{when(device.last_seen_at)}</TableCell>
                    <TableCell align="right">
                      {device.revoked_at ? (
                        <Typography sx={{ color: '#9CA3AF', fontSize: '0.8rem' }}>Signed out {when(device.revoked_at)}</Typography>
                      ) : (
                        <Button
                          size="small"
                          color="error"
                          disabled={revokeMut.isPending}
                          onClick={() => revokeMut.mutate(device.id)}
                          sx={{ fontWeight: 600 }}
                        >
                          Sign out
                        </Button>
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </DialogContent>
        <DialogActions sx={{ justifyContent: 'space-between' }}>
          {devicesFor && (devicesFor.desktop_activity || devicesFor.screen_view) ? (
            <Button startIcon={<LaptopWindowsOutlinedIcon />} onClick={() => setConnectFor(devicesFor)} data-connect-person-laptop>
              Connect a laptop
            </Button>
          ) : <span />}
          <Button onClick={() => setDevicesFor(null)}>Close</Button>
        </DialogActions>
      </Dialog>
      <ConnectLaptopDialog
        open={Boolean(connectFor)}
        onClose={() => {
          setConnectFor(null)
          queryClient.invalidateQueries({ queryKey: ['tracking-devices'] })
          queryClient.invalidateQueries({ queryKey: ['tracking-people'] })
        }}
        person={connectFor ? { id: connectFor.user_id, name: connectFor.full_name } : undefined}
      />
    </Box>
  )
}

export default TrackingPanel
