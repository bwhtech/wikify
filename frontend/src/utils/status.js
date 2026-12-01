// Maps a Wikify Import status to a Badge theme (color = state, one place).
const THEMES = {
	Processing: "gray",
	"In Review": "orange",
	Published: "green",
	Failed: "red",
};

export function statusTheme(status) {
	return THEMES[status] ?? "gray";
}

export function isActive(status) {
	return status === "Processing";
}

export function isPublished(status) {
	return status === "Published";
}
