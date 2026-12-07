import { onBeforeUnmount, ref } from "vue";

const STORAGE_KEY = "wikify.workspace.pdf";
const MIN_WIDTH = 35;
const MAX_WIDTH = 75;
const DEFAULT_WIDTH = 56;
const KEY_STEP = 2;

// Wiki pane width (percent of the workspace) and whether the PDF pane is open, saved per browser.
export function usePaneSplit() {
	const saved = readSaved();
	const wikiWidth = ref(clamp(saved.width ?? DEFAULT_WIDTH));
	const pdfOpen = ref(saved.open ?? true);
	let drag = null;

	function startDrag(event, container) {
		event.preventDefault();
		drag = container.getBoundingClientRect();
		window.addEventListener("pointermove", onDrag);
		window.addEventListener("pointerup", endDrag);
		window.addEventListener("pointercancel", endDrag);
	}

	function onDrag(event) {
		wikiWidth.value = clamp(((event.clientX - drag.left) / drag.width) * 100);
	}

	function endDrag() {
		if (drag) save();
		drag = null;
		window.removeEventListener("pointermove", onDrag);
		window.removeEventListener("pointerup", endDrag);
		window.removeEventListener("pointercancel", endDrag);
	}

	function onKeydown(event) {
		const step = { ArrowLeft: -KEY_STEP, ArrowRight: KEY_STEP }[event.key];
		if (!step) return;
		event.preventDefault();
		wikiWidth.value = clamp(wikiWidth.value + step);
		save();
	}

	function reset() {
		wikiWidth.value = DEFAULT_WIDTH;
		save();
	}

	function setPdfOpen(open) {
		pdfOpen.value = open;
		save();
	}

	function save() {
		try {
			localStorage.setItem(
				STORAGE_KEY,
				JSON.stringify({ width: wikiWidth.value, open: pdfOpen.value })
			);
		} catch {
			// Blocked storage only loses the remembered layout.
		}
	}

	onBeforeUnmount(endDrag);

	return {
		wikiWidth,
		pdfOpen,
		minWidth: MIN_WIDTH,
		maxWidth: MAX_WIDTH,
		startDrag,
		onKeydown,
		reset,
		setPdfOpen,
	};
}

function readSaved() {
	try {
		return JSON.parse(localStorage.getItem(STORAGE_KEY)) || {};
	} catch {
		return {};
	}
}

function clamp(width) {
	return Math.min(Math.max(Math.round(width) || DEFAULT_WIDTH, MIN_WIDTH), MAX_WIDTH);
}
