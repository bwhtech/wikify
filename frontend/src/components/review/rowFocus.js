// Arrow Up and Arrow Down move the focus between the [data-spot] rows of the list that fires the event.
export function moveRowFocus(event) {
	const by = { ArrowDown: 1, ArrowUp: -1 }[event.key];
	if (!by) return;
	const rows = [...event.currentTarget.querySelectorAll("[data-spot]")];
	const at = rows.indexOf(document.activeElement);
	const target = rows[Math.min(Math.max(at + by, 0), rows.length - 1)];
	if (!target) return;
	event.preventDefault();
	target.focus();
}
