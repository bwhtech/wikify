import { call, dialog } from "frappe-ui";
import { serverMessage } from "@/utils/format";

export function singularLabel(filter) {
	const raw = (filter?.label || "").trim().toLowerCase();
	if (!raw) return "value";
	if (raw.endsWith("ies") && raw.length > 4) return `${raw.slice(0, -3)}y`;
	if (raw.endsWith("ses") && raw.length > 4) return raw.slice(0, -2);
	if (raw.endsWith("s") && !raw.endsWith("ss") && !raw.endsWith("us") && !raw.endsWith("is")) {
		return raw.slice(0, -1);
	}
	return raw;
}

export function pluralLabel(filter) {
	const raw = (filter?.plural_label || filter?.label || "values").trim().toLowerCase();
	return raw || "values";
}

export const addValueLabel = (filter) => `Add ${singularLabel(filter)}`;

export async function createCategoryValue(filter, label) {
	try {
		return await call("frappe.client.insert", {
			doc: {
				doctype: "Wikify Category",
				filter: filter.name,
				label: (label || "").trim(),
			},
		});
	} catch (error) {
		throw new Error(serverMessage(error) || "Something went wrong. Try again.");
	}
}

// The prompt stays open until `onAdded` settles.
export function promptCategoryValue({ filter, label = "", onAdded }) {
	dialog.prompt({
		title: `New ${singularLabel(filter)}`,
		fields: [{ name: "label", label: "Name", required: true, defaultValue: label }],
		confirmLabel: "Add",
		onConfirm: async ({ values }) => {
			const created = await createCategoryValue(filter, values.label);
			await onAdded(created.name);
		},
	});
}
