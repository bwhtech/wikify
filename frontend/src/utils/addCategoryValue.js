import { call, dialog } from "frappe-ui";
import { serverMessage } from "@/utils/format";

export const addValueLabel = (filter) => `Add ${filter.label.toLowerCase()}`;

// The prompt stays open until `onAdded` settles.
export function promptCategoryValue({ filter, label = "", onAdded }) {
	dialog.prompt({
		title: `New ${filter.label.toLowerCase()}`,
		fields: [{ name: "label", label: "Name", required: true, defaultValue: label }],
		confirmLabel: "Add",
		onConfirm: async ({ values }) => {
			let created;
			try {
				created = await call("frappe.client.insert", {
					doc: {
						doctype: "Wikify Category",
						filter: filter.name,
						label: values.label,
					},
				});
			} catch (error) {
				throw new Error(serverMessage(error) || "Something went wrong. Try again.");
			}
			await onAdded(created.name);
		},
	});
}
