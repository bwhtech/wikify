import { ref } from "vue";
import { useEventListener, useResizeObserver } from "@vueuse/core";

const MARGIN = 8;
// Controls and the text inside a handle keep their own cursor and do not start a drag.
const NOT_A_HANDLE = "button, a, input, select, textarea, [data-no-drag]";

// Offset of a docked panel that the user drags by its [data-drag-handle] rows, kept inside the
// boundary and saved per browser.
export function useDragOffset(panel, boundary, storageKey) {
	const offset = ref(readSaved(storageKey));
	const dragging = ref(false);
	let start = null;

	function place(x, y) {
		if (!panel.value || !boundary.value) return;
		const box = boundary.value.getBoundingClientRect();
		const rect = panel.value.getBoundingClientRect();
		const left = rect.left - offset.value.x;
		const top = rect.top - offset.value.y;
		offset.value = {
			x: clamp(x, box.left + MARGIN - left, box.right - MARGIN - left - rect.width),
			y: clamp(y, box.top + MARGIN - top, box.bottom - MARGIN - top - rect.height),
		};
	}

	function onPointerDown(event) {
		const onHandle = event.target.closest("[data-drag-handle]");
		const onControl = event.target.closest(NOT_A_HANDLE);
		if (event.button !== 0 || !onHandle || onControl) return;
		event.preventDefault();
		start = { pointerX: event.clientX, pointerY: event.clientY, ...offset.value };
		dragging.value = true;
		panel.value.setPointerCapture(event.pointerId);
	}

	function onPointerMove(event) {
		if (!start) return;
		place(start.x + event.clientX - start.pointerX, start.y + event.clientY - start.pointerY);
	}

	function onPointerUp() {
		if (!start) return;
		start = null;
		dragging.value = false;
		save();
	}

	function onDoubleClick(event) {
		// Pointer capture retargets the click to the panel, so look up what is under the pointer.
		const target = document.elementFromPoint(event.clientX, event.clientY);
		if (!target?.closest("[data-drag-handle]") || target.closest(NOT_A_HANDLE)) return;
		offset.value = { x: 0, y: 0 };
		save();
	}

	function save() {
		try {
			localStorage.setItem(storageKey, JSON.stringify(offset.value));
		} catch {
			// Blocked storage only loses the remembered position.
		}
	}

	const keepInside = () => place(offset.value.x, offset.value.y);
	useResizeObserver(panel, keepInside);
	useResizeObserver(boundary, keepInside);
	useEventListener(window, "resize", keepInside);

	return { offset, dragging, onPointerDown, onPointerMove, onPointerUp, onDoubleClick };
}

function readSaved(storageKey) {
	try {
		const { x, y } = JSON.parse(localStorage.getItem(storageKey)) || {};
		return { x: Number(x) || 0, y: Number(y) || 0 };
	} catch {
		return { x: 0, y: 0 };
	}
}

function clamp(value, min, max) {
	return Math.max(min, Math.min(max, value));
}
