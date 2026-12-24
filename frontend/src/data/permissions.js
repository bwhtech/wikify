// Functions (not module-level constants) because dev mode populates `window` after imports run.
function perms() {
	return window.permissions || {};
}

export function hasDeskAccess() {
	return Boolean(window.has_desk_access);
}

export function canCreateProject() {
	return Boolean(perms().can_create_project);
}

export function canWriteProject() {
	return Boolean(perms().can_write_project);
}

export function canDeleteProject() {
	return Boolean(perms().can_delete_project);
}

export function canCreateImport() {
	return Boolean(perms().can_create_import);
}

export function canWriteImport() {
	return Boolean(perms().can_write_import);
}

export function canDeleteImport() {
	return Boolean(perms().can_delete_import);
}

export function canManageSettings() {
	return Boolean(perms().can_manage_settings);
}

export function canManageModelKey() {
	return Boolean(perms().can_manage_model_key);
}

export function canOpenAssistant() {
	return Boolean(perms().can_open_assistant);
}

export function canUseAssistant() {
	return Boolean(perms().can_use_assistant);
}

export function canManageFilters() {
	return Boolean(perms().can_manage_filters);
}
