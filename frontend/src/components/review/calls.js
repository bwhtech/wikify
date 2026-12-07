import { toast, useCall } from "frappe-ui";

export function reviewCall(method) {
	return useCall({
		url: `/api/v2/method/wikify.api.review.${method}`,
		method: "POST",
		immediate: false,
	});
}

// Submits and returns the data, or toasts the server's message and returns null.
export async function submitCall(call, params) {
	await call.submit(params);
	if (call.error) {
		toast.error(call.error.messages?.[0] || "Something went wrong");
		return null;
	}
	return call.data;
}
