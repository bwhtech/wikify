import { aboutTime, estimateText } from "./importEstimate.js";
import { plural } from "./plural.js";

// The keys come from the server. A key that is not here, or none, shows no step at all.
export const STEPS = [
	{ key: "read", label: "Read the pages" },
	{ key: "improve", label: "Improve the pages" },
	{ key: "sections", label: "Split into sections" },
	{ key: "tags", label: "Tag sections" },
	{ key: "build", label: "Build the wiki" },
];

export function stepIndex(key) {
	return STEPS.findIndex((step) => step.key === key);
}

/** "about 4 min left", or "" when the import should have ended by now. */
export function timeLeft(seconds) {
	return seconds > 0 ? `${aboutTime(seconds)} left` : "";
}

export function queueText(jobsAhead) {
	if (jobsAhead == null) return "It starts as soon as a background worker is free.";
	if (!jobsAhead) return "It is next in the queue and starts when a background worker is free.";
	const jobs = jobsAhead === 1 ? "1 job is" : `${jobsAhead} jobs are`;
	return `${jobs} ahead of it in the queue. Other imports and background work share this queue.`;
}

export function firstEstimate(pages) {
	const seconds = pages?.estimate?.seconds;
	return seconds ? `The work takes ${aboutTime(seconds)}, going by past documents.` : "";
}

/** What `action` ("Retry" or "Continue") does again and what that costs. */
export function remainingText(pages, action) {
	if (!pages) return "";
	const { total, finished, estimate } = pages;
	const left = total - finished;
	if (!left)
		return `${action} keeps ${allPages(
			total
		)}. It only repeats the last steps, which need little AI work.`;
	const work = finished
		? `${action} keeps ${plural(
				finished,
				"finished page"
		  )} and goes on with the other ${left}.`
		: `No page is finished yet, so ${action} starts with ${allPages(total)}.`;
	return `${work} ${estimateText(estimate)}`;
}

function allPages(total) {
	return total === 1 ? "the 1 page" : `all ${total} pages`;
}
