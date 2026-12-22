# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
"""Wikify roles and role helpers.

Three product roles govern access to Wikify:

- ``Wikify Admin``: full CRUD, curation, review, publishing, filters, and settings.
- ``Wikify Manager``: everything an admin can do, except delete projects and documents, read
  other people's chats, or see and change the OpenRouter key.
- ``Wikify User``: read-only access to projects, documents, wiki pages, search, and
  read-only assistant queries.

``System Manager`` (and ``Administrator``) keep full admin access alongside ``Wikify Admin``.
"""

from __future__ import annotations

import frappe

WIKIFY_ADMIN = "Wikify Admin"
WIKIFY_MANAGER = "Wikify Manager"
WIKIFY_USER = "Wikify User"

WIKIFY_ROLES = (WIKIFY_USER, WIKIFY_MANAGER, WIKIFY_ADMIN)
ADMIN_ROLES = ("System Manager", WIKIFY_ADMIN)
MANAGER_ROLES = (*ADMIN_ROLES, WIKIFY_MANAGER)

_ROLE_DEFAULTS = {
	WIKIFY_ADMIN: {"desk_access": 1},
	WIKIFY_MANAGER: {"desk_access": 1},
	WIKIFY_USER: {"desk_access": 0},
}


def is_wikify_admin(user: str | None = None) -> bool:
	"""True for Administrator, System Manager, or Wikify Admin."""
	return _has_any_role(ADMIN_ROLES, user)


def can_manage_wikify(user: str | None = None) -> bool:
	"""True for admins and Wikify Managers, who can change everything in Wikify."""
	return _has_any_role(MANAGER_ROLES, user)


def _has_any_role(roles: tuple[str, ...], user: str | None) -> bool:
	user = user or frappe.session.user
	return user == "Administrator" or not set(roles).isdisjoint(frappe.get_roles(user))


def only_for_managers() -> None:
	"""Raise PermissionError unless the current user can manage Wikify."""
	frappe.only_for(MANAGER_ROLES)


def ensure_roles() -> None:
	"""Create missing Wikify roles without altering existing ones.

	Never writes to an existing Role row so site operators stay free to adjust
	``desk_access`` and migrations never re-trigger ``Role.on_update``.
	"""
	for role_name, defaults in _ROLE_DEFAULTS.items():
		if frappe.db.exists("Role", role_name):
			continue
		frappe.get_doc(
			{
				"doctype": "Role",
				"role_name": role_name,
				**defaults,
			}
		).insert(ignore_permissions=True)
