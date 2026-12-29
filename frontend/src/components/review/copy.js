import { aboutCost, aboutTime } from "../../utils/importEstimate.js";
import { plural } from "../../utils/plural.js";
import { severityLabel } from "./meta.js";

// `ai` is `{ pages, cost, seconds }` from the server. `cost` and `seconds` are null when unknown.
export function aiWorkText({ pages, cost, seconds }) {
	if (!pages) return "It makes no AI call, so it is free.";
	const facts = [
		seconds != null && `takes ${aboutTime(seconds)}`,
		cost != null && `costs ${aboutCost(cost)}, going by past documents`,
	].filter(Boolean);
	return [
		`AI reads ${plural(pages, "PDF page")} again.`,
		facts.length && `This ${facts.join(" and ")}.`,
		cost == null
			? "There is no cost estimate yet."
			: "A page with many visuals can cost several times more.",
	]
		.filter(Boolean)
		.join(" ");
}

export function autoFixText({ spots, ai, ai_stopped: stopped }) {
	const paid = spots.filter((spot) => spot.uses_ai).length;
	const free = spots.length - paid;
	if (!paid) return "These fixes make no AI call, so they are free.";
	const text = [`${plural(paid, "fix needs", "fixes need")} AI, marked below.`];
	if (free) text.push(`The other ${free === 1 ? "one is" : `${free} are`} free.`);
	text.push(stopped ? `${stopped} Until then, those spots stay open.` : aiWorkText(ai));
	return text.join(" ");
}

export function spotAnnouncement(issue, position, total) {
	const { section, page_no: start, page_end: end } = issue.target;
	return [
		position > 0 && `Spot ${position} of ${total}`,
		issue.status === "settled" ? "Done" : severityLabel(issue),
		issue.title,
		section && `Wiki page ${section}`,
		start && (end ? `PDF pages ${start} to ${end}` : `PDF page ${start}`),
	]
		.filter(Boolean)
		.map((part) => `${part}.`)
		.join(" ");
}

// Why Apply fix cannot run, or "" when it can.
export function applyBlocker({ issue, fix, canAsk }) {
	if (fix?.on_request) return "Re-read the page first. Then you can apply the new version.";
	if (fix) return "";
	const ask = canAsk ? "Ask the assistant to fix it, or mark it as fine." : "";
	const edit = issue.target.wiki_document
		? "Change the page in the Wiki app, or mark it as fine."
		: "Mark it as fine if it is not a problem.";
	return `Wikify has no ready fix for this spot. ${ask || edit}`;
}
