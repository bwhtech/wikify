# Copyright (c) 2026, BWH and Contributors
# See license.txt

import frappe
from frappe import _
from frappe.core.api.file import get_max_file_size
from frappe.utils import get_system_timezone

from wikify.agent.flow import can_open_assistant, can_use_assistant
from wikify.api.permission import has_app_permission
from wikify.roles import can_manage_wikify

no_cache = 1


def get_context(context):
	"""Server-side gate + boot payload for the Wikify SPA.

	Guests are bounced to the login screen (with a redirect back to /wikify);
	authenticated users without Wikify access get 403; permitted users get the
	boot dict that main.js reads off `window`.
	"""
	if frappe.session.user == "Guest":
		frappe.local.flags.redirect_location = "/login?redirect-to=/wikify"
		raise frappe.Redirect

	if not has_app_permission():
		frappe.throw(_("You do not have permission to access Wikify."), frappe.PermissionError)

	csrf_token = frappe.sessions.get_csrf_token()
	frappe.db.commit()

	context.boot = get_boot()
	context.boot.csrf_token = csrf_token
	context.csrf_token = csrf_token
	return context


@frappe.whitelist(methods=["POST"], allow_guest=True, rate_limit=None)
def get_context_for_dev():
	"""Dev-only: vite dev server fetches boot values to put on `window`."""
	if not frappe.conf.developer_mode:
		frappe.throw("This method is only meant for developer mode")
	return get_boot()


def get_boot():
	user_type = (
		"System User"
		if frappe.session.user == "Administrator"
		else frappe.db.get_value("User", frappe.session.user, "user_type")
	)
	return frappe._dict(
		{
			"frappe_version": frappe.__version__,
			"site_name": frappe.local.site,
			"default_route": "/",
			"read_only_mode": frappe.flags.read_only,
			"max_file_size": get_max_file_size(),
			"system_timezone": get_system_timezone(),
			"socketio_port": frappe.conf.socketio_port,
			"developer_mode": bool(frappe.conf.developer_mode),
			"has_desk_access": user_type == "System User",
			"permissions": {
				"can_create_project": bool(frappe.has_permission("Wikify Project", "create")),
				"can_write_project": bool(frappe.has_permission("Wikify Project", "write")),
				"can_delete_project": bool(frappe.has_permission("Wikify Project", "delete")),
				"can_create_import": bool(frappe.has_permission("Wikify Import", "create")),
				"can_write_import": bool(frappe.has_permission("Wikify Import", "write")),
				"can_delete_import": bool(frappe.has_permission("Wikify Import", "delete")),
				"can_manage_settings": bool(frappe.has_permission("Wikify Settings", "write")),
				"can_manage_model_key": 1 in frappe.get_meta("Wikify Settings").get_permlevel_access("write"),
				"can_manage_filters": can_manage_wikify(),
				"can_open_assistant": can_open_assistant(),
				"can_use_assistant": can_use_assistant(),
			},
		}
	)
