// Maps a Wikify Import status to a Badge theme (color = state, one place).
const THEMES = {
	Queued: "gray",
	Processing: "blue",
	"In Review": "amber",
	Published: "green",
	Failed: "red",
	Cancelled: "gray",
};
export const STATUSES = Object.keys(THEMES);

export function statusTheme(status) {
	return THEMES[status] ?? "gray";
}

// The stored status stays Processing until the job ends. Until the job has started, the
// screen calls it Queued so the badge does not claim work that is not happening. A cancelled import
// is stored as Failed, because it can be retried and deleted like one.
export function displayStatus(imp) {
	if (isCancelled(imp)) return "Cancelled";
	return imp?.status === "Processing" && !imp.started_at ? "Queued" : imp?.status;
}

export function isCancelled(imp) {
	return imp?.status === "Failed" && imp.stage_key === "cancelled";
}

export function isActive(status) {
	return status === "Processing";
}

export function isPublished(status) {
	return status === "Published";
}
