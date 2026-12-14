/**
 * The photo taken with an attendance mark. Attendance photos are biometric, so
 * the server never serves them from a public address: they are fetched with
 * the signed-in user's login and shown from memory, never linked to.
 */
import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Box, Button, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, Typography } from '@mui/material'

import PhotoCameraOutlinedIcon from '@mui/icons-material/PhotoCameraOutlined'
import { fetchAttendanceEventPhoto } from '@/api/attendance'

// The small pill used for evidence links (Photo, Location) in the attendance list.
export const evidenceLinkSx = {
  minHeight: 28, py: 0.25, px: 1, gap: 0.5, fontSize: 12.5, fontWeight: 600, borderRadius: '8px',
  color: '#3F3A68', bgcolor: '#F6F5FB', border: '1px solid #E6E3F3', lineHeight: 1.4,
  '& .MuiButton-startIcon': { m: 0 }, '& svg': { fontSize: '15px !important', color: '#6550BD' },
  '&:hover': { bgcolor: '#EEEBF8', borderColor: '#D5CFEE' },
} as const

export const AttendancePhoto = ({ eventId, maxHeight = 280 }: { eventId: number; maxHeight?: number }) => {
  const photoQ = useQuery({
    queryKey: ['attendance-event-photo', eventId],
    queryFn: () => fetchAttendanceEventPhoto(eventId),
    staleTime: Infinity,
    retry: false,
  })
  const [url, setUrl] = useState('')
  useEffect(() => {
    if (!photoQ.data) return undefined
    const objectUrl = URL.createObjectURL(photoQ.data)
    setUrl(objectUrl)
    return () => URL.revokeObjectURL(objectUrl)
  }, [photoQ.data])

  if (photoQ.isLoading) return <Box sx={{ display: 'grid', placeItems: 'center', py: 4 }}><CircularProgress size={24} /></Box>
  if (photoQ.isError || !url) return <Typography sx={{ color: '#64748B', fontSize: 13 }}>The photo could not be loaded.</Typography>
  return (
    <Box component="img" src={url} alt="Photo taken with the attendance mark"
      sx={{ width: '100%', maxHeight, objectFit: 'contain', borderRadius: '12px', bgcolor: '#0F172A' }} />
  )
}

export const AttendancePhotoButton = ({ eventId, label }: { eventId: number; label: string }) => {
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button size="small" onClick={() => setOpen(true)} startIcon={<PhotoCameraOutlinedIcon />} sx={evidenceLinkSx}>
        Photo
      </Button>
      <Dialog open={open} onClose={() => setOpen(false)} maxWidth="sm" fullWidth>
        <DialogTitle sx={{ fontWeight: 600 }}>{label}</DialogTitle>
        <DialogContent dividers>{open && <AttendancePhoto eventId={eventId} maxHeight={520} />}</DialogContent>
        <DialogActions><Button onClick={() => setOpen(false)}>Close</Button></DialogActions>
      </Dialog>
    </>
  )
}
