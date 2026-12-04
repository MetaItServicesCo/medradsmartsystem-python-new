import { PageHeader } from '@/components/ui'
import UsersHeaderIcon from '@mui/icons-material/PeopleAltOutlined'
import { useEffect, useState } from 'react'
import {
  Box, Typography, Button, TextField, Table, TableBody, TableCell,
  TableContainer, TableHead, TableRow, Paper, Chip, IconButton,
  InputAdornment, Select, ListItemIcon, Menu, MenuItem, FormControl, InputLabel,
  Avatar, Tooltip, Dialog, DialogTitle, DialogContent, DialogActions,
  CircularProgress, Alert, TablePagination,
} from '@mui/material'
import SearchIcon from '@mui/icons-material/Search'
import AddIcon from '@mui/icons-material/Add'
import EditIcon from '@mui/icons-material/Edit'
import BlockIcon from '@mui/icons-material/Block'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import PersonAddIcon from '@mui/icons-material/PersonAdd'
import GroupAddOutlinedIcon from '@mui/icons-material/GroupAddOutlined'
import LoginIcon from '@mui/icons-material/Login'
import DeleteIcon from '@mui/icons-material/Delete'
import MoreVertIcon from '@mui/icons-material/MoreVert'
import SecurityIcon from '@mui/icons-material/Security'
import BusinessIcon from '@mui/icons-material/Business'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'react-toastify'
import { 
  fetchUsers, deactivateUser, activateUser, updateUserRole, 
  deleteUser, impersonateUser, type UserData 
} from '@/api/users'
import { useAuthStore } from '@/stores/authStore'
import CreateUserModal from './CreateUserModal'
import EditUserModal from './EditUserModal'
import PermissionEditorModal from './PermissionEditorModal'
import AddExistingUserModal from './AddExistingUserModal'
import ClippedTooltipText from '@/components/ClippedTooltipText'
import SearchFieldSelect from '@/components/SearchFieldSelect'
import ContextTableRow from '@/components/ContextTableRow'
import { useListContext } from '@/contexts/ListContext'
import { fetchFacility } from '@/api/facilities'
import { hasPermission, isAdditionalTechnician } from '@/config/permissions'

const ROLE_OPTIONS = [
  { value: '', label: 'All Roles' },
  { value: 'superadmin', label: 'Super Admin' },
  { value: 'admin', label: 'Admin' },
  { value: 'facility_admin', label: 'Facility Admin' },
  { value: 'technician', label: 'Technician' },
  { value: 'hr_manager', label: 'HR Manager' },
  { value: 'facility_manager', label: 'Facility Manager' },
  { value: 'employee', label: 'Employee' },
  { value: 'client', label: 'Client' },
]

const USER_SEARCH_FIELDS = [
  { value: 'all', label: 'All fields' },
  { value: 'id', label: 'User ID' },
  { value: 'user', label: 'Name / contact' },
  { value: 'username', label: 'Username' },
  { value: 'email', label: 'Email' },
  { value: 'phone', label: 'Phone' },
  { value: 'role', label: 'Role' },
  { value: 'type', label: 'User type' },
  { value: 'facility', label: 'Facility' },
  { value: 'status', label: 'Status' },
]

const ROLE_COLORS: Record<string, string> = {
  superadmin: '#6550BD',
  admin: '#4E3D9E',
  facility_admin: '#2563EB',
  technician: '#059669',
  hr_manager: '#D97706',
  facility_manager: '#0891B2',
  employee: '#6B7280',
  client: '#9CA3AF',
}

const ACTION_MENU_PAPER = {
  sx: {
    borderRadius: '16px',
    minWidth: 190,
    boxShadow: '0 18px 45px rgba(30,27,75,0.16)',
    border: '1px solid #EEF0F6',
  },
}
const ACTION_MENU_ITEM = {
  py: 1.15,
  px: 1.5,
  mx: 0.75,
  borderRadius: '10px',
  fontWeight: 600,
}

const Users = () => {
  const currentUser = useAuthStore((s) => s.user)
  const isSuperAdmin = currentUser?.role === 'superadmin'
  const canAddUsers = hasPermission(currentUser, 'users', 'add')
  const queryClient = useQueryClient()
  const { focusRecord } = useListContext()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const login = useAuthStore((s) => s.login)
  const facilityIdParam = searchParams.get('facility_id')
  const searchField = searchParams.get('search_field') || 'all'
  const parsedFacilityId = facilityIdParam ? Number(facilityIdParam) : undefined
  const facilityId = parsedFacilityId && Number.isInteger(parsedFacilityId) && parsedFacilityId > 0
    ? parsedFacilityId
    : undefined

  const [search, setSearch] = useState(searchParams.get('search') || '')
  const [debouncedSearch, setDebouncedSearch] = useState(searchParams.get('search') || '')
  const [roleFilter, setRoleFilter] = useState('')
  const [page, setPage] = useState(0)
  const [rowsPerPage, setRowsPerPage] = useState(25)
  const [createOpen, setCreateOpen] = useState(false)
  const [addExistingOpen, setAddExistingOpen] = useState(false)
  const [editUser, setEditUser] = useState<UserData | null>(null)
  const [roleEditUser, setRoleEditUser] = useState<UserData | null>(null)
  const [permissionUser, setPermissionUser] = useState<UserData | null>(null)
  const [actionAnchor, setActionAnchor] = useState<HTMLElement | null>(null)
  const [actionUser, setActionUser] = useState<UserData | null>(null)
  const [selectedRole, setSelectedRole] = useState('')
  const [confirmDeactivate, setConfirmDeactivate] = useState<UserData | null>(null)
  const [confirmDelete, setConfirmDelete] = useState<UserData | null>(null)

  useEffect(() => {
    setSearch(searchParams.get('search') || '')
    setDebouncedSearch(searchParams.get('search') || '')
  }, [searchParams.get('search')])

  useEffect(() => {
    const handle = window.setTimeout(() => {
      setDebouncedSearch(search.trim())
      setPage(0)
    }, 350)

    return () => window.clearTimeout(handle)
  }, [search])

  useEffect(() => {
    setPage(0)
  }, [roleFilter, facilityId])

  const { data: selectedFacility, isLoading: isFacilityLoading, isError: isFacilityError } = useQuery({
    queryKey: ['facility', facilityId],
    queryFn: () => fetchFacility(facilityId!),
    enabled: facilityId !== undefined,
  })

  const openActions = (event: React.MouseEvent<HTMLElement>, user: UserData) => {
    setActionAnchor(event.currentTarget)
    setActionUser(user)
  }

  const closeActions = () => {
    setActionAnchor(null)
    setActionUser(null)
  }

  const openUserDetails = (user: UserData) => {
    if (!isSuperAdmin) return
    setEditUser(user)
  }

  const { data, isLoading, isFetching } = useQuery({
    queryKey: ['users', debouncedSearch, searchField, roleFilter, facilityId, page, rowsPerPage],
    queryFn: () => fetchUsers({
      search: debouncedSearch || undefined,
      search_field: searchField === 'all' ? undefined : searchField,
      role: roleFilter || undefined,
      facility_id: facilityId,
      skip: page * rowsPerPage,
      limit: rowsPerPage,
    }),
    placeholderData: previousData => previousData,
  })

  const deactivateMutation = useMutation({
    mutationFn: (id: number) => deactivateUser(id),
    onSuccess: (updated) => {
      queryClient.invalidateQueries({ queryKey: ['users'] })
      toast.success('User deactivated')
      focusRecord(`user-${updated.id}`, updated.full_name, {
        message: 'User deactivated',
        pathname: '/users',
        query: { search: updated.email },
      })
      setConfirmDeactivate(null)
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Failed to deactivate'),
  })

  const activateMutation = useMutation({
    mutationFn: (id: number) => activateUser(id),
    onSuccess: (updated) => {
      queryClient.invalidateQueries({ queryKey: ['users'] })
      toast.success('User activated')
      focusRecord(`user-${updated.id}`, updated.full_name, {
        message: 'User activated',
        pathname: '/users',
        query: { search: updated.email },
      })
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Failed to activate'),
  })

  const roleUpdateMutation = useMutation({
    mutationFn: ({ id, role }: { id: number; role: string }) => updateUserRole(id, role),
    onSuccess: (updated) => {
      queryClient.invalidateQueries({ queryKey: ['users'] })
      toast.success('Role updated')
      focusRecord(`user-${updated.id}`, updated.full_name, {
        message: 'User role updated',
        pathname: '/users',
        query: { search: updated.email },
      })
      setRoleEditUser(null)
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Failed to update role'),
  })

  const deleteMutation = useMutation({
    mutationFn: (id: number) => deleteUser(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['users'] })
      toast.success('User permanently deleted')
      setConfirmDelete(null)
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Failed to delete user'),
  })

  const impersonateMutation = useMutation({
    mutationFn: (id: number) => impersonateUser(id),
    onSuccess: (data) => {
      toast.success(`Logging in as ${data.user.full_name}...`)
      login(data.user, data.access_token)
      // Clear all cached data to prevent stale superadmin data rendering
      queryClient.clear()
      navigate('/dashboard', { replace: true })
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Failed to impersonate'),
  })

  const users = data?.items || []

  const getRoleLabel = (role: string) => {
    const found = ROLE_OPTIONS.find((r) => r.value === role)
    return found ? found.label : role
  }

  const clearFacilityFilter = () => {
    const nextParams = new URLSearchParams(searchParams)
    nextParams.delete('facility_id')
    setSearchParams(nextParams, { replace: true })
  }

  const handleSearchFieldChange = (value: string) => {
    const nextParams = new URLSearchParams(searchParams)
    if (value === 'all') nextParams.delete('search_field')
    else nextParams.set('search_field', value)
    setSearchParams(nextParams, { replace: true })
    setPage(0)
  }

  return (
    <Box className="page-enter">
      <PageHeader
        title="Users"
        subtitle="System users, their sign-in details and roles"
        icon={<UsersHeaderIcon />}
      />

      {facilityIdParam && !facilityId && (
        <Alert severity="warning" sx={{ mb: 2 }} action={<Button color="inherit" size="small" onClick={clearFacilityFilter}>Clear</Button>}>
          The facility filter is invalid.
        </Alert>
      )}

      {facilityId && (
        <Alert
          severity={isFacilityError ? 'error' : 'info'}
          icon={<BusinessIcon />}
          sx={{ mb: 2, borderRadius: '14px', alignItems: 'center' }}
          action={<Button color="inherit" size="small" onClick={clearFacilityFilter}>Show all users</Button>}
        >
          {isFacilityLoading
            ? 'Loading facility users...'
            : isFacilityError
              ? `Facility #${facilityId} is unavailable or outside your access.`
              : `Managing users assigned to ${selectedFacility?.name} (Facility #${facilityId}).`}
        </Alert>
      )}

      {/* Toolbar */}
      <Box sx={{ display: 'flex', gap: 2, mb: 3, alignItems: 'center', flexWrap: 'wrap' }}>
        <SearchFieldSelect
          value={searchField}
          options={USER_SEARCH_FIELDS}
          onChange={handleSearchFieldChange}
          ariaLabel="User search field"
        />
        <TextField
          size="small"
          placeholder={`Search ${USER_SEARCH_FIELDS.find((field) => field.value === searchField)?.label.toLowerCase() || 'users'}...`}
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          sx={{ width: 280 }}
          InputProps={{
            startAdornment: (
              <InputAdornment position="start">
                <SearchIcon sx={{ color: '#9CA3AF', fontSize: '1.2rem' }} />
              </InputAdornment>
            ),
          }}
        />
        <FormControl size="small" sx={{ minWidth: 160 }}>
          <InputLabel>Role Filter</InputLabel>
          <Select
            value={roleFilter}
            label="Role Filter"
            onChange={(e) => setRoleFilter(e.target.value)}
          >
            {ROLE_OPTIONS.map((r) => (
              <MenuItem key={r.value} value={r.value}>{r.label}</MenuItem>
            ))}
          </Select>
        </FormControl>
        <Box sx={{ flex: 1 }} />
        {isFetching && !isLoading && (
          <CircularProgress size={18} thickness={5} sx={{ color: '#6550BD' }} />
        )}
        {facilityId && selectedFacility && canAddUsers && (
          <Button
            variant="outlined"
            startIcon={<GroupAddOutlinedIcon />}
            onClick={() => setAddExistingOpen(true)}
            sx={{ borderRadius: '12px', fontWeight: 600 }}
          >
            Add Existing User
          </Button>
        )}
        {isSuperAdmin && (
          <Button
            variant="contained"
            startIcon={<PersonAddIcon />}
            onClick={() => setCreateOpen(true)}
            disabled={Boolean(facilityId) && !selectedFacility}
            sx={{
              background: '#6550BD',
              boxShadow: '0 4px 14px rgba(16,24,40,0.08)',
            }}
          >
            Create User
          </Button>
        )}
      </Box>

      {/* Table */}
      {isLoading ? (
        <Box sx={{ display: 'flex', justifyContent: 'center', py: 8 }}>
          <CircularProgress sx={{ color: '#6550BD' }} />
        </Box>
      ) : (
        <TableContainer component={Paper} className="list-scroll-panel" sx={{ borderRadius: '16px' }}>
          <Table stickyHeader>
            <TableHead>
              <TableRow>
                <TableCell>User</TableCell>
                <TableCell>Email</TableCell>
                <TableCell>Role</TableCell>
                <TableCell>Type</TableCell>
                <TableCell>Facilities</TableCell>
                <TableCell>Status</TableCell>
                {isSuperAdmin && <TableCell align="right">Actions</TableCell>}
              </TableRow>
            </TableHead>
            <TableBody>
              {users.length === 0 ? (
                <TableRow>
                  <TableCell colSpan={isSuperAdmin ? 7 : 6} align="center" sx={{ py: 6 }}>
                    <Typography color="text.secondary">No users found</Typography>
                  </TableCell>
                </TableRow>
              ) : (
                users.map((u) => (
                  <ContextTableRow
                    key={u.id}
                    recordKey={`user-${u.id}`}
                    recordLabel={u.full_name}
                    sx={{ '&:hover': { backgroundColor: '#FAFAFF' } }}
                  >
                    <TableCell>
                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5 }}>
                        <Avatar
                          sx={{
                            width: 36, height: 36,
                            backgroundColor: ROLE_COLORS[u.role] || '#6550BD',
                            fontSize: '0.85rem', fontWeight: 700,
                          }}
                        >
                          {u.full_name.split(' ').map(n => n[0]).join('').toUpperCase().slice(0, 2)}
                        </Avatar>
                        <Box sx={{ minWidth: 0, maxWidth: 190 }}>
                          <ClippedTooltipText value={u.full_name} fontWeight={600} textSx={{ fontSize: '0.875rem' }} onClick={isSuperAdmin ? () => openUserDetails(u) : undefined} />
                          <ClippedTooltipText value={`@${u.username}`} variant="caption" color="#9CA3AF" fontWeight={500} onClick={isSuperAdmin ? () => openUserDetails(u) : undefined} />
                        </Box>
                      </Box>
                    </TableCell>
                    <TableCell>
                      <ClippedTooltipText value={u.email} onClick={isSuperAdmin ? () => openUserDetails(u) : undefined} />
                    </TableCell>
                    <TableCell>
                      {isSuperAdmin ? (
                        <Chip
                          label={getRoleLabel(u.role)}
                          size="small"
                          onClick={() => { setRoleEditUser(u); setSelectedRole(u.role) }}
                          sx={{
                            backgroundColor: `${ROLE_COLORS[u.role] || '#6550BD'}18`,
                            color: ROLE_COLORS[u.role] || '#6550BD',
                            fontWeight: 600,
                            cursor: 'pointer',
                            '&:hover': { opacity: 0.8 },
                          }}
                        />
                      ) : (
                        <Chip
                          label={getRoleLabel(u.role)}
                          size="small"
                          sx={{
                            backgroundColor: `${ROLE_COLORS[u.role] || '#6550BD'}18`,
                            color: ROLE_COLORS[u.role] || '#6550BD',
                            fontWeight: 600,
                          }}
                        />
                      )}
                      {isAdditionalTechnician(u) && (
                        <Chip
                          label="+ Technician"
                          size="small"
                          sx={{
                            ml: 0.5,
                            backgroundColor: `${ROLE_COLORS.technician}18`,
                            color: ROLE_COLORS.technician,
                            fontWeight: 600,
                          }}
                        />
                      )}
                    </TableCell>
                    <TableCell>
                      <Chip
                        label={u.user_type === 'client' ? 'Client' : 'Employee'}
                        size="small"
                        variant="outlined"
                        sx={{ fontWeight: 500 }}
                      />
                    </TableCell>
                    <TableCell>
                      {u.facilities && u.facilities.length > 0 ? (
                        <ClippedTooltipText value={u.facilities.map(f => f.name).join(', ')} field maxWidth={240} />
                      ) : (
                        <Typography variant="caption" sx={{ color: '#D1D5DB' }}>—</Typography>
                      )}
                    </TableCell>

                    <TableCell>
                      <Chip
                        label={u.is_active ? 'Active' : 'Inactive'}
                        size="small"
                        sx={{
                          backgroundColor: u.is_active ? '#ECFDF5' : '#FEF2F2',
                          color: u.is_active ? '#059669' : '#DC2626',
                          fontWeight: 600,
                        }}
                      />
                    </TableCell>
                    {isSuperAdmin && (
                      <TableCell align="right">
                        <Tooltip title="Actions" arrow>
                          <IconButton
                            size="small"
                            onClick={(event) => openActions(event, u)}
                            sx={{ borderRadius: '12px', bgcolor: '#F3F4F6', color: '#6550BD', '&:hover': { bgcolor: '#F2F0FA' } }}
                          >
                            <MoreVertIcon fontSize="small" />
                          </IconButton>
                        </Tooltip>
                      </TableCell>
                    )}
                  </ContextTableRow>
                ))
              )}
            </TableBody>
          </Table>
        </TableContainer>
      )}

      {/* Total count */}
      {data && (
        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mt: 2, gap: 2, flexWrap: 'wrap' }}>
          <Typography variant="caption" sx={{ color: '#9CA3AF' }}>
            Showing {users.length} of {data.total} users
          </Typography>
          <TablePagination
            component="div"
            count={data.total}
            page={page}
            onPageChange={(_, nextPage) => setPage(nextPage)}
            rowsPerPage={rowsPerPage}
            onRowsPerPageChange={(event) => {
              setRowsPerPage(Number(event.target.value))
              setPage(0)
            }}
            rowsPerPageOptions={[25, 50, 100]}
          />
        </Box>
      )}

      <Menu anchorEl={actionAnchor} open={Boolean(actionAnchor)} onClose={closeActions} PaperProps={ACTION_MENU_PAPER}>
        {actionUser && (
          <MenuItem sx={ACTION_MENU_ITEM} onClick={() => { setEditUser(actionUser); closeActions() }}>
            <ListItemIcon><EditIcon fontSize="small" sx={{ color: '#6550BD' }} /></ListItemIcon>
            Edit User
          </MenuItem>
        )}
        {actionUser && (
          <MenuItem sx={ACTION_MENU_ITEM} onClick={() => { setPermissionUser(actionUser); closeActions() }}>
            <ListItemIcon><SecurityIcon fontSize="small" sx={{ color: '#4F46E5' }} /></ListItemIcon>
            Edit Permissions
          </MenuItem>
        )}
        {actionUser && (
          <MenuItem
            sx={ACTION_MENU_ITEM}
            disabled={impersonateMutation.isPending || actionUser.id === currentUser?.id}
            onClick={() => { impersonateMutation.mutate(actionUser.id); closeActions() }}
          >
            <ListItemIcon>
              {impersonateMutation.isPending ? <CircularProgress size={18} /> : <LoginIcon fontSize="small" sx={{ color: '#6550BD' }} />}
            </ListItemIcon>
            Login as User
          </MenuItem>
        )}
        {actionUser && actionUser.is_active && (
          <MenuItem sx={ACTION_MENU_ITEM} onClick={() => { setConfirmDeactivate(actionUser); closeActions() }}>
            <ListItemIcon><BlockIcon fontSize="small" sx={{ color: '#EF4444' }} /></ListItemIcon>
            Deactivate
          </MenuItem>
        )}
        {actionUser && !actionUser.is_active && (
          <MenuItem sx={ACTION_MENU_ITEM} onClick={() => { activateMutation.mutate(actionUser.id); closeActions() }}>
            <ListItemIcon><CheckCircleIcon fontSize="small" sx={{ color: '#10B981' }} /></ListItemIcon>
            Activate
          </MenuItem>
        )}
        {actionUser && (
          <MenuItem
            sx={ACTION_MENU_ITEM}
            disabled={actionUser.id === currentUser?.id}
            onClick={() => { setConfirmDelete(actionUser); closeActions() }}
          >
            <ListItemIcon><DeleteIcon fontSize="small" sx={{ color: '#EF4444' }} /></ListItemIcon>
            Delete Permanently
          </MenuItem>
        )}
      </Menu>

      {/* Create User Modal */}
      <CreateUserModal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        facilityContext={facilityId && selectedFacility
          ? { id: facilityId, name: selectedFacility.name }
          : undefined}
      />

      {facilityId && selectedFacility && (
        <AddExistingUserModal
          open={addExistingOpen}
          onClose={() => setAddExistingOpen(false)}
          facility={{ id: facilityId, name: selectedFacility.name }}
        />
      )}

      {/* Edit User Modal */}
      {editUser && (
        <EditUserModal
          open={!!editUser}
          user={editUser}
          onClose={() => setEditUser(null)}
        />
      )}

      <PermissionEditorModal
        open={!!permissionUser}
        user={permissionUser}
        onClose={() => setPermissionUser(null)}
      />

      {/* Quick Role Change Dialog */}
      <Dialog open={!!roleEditUser} onClose={() => setRoleEditUser(null)} maxWidth="xs" fullWidth>
        <DialogTitle sx={{ fontWeight: 700 }}>Change Role</DialogTitle>
        <DialogContent>
          {roleEditUser && (
            <Box sx={{ pt: 1 }}>
              <Typography variant="body2" sx={{ mb: 2, color: '#6B7280' }}>
                Changing role for <strong>{roleEditUser.full_name}</strong>
              </Typography>
              <FormControl fullWidth size="small">
                <InputLabel>Role</InputLabel>
                <Select value={selectedRole} label="Role" onChange={(e) => setSelectedRole(e.target.value)}>
                  {ROLE_OPTIONS.filter(r => r.value).map((r) => (
                    <MenuItem key={r.value} value={r.value}>{r.label}</MenuItem>
                  ))}
                </Select>
              </FormControl>
            </Box>
          )}
        </DialogContent>
        <DialogActions sx={{ px: 3, pb: 2 }}>
          <Button onClick={() => setRoleEditUser(null)}>Cancel</Button>
          <Button
            variant="contained"
            onClick={() => roleEditUser && roleUpdateMutation.mutate({ id: roleEditUser.id, role: selectedRole })}
            disabled={roleUpdateMutation.isPending}
          >
            {roleUpdateMutation.isPending ? <CircularProgress size={20} /> : 'Update Role'}
          </Button>
        </DialogActions>
      </Dialog>

      {/* Confirm Deactivate Dialog */}
      <Dialog open={!!confirmDeactivate} onClose={() => setConfirmDeactivate(null)} maxWidth="xs" fullWidth>
        <DialogTitle sx={{ fontWeight: 700, color: '#EF4444' }}>Deactivate User</DialogTitle>
        <DialogContent>
          <Alert severity="warning" sx={{ mt: 1, borderRadius: '12px' }}>
            This will prevent <strong>{confirmDeactivate?.full_name}</strong> from logging in. You can reactivate later.
          </Alert>
        </DialogContent>
        <DialogActions sx={{ px: 3, pb: 2 }}>
          <Button onClick={() => setConfirmDeactivate(null)}>Cancel</Button>
          <Button
            variant="contained"
            color="error"
            onClick={() => confirmDeactivate && deactivateMutation.mutate(confirmDeactivate.id)}
            disabled={deactivateMutation.isPending}
          >
            {deactivateMutation.isPending ? <CircularProgress size={20} /> : 'Deactivate'}
          </Button>
        </DialogActions>
      </Dialog>

      {/* Confirm Delete Dialog */}
      <Dialog open={!!confirmDelete} onClose={() => setConfirmDelete(null)} maxWidth="xs" fullWidth>
        <DialogTitle sx={{ fontWeight: 700, color: '#DC2626' }}>Delete User Permanently</DialogTitle>
        <DialogContent>
          <Alert severity="error" sx={{ mt: 1, borderRadius: '12px' }}>
            Are you sure you want to delete <strong>{confirmDelete?.full_name}</strong>? This action is <strong>irreversible</strong> and will remove all their system associations.
          </Alert>
        </DialogContent>
        <DialogActions sx={{ px: 3, pb: 2 }}>
          <Button onClick={() => setConfirmDelete(null)}>Cancel</Button>
          <Button
            variant="contained"
            color="error"
            onClick={() => confirmDelete && deleteMutation.mutate(confirmDelete.id)}
            disabled={deleteMutation.isPending}
            sx={{ fontWeight: 700 }}
          >
            {deleteMutation.isPending ? <CircularProgress size={20} /> : 'Delete Permanently'}
          </Button>
        </DialogActions>
      </Dialog>
    </Box>
  )
}

export default Users
