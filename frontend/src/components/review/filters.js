export const ALL = "all";

// `key` is the severity or the category of a spot.
const FILTERS = [
	{ key: "blocks", label: "Blockers" },
	{ key: "text", label: "Text" },
	{ key: "tables", label: "Tables" },
	{ key: "visuals", label: "Pictures" },
	{ key: "formatting", label: "Formatting" },
	{ key: "document", label: "Document" },
];

export function matchesFilter(issue, key) {
	return key === ALL || issue.severity === key || issue.category === key;
}

// The filters that show some spots and hide others. Empty when there is nothing to tell apart.
export function spotFilters(issues) {
	const useful = FILTERS.map((filter) => ({
		...filter,
		count: issues.filter((issue) => matchesFilter(issue, filter.key)).length,
	})).filter(({ count }) => count && count < issues.length);
	return useful.length ? [{ key: ALL, label: "All", count: issues.length }, ...useful] : [];
}
