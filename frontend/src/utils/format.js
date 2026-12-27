import { dayjs, dayjsLocal } from "frappe-ui";

export { plural } from "./plural.js";

export function pageRange(s) {
	if (s.page_start == null) return "";
	return s.page_start === s.page_end ? `p${s.page_start}` : `p${s.page_start}–${s.page_end}`;
}

export function duration(start, end) {
	if (!start || !end) return "";
	const seconds = Math.max(0, dayjsLocal(end).diff(dayjsLocal(start), "second"));
	if (seconds < 60) return `${seconds}s`;
	const minutes = Math.round(seconds / 60);
	if (minutes < 60) return `${minutes} min`;
	return `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

export function ago(when) {
	const minutes = Math.max(0, dayjs().diff(dayjsLocal(when), "minute"));
	if (minutes < 1) return "now";
	if (minutes < 45) return `${minutes}m`;
	const hours = Math.round(minutes / 60);
	if (hours < 22) return `${hours}h`;
	const days = Math.max(1, Math.round(minutes / 1440));
	if (days < 30) return `${days}d`;
	const months = Math.round(days / 30);
	if (months < 12) return `${months}mo`;
	return `${Math.round(days / 365)}y`;
}

/** "27 Dec", with the year when it is not this year. */
export function shortDate(value) {
	if (!value) return "";
	const day = dayjsLocal(value);
	return day.format(day.isSame(dayjs(), "year") ? "D MMM" : "D MMM YYYY");
}

export function clock(value) {
	return dayjsLocal(value).format("HH:mm");
}

// useCall errors carry the server message as "<ExceptionType>: <message>".
export function errorText(error, fallback) {
	const prefix = `${error?.type}: `;
	return error?.message?.startsWith(prefix) ? error.message.slice(prefix.length) : fallback;
}

// call() errors carry the server messages as HTML.
export function serverMessage(error) {
	const html = (error.messages || []).join(" ");
	return new DOMParser().parseFromString(html, "text/html").body.textContent.trim();
}
