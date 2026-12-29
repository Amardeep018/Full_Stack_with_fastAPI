export const ROLE_MENU_ORDER = [
  "super_admin",
  "moderator",
  "service_provider",
  "end_user",
];

export const ROLE_KEY_TO_DISPLAY = {
  super_admin: "Super Admin",
  moderator: "Moderator",
  service_provider: "Service Provider",
  end_user: "End User",
};

export const DISPLAY_TO_ROLE_KEY = {
  "Super Admin": "super_admin",
  Moderator: "moderator",
  "Service Provider": "service_provider",
  "End User": "end_user",
};

/**
 * Normalize roles from `roles[]`, `roleKey`, or display `role` string.
 * Falls back to `["end_user"]` only when no valid role is provided.
 */
export function resolveActiveRoleKeys({ roles, roleKey, role } = {}) {
  const collected = new Set();

  if (Array.isArray(roles)) {
    for (const r of roles) {
      if (r && ROLE_KEY_TO_DISPLAY[r]) collected.add(r);
    }
  }
  if (roleKey && ROLE_KEY_TO_DISPLAY[roleKey]) {
    collected.add(roleKey);
  }
  if (role && DISPLAY_TO_ROLE_KEY[role]) {
    collected.add(DISPLAY_TO_ROLE_KEY[role]);
  }

  if (collected.size === 0) {
    return ["end_user"];
  }

  return ROLE_MENU_ORDER.filter((key) => collected.has(key));
}

/**
 * Build a deduplicated union of sidebar navigation items across all roles
 * the authenticated user holds, preserving canonical role ordering.
 */
export function buildNavigationForRoles(navigationByRole, roleInput = {}) {
  const activeRoleKeys = resolveActiveRoleKeys(roleInput);
  const seenPaths = new Set();
  const combined = [];

  for (const key of activeRoleKeys) {
    const displayName = ROLE_KEY_TO_DISPLAY[key];
    const items = navigationByRole[displayName] || [];
    for (const item of items) {
      if (!seenPaths.has(item.path)) {
        seenPaths.add(item.path);
        combined.push(item);
      }
    }
  }

  return {
    activeRoleKeys,
    displayLabels: activeRoleKeys.map((k) => ROLE_KEY_TO_DISPLAY[k]),
    items: combined,
  };
}
