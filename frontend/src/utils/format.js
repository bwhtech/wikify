import { dayjs, dayjsLocal } from "frappe-ui";

export function pageRange(s) {
	if (s.page_start == null) return "";
	return s.page_start === s.page_end ? `p${s.page_start}` : `p${s.page_start}–${s.page_end}`;
}

export function plural(n, word, pluralWord = `${word}s`) {
	return `${n} ${n === 1 ? word : pluralWord}`;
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
	const minutes = dayjs().diff(dayjsLocal(when), "minute");
	if (minutes < 1) return "now";
	if (minutes < 60) return `${minutes}m`;
	const hours = Math.floor(minutes / 60);
	return hours < 24 ? `${hours}h` : `${Math.floor(hours / 24)}d`;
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
