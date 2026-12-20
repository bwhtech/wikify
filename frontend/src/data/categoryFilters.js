import { useCall } from "frappe-ui";

let sharedFilters = null;

// Share one reactive instance across Settings, Overview, and the Pages tab so
// renaming, merging, or removing a value in Settings updates every open surface.
export function useCategoryFilters() {
	if (!sharedFilters) {
		sharedFilters = useCall({
			url: "/api/v2/method/wikify.api.categories.get_filters",
			method: "GET",
			cacheKey: "wikify-category-filters",
		});
	}
	return sharedFilters;
}

export function projectFilters(filters) {
	return (filters || []).filter((filter) => filter.set_on_project);
}

export function documentFilters(filters) {
	return (filters || []).filter((filter) => filter.level !== "Page");
}

export function pageFilters(filters) {
	return (filters || []).filter((filter) => filter.level === "Page");
}

export function sameValues(a = [], b = []) {
	return a.length === b.length && a.every((value) => b.includes(value));
}
