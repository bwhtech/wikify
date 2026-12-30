import { plural } from "./plural.js";

export function aboutCost(dollars) {
	return dollars < 0.01 ? "less than $0.01" : `about $${dollars.toFixed(2)}`;
}

export function aboutTime(seconds) {
	if (seconds < 60) return "less than a minute";
	const minutes = Math.round(seconds / 60);
	if (minutes < 60) return `about ${minutes} min`;
	const rest = minutes % 60;
	return `about ${Math.floor(minutes / 60)} h${rest ? ` ${rest} min` : ""}`;
}

/** What the user reads before an import starts. `estimate` is `{ cost, seconds }`, or null when the
 *  site has no finished document to go by. */
export function importEstimate(pages, estimate) {
	const facts = estimate
		? [
				`AI cost ${aboutCost(estimate.cost)}`,
				estimate.seconds != null && aboutTime(estimate.seconds),
		  ]
		: ["no cost estimate yet"];
	return [plural(pages, "page"), ...facts].filter(Boolean).join(" · ");
}

export function estimateText(estimate) {
	if (!estimate) return "There is no cost estimate yet.";
	const cost = `The AI work costs ${aboutCost(estimate.cost)}`;
	const time = estimate.seconds == null ? "" : ` and takes ${aboutTime(estimate.seconds)}`;
	return `${cost}${time}.`;
}
