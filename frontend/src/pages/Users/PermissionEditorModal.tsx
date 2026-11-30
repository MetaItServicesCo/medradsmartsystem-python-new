import { useEffect, useMemo, useState } from 'react'
import {
  Box, Button, Checkbox, Chip, CircularProgress, Dialog, DialogActions,
  DialogContent, DialogTitle, FormControl, IconButton, InputLabel, MenuItem,
  Paper, Select, Switch, Table, TableBody, TableCell, TableContainer, TableHead,
  TableRow, Tooltip, Typography,
} from '@mui/material'
import CloseIcon from '@mui/icons-material/Close'
import LockRoundedIcon from '@mui/icons-material/LockRounded'
import SecurityIcon from '@mui/icons-material/Security'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-toastify'
import {
  fetchPermissionCatalog, fetchUserPermissions, updateUserPermissions,
  type PermissionCatalogModule, type UserData, type UserPermissionMatrix,
  type UserPermissionRule,
} from '@/api/users'
import { buildDefaultPermissionMatrix, emptyRule, normalizePermissionMatrix } from '@/config/permissions'

type PermissionAction = 'index' | 'view' | 'add' | 'edit' | 'delete'
const ACTION_LABELS: PermissionAction[] = ['index', 'view', 'add', 'edit', 'delete']
const CHILD_ACTIONS: PermissionAction[] = ['view', 'add', 'edit', 'delete']

const SCOPE_OPTIONS = [
  { value: 'all', label: 'All Records' },
  { value: 'facility', label: 'Assigned Facilities' },
  { value: 'assigned', label: 'Assigned Records' },
  { value: 'own', label: 'Own Records' },
  { value: 'none', label: 'No Records' },
]

interface Props {
  open: boolean
  user: UserData | null
  onClose: () => void
}

const mergePermissions = (
  defaults: UserPermissionMatrix,
  saved?: UserPermissionMatrix,
): UserPermissionMatrix => {
  const merged: UserPermissionMatrix = { ...defaults }
  Object.entries(normalizePermissionMatrix(saved) || {}).forEach(([moduleKey, rule]) => {
    if (!merged[moduleKey]) return
    merged[moduleKey] = { ...merged[moduleKey], ...rule }
  })
  return merged
}

const PermissionEditorModal = ({ open, user, onClose }: Props) => {
  const queryClient = useQueryClient()
  const [matrix, setMatrix] = useState<UserPermissionMatrix>({})

  const { data: catalog, isLoading: catalogLoading } = useQuery({
    queryKey: ['permission-catalog'],
    queryFn: fetchPermissionCatalog,
    enabled: open,
  })

  const { data: userWithPermissions, isLoading: permissionsLoading } = useQuery({
    queryKey: ['user-permissions', user?.id],
    queryFn: () => fetchUserPermissions(user!.id),
    enabled: open && !!user,
  })

  const modules = catalog?.modules ?? []
  const activeUser = userWithPermissions || user
  const isBusy = catalogLoading || permissionsLoading

  const allowedCount = useMemo(() => {
    return Object.values(matrix).reduce((sum, rule) => (
      sum + ACTION_LABELS.filter((action) => rule[action]).length
    ), 0)
  }, [matrix])

  useEffect(() => {
    if (!open || !activeUser || modules.length === 0) return
    const defaultMatrix = buildDefaultPermissionMatrix(activeUser.role)
    const defaults = modules.reduce<UserPermissionMatrix>((acc, module) => {
      acc[module.key] = defaultMatrix[module.key] || emptyRule()
      return acc
    }, {})
    setMatrix(mergePermissions(defaults, activeUser.permissions))
  }, [open, activeUser?.id, activeUser?.role, activeUser?.permissions, modules.length])

  const updateMutation = useMutation({
    mutationFn: () => updateUserPermissions(user!.id, matrix),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['users'] })
      queryClient.invalidateQueries({ queryKey: ['user-permissions', user?.id] })
      toast.success('Permissions updated')
      onClose()
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Failed to update permissions'),
  })

  const setRule = (moduleKey: string, patch: Partial<UserPermissionRule>) => {
    setMatrix((prev) => ({
      ...prev,
      [moduleKey]: { ...(prev[moduleKey] || emptyRule()), ...patch },
    }))
  }

  // Locked: shown in the person's menu with a lock, opening a "subscription
  // required" page. It grants nothing, so locking clears the actions; granting
  // any action unlocks it.
  const toggleLocked = (moduleKey: string) => {
    const current = matrix[moduleKey] || emptyRule()
    setRule(moduleKey, current.locked
      ? { locked: false }
      : { locked: true, index: false, view: false, add: false, edit: false, delete: false, scope: 'none' })
  }

  const toggleAction = (moduleKey: string, action: PermissionAction) => {
    const current = matrix[moduleKey] || emptyRule()
    if (action === 'index') {
      const enabled = !current.index
      setRule(moduleKey, {
        locked: enabled ? false : current.locked,
        index: enabled,
        view: enabled ? true : false,
        add: enabled ? current.add : false,
        edit: enabled ? current.edit : false,
        delete: enabled ? current.delete : false,
        scope: enabled ? (current.scope === 'none' ? 'own' : current.scope) : 'none',
      })
      return
    }
    const nextValue = !current[action]
    const nextRule = {
      ...current,
      [action]: nextValue,
      index: nextValue ? true : current.index,
      scope: nextValue && current.scope === 'none' ? 'own' : current.scope,
    }
    if (!nextValue && CHILD_ACTIONS.every((childAction) => childAction === action ? false : Boolean(nextRule[childAction]))) {
      nextRule.index = true
    } else if (!nextValue && CHILD_ACTIONS.every((childAction) => childAction === action ? false : !nextRule[childAction])) {
      nextRule.index = false
      nextRule.scope = 'none'
    }
    setRule(moduleKey, {
      [action]: nextValue,
      index: nextRule.index,
      scope: nextRule.scope,
      locked: nextValue ? false : current.locked,
    } as Partial<UserPermissionRule>)
  }

  const selectAllForModule = (moduleKey: string) => {
    const current = matrix[moduleKey] || emptyRule()
    const allSelected = ACTION_LABELS.every((action) => current[action])
    setRule(moduleKey, {
      index: !allSelected,
      view: !allSelected,
      add: !allSelected,
      edit: !allSelected,
      delete: !allSelected,
      scope: allSelected ? 'none' : current.scope === 'none' ? 'own' : current.scope,
      locked: allSelected ? current.locked : false,
    })
  }

  const selectAllEverything = () => {
    const allSelected = modules.every((module) => ACTION_LABELS.every((action) => matrix[module.key]?.[action]))
    setMatrix((prev) => modules.reduce<UserPermissionMatrix>((acc, module) => ({
      ...acc,
      [module.key]: {
        ...(prev[module.key] || emptyRule()),
        index: !allSelected,
        view: !allSelected,
        add: !allSelected,
        edit: !allSelected,
        delete: !allSelected,
        scope: allSelected ? 'none' : 'all',
        locked: allSelected ? prev[module.key]?.locked : false,
      },
    }), {}))
  }

  return (
    <Dialog open={open} onClose={onClose} maxWidth="lg" fullWidth PaperProps={{ sx: { borderRadius: '22px', overflow: 'hidden' } }}>
      <DialogTitle sx={{ p: 0 }}>
        <Box sx={{ px: 3, py: 2.25, background: 'linear-gradient(135deg, #F8FAFC 0%, #F5F3FF 100%)', display: 'flex', alignItems: 'center', gap: 1.5, borderBottom: '1px solid #E5E7EB' }}>
          <Box sx={{ width: 42, height: 42, borderRadius: '12px', backgroundColor: '#EDE9FE', color: '#7C3AED', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
            <SecurityIcon />
          </Box>
          <Box sx={{ flex: 1 }}>
            <Typography variant="h6" sx={{ fontWeight: 900, color: '#1E1B4B' }}>Permission Matrix</Typography>
            <Typography variant="body2" sx={{ color: '#6B7280' }}>
              {user ? `${user.full_name} · ${user.role.replace('_', ' ')}` : 'Select module access'}
            </Typography>
          </Box>
          <Chip label={`${allowedCount} permissions enabled`} sx={{ backgroundColor: '#EEF2FF', color: '#4F46E5', fontWeight: 800 }} />
          <IconButton onClick={onClose}><CloseIcon /></IconButton>
        </Box>
      </DialogTitle>

      <DialogContent sx={{ p: 3, backgroundColor: '#F8FAFC' }}>
        {isBusy ? (
          <Box sx={{ display: 'flex', justifyContent: 'center', py: 8 }}>
            <CircularProgress sx={{ color: '#7C3AED' }} />
          </Box>
        ) : (
          <Paper sx={{ overflow: 'hidden', borderRadius: '16px', border: '1px solid #E5E7EB' }} elevation={0}>
            <Box sx={{ px: 2, py: 1.5, display: 'flex', alignItems: 'center', gap: 1, borderBottom: '1px solid #E5E7EB' }}>
              <Button size="small" onClick={selectAllEverything} sx={{ fontWeight: 800 }}>
                Select All
              </Button>
              <Typography variant="caption" sx={{ color: '#94A3B8' }}>
                Scope controls which records this user can see or modify inside each module.
              </Typography>
            </Box>
            <TableContainer className="list-scroll-panel" sx={{ maxHeight: 560 }}>
              <Table stickyHeader size="small">
                <TableHead>
                  <TableRow>
                    <TableCell sx={{ width: 56, fontWeight: 900 }}>#</TableCell>
                    <TableCell sx={{ minWidth: 260, fontWeight: 900 }}>Permission</TableCell>
                    {ACTION_LABELS.map((action) => (
                      <TableCell key={action} align="center" sx={{ fontWeight: 900, textTransform: 'uppercase' }}>
                        {action}
                      </TableCell>
                    ))}
                    <TableCell align="center" sx={{ fontWeight: 900, textTransform: 'uppercase', whiteSpace: 'nowrap' }}>
                      <Tooltip describeChild title="Shown in this person's menu with a lock. Opening it says a subscription is required. Gives no access.">
                        <Box component="span" sx={{ display: 'inline-flex', alignItems: 'center', gap: 0.5 }}>
                          <LockRoundedIcon sx={{ fontSize: 15 }} /> Locked
                        </Box>
                      </Tooltip>
                    </TableCell>
                    <TableCell sx={{ minWidth: 210, fontWeight: 900 }}>Scope Of Records</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {modules.map((module, index) => {
                    const rule = matrix[module.key] || emptyRule()
                    return (
                      <TableRow key={module.key} hover>
                        <TableCell sx={{ color: '#94A3B8' }}>{index + 1}</TableCell>
                        <TableCell>
                          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                            <Typography sx={{ fontWeight: 900, color: '#111827' }}>{module.label}</Typography>
                            {rule.locked && <Chip size="small" icon={<LockRoundedIcon />} label="Locked" sx={{ height: 22, fontWeight: 800, bgcolor: '#F1F2F6', color: '#4B5563', '& .MuiChip-icon': { fontSize: 14 } }} />}
                            <Button size="small" onClick={() => selectAllForModule(module.key)} sx={{ minWidth: 0, px: 0.5, fontSize: '0.7rem', fontWeight: 800 }}>
                              Select All
                            </Button>
                          </Box>
                        </TableCell>
                        {ACTION_LABELS.map((action) => (
                          <TableCell key={action} align="center">
                            <Checkbox
                              size="small"
                              checked={Boolean(rule[action])}
                              onChange={() => toggleAction(module.key, action)}
                              sx={{ color: '#7C3AED', '&.Mui-checked': { color: '#4F46E5' } }}
                            />
                          </TableCell>
                        ))}
                        <TableCell align="center">
                          <Switch
                            size="small"
                            checked={Boolean(rule.locked)}
                            onChange={() => toggleLocked(module.key)}
                            inputProps={{ 'aria-label': `Lock ${module.label}` }}
                            sx={{
                              '& .MuiSwitch-track': { backgroundColor: '#94A3B8', opacity: 1 },
                              '& .Mui-checked': { color: '#7C3AED' },
                              '& .Mui-checked + .MuiSwitch-track': { backgroundColor: '#A78BFA', opacity: 1 },
                            }}
                          />
                        </TableCell>
                        <TableCell>
                          <FormControl fullWidth size="small" disabled={Boolean(rule.locked)}>
                            <InputLabel>Scope</InputLabel>
                            <Select
                              label="Scope"
                              value={rule.scope || 'own'}
                              onChange={(e) => setRule(module.key, { scope: e.target.value })}
                            >
                              {SCOPE_OPTIONS.map((scope) => (
                                <MenuItem key={scope.value} value={scope.value}>{scope.label}</MenuItem>
                              ))}
                            </Select>
                          </FormControl>
                        </TableCell>
                      </TableRow>
                    )
                  })}
                </TableBody>
              </Table>
            </TableContainer>
          </Paper>
        )}
      </DialogContent>

      <DialogActions sx={{ px: 3, py: 2, borderTop: '1px solid #E5E7EB' }}>
        <Button onClick={onClose}>Cancel</Button>
        <Button
          variant="contained"
          onClick={() => updateMutation.mutate()}
          disabled={updateMutation.isPending || !user}
          sx={{ background: 'linear-gradient(135deg, #7C3AED 0%, #EC4899 100%)', fontWeight: 900 }}
        >
          {updateMutation.isPending ? <CircularProgress size={18} sx={{ color: '#fff' }} /> : 'Save Permissions'}
        </Button>
      </DialogActions>
    </Dialog>
  )
}

export default PermissionEditorModal
