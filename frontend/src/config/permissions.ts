/**
 * Canonical user permission system.
 *
 * Roles provide safe defaults. A user's saved permission matrix overrides those
 * defaults per module/action. `index` means module access: if index is false,
 * the module should not appear in navigation and direct routes should be blocked.
 *
 * _ROLE_PERMISSIONS mirrors backend app/utils/permissions.py _ROLE_PERMISSIONS.
 * Update both files together whenever defaults change.
 */

export type PermissionAction = 'index' | 'view' | 'add' | 'edit' | 'delete'

export type Module =
  | 'dashboard'
  | 'facilities'
  | 'users'
  | 'service-requests'
  | 'inspections'
  | 'sales'
  | 'rentals'
  | 'facility-inventory'
  | 'inventory'
  | 'test-equipment'
  | 'leads'
  | 'reports'
  | 'attendance'
  | 'billing'
  | 'hr'
  | 'my-attendance'
  | 'company-policies'
  | 'my-timesheets'
  | 'my-leave'
  | 'chat'
  | 'calendar'

export interface PermissionRule {
  index: boolean
  view: boolean
  add: boolean
  edit: boolean
  delete: boolean
  scope: string
  /**
   * Shown in the person's menu with a lock, opening a "subscription required"
   * page. It grants nothing: the server clears every action when it is saved.
   */
  locked?: boolean
}

export type PermissionMatrix = Record<string, PermissionRule>

export interface PermissionUser {
  role?: string
  permissions?: PermissionMatrix
  // Also works as a technician on top of their role. Mirrors
  // is_additional_technician on the server: never for a technician (no-op)
  // or a client (refused).
  is_technician?: boolean
}

/** Flagged to work as a technician on top of a different role. */
export const isAdditionalTechnician = (user: PermissionUser | null | undefined): boolean =>
  Boolean(user?.is_technician) && user?.role !== 'technician' && user?.role !== 'client'

/** A technician by role, or a user flagged to work as one. */
export const actsAsTechnician = (user: PermissionUser | null | undefined): boolean =>
  user?.role === 'technician' || isAdditionalTechnician(user)

export const ACTIONS: PermissionAction[] = ['index', 'view', 'add', 'edit', 'delete']

export const MODULES: Array<{ key: Module; label: string }> = [
  { key: 'dashboard', label: 'Dashboard' },
  { key: 'facilities', label: 'Facilities' },
  { key: 'users', label: 'Users' },
  { key: 'service-requests', label: 'Service Requests' },
  { key: 'inspections', label: 'Inspections' },
  { key: 'sales', label: 'Sales' },
  { key: 'rentals', label: 'Rentals' },
  { key: 'facility-inventory', label: 'Facility Inventory' },
  { key: 'inventory', label: 'Parts Inventory' },
  { key: 'test-equipment', label: 'Test Equipment' },
  { key: 'leads', label: 'Leads' },
  { key: 'reports', label: 'Reports' },
  { key: 'billing', label: 'Billing' },
  { key: 'hr', label: 'HR' },
  { key: 'attendance', label: 'Smart Attendance' },
  { key: 'my-attendance', label: 'My Attendance' },
  { key: 'company-policies', label: 'Policies & Notices' },
  { key: 'my-timesheets', label: 'My Timesheets' },
  { key: 'my-leave', label: 'My Leave' },
  { key: 'chat', label: 'Chat' },
  { key: 'calendar', label: 'Calendar' },
]

// ── Action flag sets ──────────────────────────────────────────────────────────

type ActionFlags = { index: boolean; view: boolean; add: boolean; edit: boolean; delete: boolean }

const _V: ActionFlags  = { index: true,  view: true,  add: false, edit: false, delete: false }
const _W: ActionFlags  = { index: true,  view: true,  add: true,  edit: true,  delete: false }
const _F: ActionFlags  = { index: true,  view: true,  add: true,  edit: true,  delete: true  }
const _NO: ActionFlags = { index: false, view: false, add: false, edit: false, delete: false }

// ── Per-role default permission table ────────────────────────────────────────
// Mirrors backend app/utils/permissions.py _ROLE_PERMISSIONS exactly.

const _ROLE_PERMISSIONS: Record<string, Partial<Record<Module, ActionFlags>>> = {
  superadmin: Object.fromEntries(MODULES.map((m) => [m.key, _F])) as Record<Module, ActionFlags>,

  admin: {
    dashboard:          _F,
    facilities:         _F,
    users:              _V,
    'service-requests': _F,
    inspections:        _F,
    sales:              _F,
    rentals:            _F,
    'facility-inventory': _F,
    inventory:          _F,
    'test-equipment':   _F,
    reports:            _F,
    billing:            _F,
    leads:              _F,
    hr:                 _F,
    attendance:         _F,
    'my-timesheets':    _W,
    'my-leave':         _W,
    chat:               _W,
    calendar:           _W,
    'my-attendance':    _V,
    'company-policies': _V,
  },

  hr_manager: {
    dashboard:       _V,
    facilities:      _V,
    users:           _F,
    hr:              _F,
    attendance:      _F,
    'my-timesheets': _W,
    'my-leave':      _W,
    chat:            _W,
    calendar:        _W,
    'my-attendance':    _V,
    'company-policies': _V,
  },

  facility_admin: {
    dashboard:          _V,
    facilities:         _V,
    'service-requests': _W,
    sales:              _W,
    rentals:            _W,
    'facility-inventory': _W,
    inventory:          _W,
    'test-equipment':   _W,
    billing:            _W,
    attendance:         _W,
    'my-timesheets':    _W,
    'my-leave':         _W,
    chat:               _W,
    calendar:           _W,
    'my-attendance':    _V,
    'company-policies': _V,
  },

  facility_manager: {
    dashboard:          _V,
    facilities:         _V,
    'service-requests': _W,
    sales:              _W,
    rentals:            _W,
    'facility-inventory': _W,
    inventory:          _W,
    'test-equipment':   _W,
    billing:            _W,
    attendance:         _W,
    'my-timesheets':    _W,
    'my-leave':         _W,
    chat:               _W,
    calendar:           _W,
    'my-attendance':    _V,
    'company-policies': _V,
  },

  technician: {
    dashboard:          _V,
    facilities:         _V,
    'service-requests': _W,
    inspections:        _W,
    'facility-inventory': _V,
    inventory:          _W,
    'test-equipment':   _V,
    'my-timesheets':    _W,
    'my-leave':         _W,
    chat:               _W,
    calendar:           _W,
    'my-attendance':    _V,
    'company-policies': _V,
  },

  employee: {
    dashboard:          _V,
    facilities:         _V,
    'service-requests': _W,
    'facility-inventory': _V,
    'my-timesheets':    _W,
    'my-leave':         _W,
    chat:               _W,
    calendar:           _W,
    'my-attendance':    _V,
    'company-policies': _V,
  },

  client: {
    dashboard:          _V,
    facilities:         _V,
    'service-requests': _W,
    inspections:        _V,
    'facility-inventory': _V,
    billing:            _W,
    calendar:           _V,
  },
}

// Derived ROLE_PERMISSIONS: role → list of modules accessible by default
export const ROLE_PERMISSIONS: Record<string, Module[]> = Object.fromEntries(
  Object.entries(_ROLE_PERMISSIONS).map(([role, perms]) => [
    role,
    Object.entries(perms)
      .filter(([, v]) => v?.index)
      .map(([k]) => k as Module),
  ])
)

export const ROLE_SCOPE: Record<string, string> = {
  superadmin:       'all',
  admin:            'all',
  facility_admin:   'facility',
  facility_manager: 'facility',
  technician:       'assigned',
  hr_manager:       'all',
  employee:         'own',
  client:           'facility',
}

const MODULE_ALIASES: Record<string, Module> = {
  service_requests:      'service-requests',
  test_equipment:        'test-equipment',
  facility_inventory:    'facility-inventory',
  equipment:             'facility-inventory',
  inventory_parts:       'inventory',
  inventory_tiers:       'inventory',
  inspection_quotations: 'inspections',
  audit_logs:            'dashboard',
}

const canonicalModule = (module: string): Module | null => {
  if (MODULES.some((item) => item.key === module)) return module as Module
  return MODULE_ALIASES[module] ?? null
}

export const emptyRule = (scope = 'none'): PermissionRule => ({
  index: false,
  view: false,
  add: false,
  edit: false,
  delete: false,
  scope,
})

export const defaultRuleFor = (role: string | undefined, module: Module): PermissionRule => {
  const rolePerms = role ? _ROLE_PERMISSIONS[role] : undefined
  const actions = rolePerms?.[module] ?? _NO
  const scope = actions.index ? (ROLE_SCOPE[role || ''] || 'own') : 'none'
  return { ...actions, scope }
}

export const buildDefaultPermissionMatrix = (role: string | undefined): PermissionMatrix =>
  MODULES.reduce<PermissionMatrix>((acc, module) => {
    acc[module.key] = defaultRuleFor(role, module.key)
    return acc
  }, {})

export const normalizePermissionMatrix = (matrix?: PermissionMatrix): PermissionMatrix => {
  const normalized: PermissionMatrix = {}
  Object.entries(matrix || {}).forEach(([rawKey, rule]) => {
    const module = canonicalModule(rawKey)
    if (!module) return
    const current = normalized[module] || emptyRule(rule.scope || 'own')
    const locked = Boolean(current.locked || rule.locked)
    normalized[module] = locked
      // A lock grants nothing, as the server saves it.
      ? { ...emptyRule('none'), locked: true }
      : {
        index: Boolean(current.index || rule.index),
        view: Boolean(current.view || rule.view),
        add: Boolean(current.add || rule.add),
        edit: Boolean(current.edit || rule.edit),
        delete: Boolean(current.delete || rule.delete),
        scope: rule.scope || current.scope || 'own',
      }
  })
  return normalized
}

const hasCustomRule = (user: PermissionUser | null | undefined, module: Module) => {
  const normalized = normalizePermissionMatrix(user?.permissions)
  return Boolean(normalized[module])
}

export function getPermissionRule(
  user: PermissionUser | null | undefined,
  module: Module | string,
): PermissionRule {
  const canonical = canonicalModule(module)
  if (!canonical) return emptyRule()
  const saved = normalizePermissionMatrix(user?.permissions)[canonical]
  if (saved) return saved
  const own = defaultRuleFor(user?.role, canonical)
  if (!isAdditionalTechnician(user)) return own
  // The technician's defaults, added on top of the role's own -- the same
  // merge the server makes. A saved rule above always wins.
  const technician = defaultRuleFor('technician', canonical)
  return {
    index: own.index || technician.index,
    view: own.view || technician.view,
    add: own.add || technician.add,
    edit: own.edit || technician.edit,
    delete: own.delete || technician.delete,
    scope: own.index ? own.scope : technician.scope,
  }
}

export function hasPermission(
  userOrRole: PermissionUser | string | null | undefined,
  module: Module | string,
  action: PermissionAction = 'index',
): boolean {
  const user = typeof userOrRole === 'string' ? { role: userOrRole } : userOrRole
  const rule = getPermissionRule(user, module)
  return Boolean(rule[action])
}

export function canAccessModule(user: PermissionUser | null | undefined, module: Module | string): boolean {
  return hasPermission(user, module, 'index')
}

/** Locked for this person: in their menu with a lock, opening the "subscription required" page. */
export function isModuleLocked(user: PermissionUser | null | undefined, module: Module | string): boolean {
  const canonical = canonicalModule(module)
  if (!canonical) return false
  const saved = normalizePermissionMatrix(user?.permissions)[canonical]
  return Boolean(saved?.locked) && !saved?.index
}

export function getLockedModules(user: PermissionUser | null | undefined): Module[] {
  return MODULES.map((module) => module.key).filter((module) => isModuleLocked(user, module))
}

export const moduleLabel = (module: Module | string): string => MODULES.find((item) => item.key === module)?.label || String(module)

export function getVisibleModules(userOrRole: PermissionUser | string | null | undefined): Module[] {
  const user = typeof userOrRole === 'string' ? { role: userOrRole } : userOrRole
  return MODULES
    .map((module) => module.key)
    .filter((module) => {
      if (hasCustomRule(user, module)) return canAccessModule(user, module)
      if (user?.role && ROLE_PERMISSIONS[user.role]?.includes(module)) return true
      return isAdditionalTechnician(user) && ROLE_PERMISSIONS.technician.includes(module)
    })
}

export function enabledPermissionCount(user: PermissionUser | null | undefined): number {
  const matrix = normalizePermissionMatrix(user?.permissions)
  if (!Object.keys(matrix).length) return getVisibleModules(user).reduce((sum, module) => {
    const rule = defaultRuleFor(user?.role, module)
    return sum + ACTIONS.filter((action) => rule[action]).length
  }, 0)
  return Object.values(matrix).reduce((sum, rule) => (
    sum + ACTIONS.filter((action) => rule[action]).length
  ), 0)
}
