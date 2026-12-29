const UPLOAD_URL = "/api/method/upload_file";
const TOO_LARGE = 413;
const BAD_FILE_TYPES = ["PdfRefusedError", "MaxFileSizeReachedError"];

export const NO_CONNECTION = "Could not reach the server. Check your connection, then try again.";

/** Upload one PDF and resolve with its File. frappe-ui's `useFileUpload` hides the HTTP status, so
 *  with it a bad file, a lost connection and a server error all look the same. */
export function uploadPdf(file, onProgress, signal) {
	return new Promise((resolve, reject) => {
		const request = new XMLHttpRequest();
		request.upload.onprogress = (event) => {
			if (event.lengthComputable) onProgress((event.loaded / event.total) * 100);
		};
		request.onload = () => {
			const body = parseJson(request.responseText) || {};
			if (request.status === 200 && body.message) resolve(body.message);
			else reject(readFailure(request.status, body));
		};
		request.onerror = () => reject(readFailure(0, {}));
		request.onabort = () => reject(signal.reason);
		// The server keeps a file that arrived in full, even when nobody waits for the answer. The
		// caller needs its name to delete it.
		let hasArrived = false;
		request.upload.onload = () => (hasArrived = true);
		signal?.addEventListener("abort", () => hasArrived || request.abort());
		request.open("POST", UPLOAD_URL);
		request.setRequestHeader("Accept", "application/json");
		request.setRequestHeader("X-Frappe-CSRF-Token", window.csrf_token || "");

		const form = new FormData();
		form.append("file", file, file.name);
		form.append("is_private", "1");
		form.append("method", "wikify.api.imports.upload_pdf");
		request.send(form);
	});
}

/** `isBadFile` means that another try with the same file fails again. `messages` are HTML. */
function readFailure(status, body) {
	const messages = (parseJson(body._server_messages) || [])
		.map((entry) => parseJson(entry)?.message)
		.filter(Boolean);
	return {
		messages,
		isBadFile: status === TOO_LARGE || BAD_FILE_TYPES.includes(body.exc_type),
		text: failureText(status, body.exc_type, messages.length > 0),
	};
}

/** Our own words for a failure, or "" when the message of the server says it best. */
function failureText(status, type, hasServerMessage) {
	if (!status) return NO_CONNECTION;
	if (hasNoSession(status, type))
		return "Your session has ended. Reload the page, sign in and upload the file again.";
	if (status === 403)
		return "You are not allowed to upload documents. Ask a Wikify Admin for access.";
	if (status === TOO_LARGE)
		return "This file is too large for the server. Split it into smaller PDFs.";
	if ([502, 503, 504].includes(status))
		return "The server is not available right now. Try again in a few minutes.";
	if (status < 500 && hasServerMessage) return "";
	return "The server could not save this file. Try again. If it fails again, tell an admin.";
}

/** An ended session answers 403, like a missing permission. Only the cookie tells them apart. */
function hasNoSession(status, type) {
	if (type === "CSRFTokenError" || type === "SessionExpired" || status === 401) return true;
	return status === 403 && !/(^|; )user_id=(?!Guest(;|$))[^;]/.test(document.cookie);
}

function parseJson(text) {
	try {
		return JSON.parse(text);
	} catch {
		return null;
	}
}
