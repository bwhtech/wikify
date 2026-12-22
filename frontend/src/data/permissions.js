// Functions (not module-level constants) because dev mode populates `window` after imports run.
function perms() {
	return window.permissions || {};
}

export function isWikifyAdmin() {
	return Boolean(window.is_wikify_admin || window.is_system_manager);
}

export function hasDeskAccess() {
	return Boolean(window.has_desk_access ?? isWikifyAdmin());
}

export function canCreateProject() {
	return Boolean(perms().can_create_project ?? isWikifyAdmin());
}

export function canWriteProject() {
	return Boolean(perms().can_write_project ?? isWikifyAdmin());
}

export function canDeleteProject() {
	return Boolean(perms().can_delete_project ?? isWikifyAdmin());
}

export function canCreateImport() {
	return Boolean(perms().can_create_import ?? isWikifyAdmin());
}

export function canWriteImport() {
	return Boolean(perms().can_write_import ?? isWikifyAdmin());
}

export function canDeleteImport() {
	return Boolean(perms().can_delete_import ?? isWikifyAdmin());
}

export function canManageSettings() {
	return Boolean(perms().can_manage_settings ?? isWikifyAdmin());
}

export function canManageFilters() {
	return Boolean(perms().can_manage_filters ?? isWikifyAdmin());
}
