import { STATUSES } from "./status.js";

export function readFilters({ q, status }) {
	return {
		search: typeof q === "string" ? q.trim() : "",
		status: STATUSES.includes(status) ? status : "",
	};
}

export function noMatchCopy({ search, status }) {
	if (search && status) {
		return {
			title: "No documents match",
			hint: "Change the search or the status.",
			button: "Clear all",
		};
	}
	if (search) {
		return {
			title: `No documents match “${search}”`,
			hint: "Try another word from the title.",
			button: "Clear search",
		};
	}
	return {
		title: `No documents are ${status}`,
		hint: "Pick another status to see more.",
		button: "Clear filter",
	};
}

const format = (n) => new Intl.NumberFormat().format(n);

export function countText({ shown, total, isFiltered = false }) {
	const documents = `${format(total)} ${total === 1 ? "document" : "documents"}`;
	return isFiltered ? `${format(shown)} of ${documents}` : documents;
}
