import { onBeforeUnmount, ref, watch } from "vue";
import { useEventListener } from "@vueuse/core";
import { dropTarget } from "@/utils/treeMoves";

const START_AFTER = 5;
const OPEN_GROUP_AFTER = 600;
const EDGE = 36;
const SCROLL_STEP = 9;
const OUTSIDE = 60;

// Dragging a tree row with a mouse or pen to a new place. `list` is the element that scrolls and
// `ghost` the label that follows the pointer. Rows carry their page in data-page.
export function useTreeDrag({ list, ghost, rows, canDrag, canDrop, openGroup, onDrop }) {
	const dragged = ref(null);
	const target = ref(null);
	let press = null;
	let pointer = null;
	let frame = null;
	let openTimer = null;

	function onPointerDown(event, row) {
		if (!canDrag() || event.button !== 0 || event.pointerType === "touch") return;
		if (event.target.closest("button, a")) return;
		press = { row, x: event.clientX, y: event.clientY };
	}

	useEventListener(window, "pointermove", (event) => {
		if (!press) return;
		// A context menu can take the release of the button.
		if (!event.buttons) return stop();
		pointer = { x: event.clientX, y: event.clientY };
		const moved = Math.hypot(pointer.x - press.x, pointer.y - press.y);
		if (!dragged.value) {
			if (moved < START_AFTER) return;
			dragged.value = press.row;
			frame = requestAnimationFrame(scrollAtEdge);
		}
		event.preventDefault();
		placeGhost();
		aim();
	});
	useEventListener(window, "pointerup", () => {
		const move = target.value;
		if (dragged.value) ignoreClick();
		stop();
		if (move) onDrop(move);
	});
	useEventListener(window, ["pointercancel", "blur"], stop);
	useEventListener(
		window,
		"keydown",
		(event) => {
			if (event.key !== "Escape" || !dragged.value) return;
			event.preventDefault();
			event.stopPropagation();
			stop();
			window.addEventListener("pointerup", ignoreClick, { once: true });
		},
		{ capture: true }
	);
	onBeforeUnmount(stop);

	function stop() {
		cancelAnimationFrame(frame);
		clearTimeout(openTimer);
		press = null;
		dragged.value = null;
		target.value = null;
	}

	// The release over a row is also a click on it, which would open the page.
	function ignoreClick() {
		const swallow = (event) => {
			event.preventDefault();
			event.stopPropagation();
		};
		window.addEventListener("click", swallow, { capture: true, once: true });
		setTimeout(() => window.removeEventListener("click", swallow, { capture: true }));
	}

	function placeGhost() {
		if (ghost.value)
			ghost.value.style.transform = `translate(${pointer.x + 12}px, ${pointer.y + 8}px)`;
	}

	watch(ghost, placeGhost);

	function aim() {
		const place = findTarget();
		const found = place && canDrop(place) ? place : null;
		if (isSame(found, target.value)) return;
		target.value = found;
		clearTimeout(openTimer);
		if (found?.edge === "inside")
			openTimer = setTimeout(() => openGroup(found.row), OPEN_GROUP_AFTER);
	}

	function findTarget() {
		const box = list.value?.getBoundingClientRect();
		if (!box || pointer.x < box.left - OUTSIDE || pointer.x > box.right + OUTSIDE) return null;
		const y = Math.min(Math.max(pointer.y, box.top + 1), box.bottom - 1);
		const dx = pointer.x - press.x;
		const row = rowAt(box.left + box.width / 2, y);
		if (!row) return belowRows(y, dx);
		const { top, height } = row.getBoundingClientRect();
		const ratio = (y - top) / height;
		return dropTarget(rows.value, dragged.value.name, { over: row.dataset.page, ratio, dx });
	}

	// The tray can cover the end of the tree, so look through what lies on top.
	function rowAt(x, y) {
		return document
			.elementsFromPoint(x, y)
			.find((element) => list.value.contains(element))
			?.closest("[data-page]");
	}

	// Between two rows the last aim holds. Under the last row the page goes to the end.
	function belowRows(y, dx) {
		const last = rows.value.at(-1).name;
		const end = list.value.querySelector(`[data-page="${CSS.escape(last)}"]`);
		if (y <= end.getBoundingClientRect().bottom) return target.value;
		return dropTarget(rows.value, dragged.value.name, { over: last, ratio: 1, dx });
	}

	function scrollAtEdge() {
		frame = requestAnimationFrame(scrollAtEdge);
		const box = list.value?.getBoundingClientRect();
		if (!box || !pointer) return;
		const before = list.value.scrollTop;
		if (pointer.y < box.top + EDGE) list.value.scrollTop -= SCROLL_STEP;
		else if (pointer.y > box.bottom - EDGE) list.value.scrollTop += SCROLL_STEP;
		if (list.value.scrollTop !== before) aim();
	}

	return { dragged, target, onPointerDown };
}

function isSame(a, b) {
	return a?.parent === b?.parent && a?.index === b?.index && a?.row === b?.row;
}
