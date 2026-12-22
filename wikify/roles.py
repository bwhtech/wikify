# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
"""Wikify roles and role helpers.

Two product roles govern access to Wikify:

- ``Wikify Admin``: full CRUD, curation, review, publishing, filters, and settings.
- ``Wikify User``: read-only access to projects, documents, wiki pages, search, and
  read-only assistant queries.

``System Manager`` (and ``Administrator``) keep full admin access alongside ``Wikify Admin``.
"""

from __future__ import annotations

import frappe

WIKIFY_ADMIN = "Wikify Admin"
WIKIFY_USER = "Wikify User"

WIKIFY_ROLES = (WIKIFY_USER, WIKIFY_ADMIN)
ADMIN_ROLES = ("System Manager", WIKIFY_ADMIN)

_ROLE_DEFAULTS = {
	WIKIFY_ADMIN: {"desk_access": 1},
	WIKIFY_USER: {"desk_access": 0},
}


def is_wikify_admin(user: str | None = None) -> bool:
	"""True for Administrator, System Manager, or Wikify Admin."""
	user = user or frappe.session.user
	if user == "Administrator":
		return True
	return not set(ADMIN_ROLES).isdisjoint(frappe.get_roles(user))


def only_for_admin() -> None:
	"""Raise PermissionError unless the current user is an admin."""
	frappe.only_for(ADMIN_ROLES)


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
