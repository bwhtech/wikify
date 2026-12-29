import { dialog, toast } from "frappe-ui";
import { errorText } from "@/utils/format";
import { send } from "@/utils/send";

// `deleteCall` is the `delete` useCall of a Wikify Import useList or useDoc.
export function confirmDeleteDocument({ title, deleteCall, params, onDeleted }) {
	dialog.danger({
		title: "Delete document",
		message: `Delete "${title}"? Its pages, sections and edits are removed for good. Published wiki pages stay.`,
		confirmLabel: "Delete",
		async onConfirm() {
			await send(deleteCall, params);
			if (deleteCall.error) {
				throw new Error(errorText(deleteCall.error, "Could not delete the document"));
			}
			toast.success("Document deleted");
			onDeleted?.();
		},
	});
}

export function confirmDeleteProject({ title, deleteCall, onDeleted }) {
	dialog.danger({
		title: "Delete project",
		message: `Delete "${title}"? A project must be empty before you can delete it.`,
		confirmLabel: "Delete",
		async onConfirm() {
			await send(deleteCall);
			if (deleteCall.error) {
				throw new Error(errorText(deleteCall.error, "Could not delete the project"));
			}
			toast.success("Project deleted");
			onDeleted?.();
		},
	});
}
