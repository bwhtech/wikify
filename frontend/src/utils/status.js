// Maps a Wikify Import status to a Badge theme (color = state, one place).
const THEMES = {
	Queued: "gray",
	Processing: "blue",
	"In Review": "amber",
	Published: "green",
	Failed: "red",
};
export const STATUSES = Object.keys(THEMES);

export function statusTheme(status) {
	return THEMES[status] ?? "gray";
}

// The stored status stays Processing until the job ends. Until the job has started, the
// screen calls it Queued so the badge does not claim work that is not happening.
export function displayStatus(imp) {
	return imp?.status === "Processing" && !imp.started_at ? "Queued" : imp?.status;
}

export function isActive(status) {
	return status === "Processing";
}

export function isPublished(status) {
	return status === "Published";
}
