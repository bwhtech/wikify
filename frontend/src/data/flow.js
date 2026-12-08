// Frappe adds Flow's launcher to the page, which opens its chat panel beside it
export const hasFlow = Boolean(window.has_flow);

export function toggleFlow() {
	window.flow?.toggle();
}
