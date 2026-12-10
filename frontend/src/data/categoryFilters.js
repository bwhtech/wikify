import { useCall } from "frappe-ui";

export function useCategoryFilters() {
	return useCall({
		url: "/api/v2/method/wikify.api.categories.get_filters",
		method: "GET",
		cacheKey: "wikify-category-filters",
	});
}

export function linksByFilter(links = []) {
	const values = {};
	for (const link of links) (values[link.filter] ||= []).push(link.category);
	return values;
}

export function sameValues(a = [], b = []) {
	return a.length === b.length && a.every((value) => b.includes(value));
}
