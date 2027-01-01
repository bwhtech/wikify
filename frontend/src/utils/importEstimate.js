export function aboutCost(dollars) {
	return dollars < 0.01 ? "under $0.01" : `about $${dollars.toFixed(2)}`;
}

export function aboutTime(seconds) {
	if (seconds < 60) return "under a minute";
	const minutes = Math.round(seconds / 60);
	if (minutes < 60) return `about ${minutes} min`;
	const rest = minutes % 60;
	return `about ${Math.floor(minutes / 60)} h${rest ? ` ${rest} min` : ""}`;
}

export function estimateText(estimate) {
	if (!estimate) return "";
	const cost = `The AI work costs ${aboutCost(estimate.cost)}`;
	const time = estimate.seconds == null ? "" : ` and takes ${aboutTime(estimate.seconds)}`;
	return `${cost}${time}.`;
}
