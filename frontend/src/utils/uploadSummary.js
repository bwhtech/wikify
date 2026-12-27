import { plural } from "./plural.js";

/** One line about the whole queue, and what the user can do about its failures. */
export function uploadSummary(rows, startError = "") {
	const failed = rows.filter((row) => row.status === "error");
	const ready = rows.filter((row) => row.status === "uploaded");
	const refused = failed.filter((row) => row.isBadFile);
	const isUploading = failed.length + ready.length < rows.length;
	const canRetryAll = !isUploading && !startError && failed.length - refused.length > 1;
	return {
		isUploading,
		title: title({ rows, failed, ready, isUploading, startError }),
		sharedError: startError ? "" : sharedError(failed),
		canRetryAll,
		hasOnlyFailures: failed.length === rows.length,
		canRemoveRefused:
			!isUploading && !startError && refused.length > 1 && refused.length === failed.length,
	};
}

function title({ rows, failed, ready, isUploading, startError }) {
	if (startError) return "The import did not start";
	if (rows.some((row) => row.isSent)) return `Starting ${plural(ready.length, "import")}`;
	if (isUploading) {
		const progress = ready.length
			? `${ready.length} of ${plural(rows.length, "PDF")} uploaded`
			: `Uploading ${plural(rows.length - failed.length, "PDF")}`;
		return failed.length ? `${progress}, ${failed.length} failed` : progress;
	}
	if (failed.length && ready.length) return `${ready.length} ready, ${failed.length} failed`;
	if (failed.length) return `${plural(failed.length, "upload")} failed`;
	return `${plural(ready.length, "PDF")} ready`;
}

/** For a toast on another page, where the queue cannot be seen. */
export function failedUploads(rows) {
	const failed = rows.filter((row) => row.status === "error");
	const names = failed.map((row) => row.name);
	if (!names.length) return "";
	if (names.length === 1) return `${names[0]} was not uploaded. ${failed[0].error}`;
	const extra = names.length > 3 ? ` and ${names.length - 2} more` : "";
	const shown = extra ? names.slice(0, 2) : names;
	const reason = sharedError(failed);
	return `${names.length} uploads failed: ${shown.join(", ")}${extra}.${reason && ` ${reason}`}`;
}

/** A lost connection fails every file the same way, so the queue says it once. What is wrong
 *  with a file itself stays on its row. */
function sharedError(failed) {
	const isShared =
		failed.length > 1 &&
		failed.every((row) => !row.isBadFile && row.error === failed[0].error);
	return isShared ? failed[0].error : "";
}
