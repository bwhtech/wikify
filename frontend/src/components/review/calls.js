import { toast, useCall } from "frappe-ui";
import { errorText } from "@/utils/format";
import { send } from "@/utils/send";

export function reviewCall(method) {
	return useCall({
		url: `/api/v2/method/wikify.api.review.${method}`,
		method: "POST",
		immediate: false,
	});
}

// Submits and returns the data, or toasts the server's message and returns null.
export async function submitCall(call, params) {
	const data = await send(call, params);
	if (call.error) {
		toast.error(errorText(call.error, "Something went wrong"));
		return null;
	}
	return data;
}
