import { computed, nextTick, onBeforeUnmount, reactive, ref, shallowRef, watch } from "vue";
import { usePreferredReducedMotion, useResizeObserver } from "@vueuse/core";
import {
	PAGE_GAP,
	layoutPages,
	mostVisiblePage,
	nearestPage,
	nextZoom,
	offsetOf,
	pageScrollTop,
	pagesBetween,
	placeAt,
	regionScrollLeft,
} from "@/utils/pdfLayout";

const SETTLE_DELAY = 120;
const TOP = 0;
const CENTER = 0.5;

// The scroll, zoom and current page of the PDF pane. Only `shown` pages are rendered: the
// ones in view and one screen above and below.
// `pages` are Source Page rows, `current` the page number the user means, `regions` the
// marked boxes, and `scroller` the element that scrolls.
export function usePdfScroll({ scroller, pages, current, regions }) {
	const reducedMotion = usePreferredReducedMotion();
	const view = reactive({ width: 0, height: 0 });
	const scrollTop = ref(0);
	const zoom = ref(1);
	const measured = shallowRef(new Map());
	const layout = computed(() =>
		layoutPages(
			view.width ? pages.value : [],
			Math.max(Math.round((view.width - 2 * PAGE_GAP) * zoom.value), 1),
			measured.value
		)
	);
	const shown = computed(() =>
		pagesBetween(
			layout.value.boxes,
			scrollTop.value - view.height,
			scrollTop.value + 2 * view.height
		)
	);

	// The page a button, a link or the wiki asked for. It stays current until the user scrolls
	// away, even when a page below it shows a larger area.
	let aim = { pageNo: current.value, top: 0, reached: false };
	let turnedTo = current.value;
	let hidden = true;

	watch(pages, () => keepPlace(() => {}, TOP));
	watch(current, (pageNo) => {
		if (pageNo !== turnedTo) turnTo(pageNo);
	});

	function setCurrent(pageNo) {
		turnedTo = pageNo;
		current.value = pageNo;
	}

	function turnTo(pageNo, { smooth = false } = {}) {
		const { boxes, height } = layout.value;
		const box = nearestPage(boxes, pageNo);
		aim = { pageNo: box?.pageNo ?? pageNo, top: 0, reached: false };
		setCurrent(aim.pageNo);
		const el = scroller.value;
		if (!box || !el?.clientWidth) return;
		const region = regions.value.find((found) => found.page === box.pageNo);
		const lowest = Math.max(height - el.clientHeight, 0);
		aim.top = Math.min(pageScrollTop(box, region, el.clientHeight), lowest);
		aim.reached = isAt(aim.top);
		const left = region
			? regionScrollLeft(layout.value, region, el.clientWidth, el.scrollLeft)
			: el.scrollLeft;
		const animated = smooth && reducedMotion.value !== "reduce";
		el.scrollTo({ top: aim.top, left, behavior: animated ? "smooth" : "auto" });
		if (!animated) scrollTop.value = aim.top;
	}

	function isAt(top) {
		return Math.abs(scroller.value.scrollTop - top) <= 2;
	}

	// Returns the page it turns to. `current` follows only when the parent renders again.
	function step(delta) {
		const { boxes } = layout.value;
		const index = boxes.findIndex((box) => box.pageNo === turnedTo);
		const next = boxes[Math.min(Math.max(index + delta, 0), boxes.length - 1)];
		if (next) turnTo(next.pageNo, { smooth: true });
		return turnedTo;
	}

	// Images wait while the user drags the scrollbar past many pages.
	const rushing = ref(false);
	let settleTimer = null;
	onBeforeUnmount(() => clearTimeout(settleTimer));

	function onScroll() {
		const el = scroller.value;
		if (!el.clientWidth || hidden) return;
		const top = el.scrollTop;
		if (Math.abs(top - scrollTop.value) > view.height) rushing.value = true;
		clearTimeout(settleTimer);
		settleTimer = setTimeout(() => (rushing.value = false), SETTLE_DELAY);
		scrollTop.value = top;
		if (aim) {
			const there = isAt(aim.top);
			aim.reached ||= there;
			if (there || !aim.reached) return;
			aim = null;
		}
		const pageNo = mostVisiblePage(layout.value.boxes, top, top + el.clientHeight);
		if (pageNo) setCurrent(pageNo);
	}

	// The user takes over from a smooth scroll that has not arrived. Without pages the press was
	// on Retry, and the page asked for still has to open.
	function onUserScroll() {
		if (layout.value.boxes.length && aim && !aim.reached) aim = null;
	}

	// Runs a change that gives the pages another size, and stays at the same place in the
	// document. `anchor` is the part of the view that must not move, from 0 (top) to 1.
	async function keepPlace(change, anchor) {
		const place = placeAt(layout.value.boxes, scrollTop.value + anchor * view.height);
		const across = horizontalCenter();
		const fitted = view.width >= (scroller.value?.scrollWidth ?? 0);
		change();
		await nextTick();
		const el = scroller.value;
		if (!el?.clientWidth) return;
		// A page that fitted the pane grows to the right, so the start of its lines stays in view.
		el.scrollLeft = fitted ? 0 : across * el.scrollWidth - el.clientWidth / 2;
		if (aim || !place) return turnTo(aim?.pageNo ?? turnedTo);
		el.scrollTop = offsetOf(layout.value.boxes, place) - anchor * view.height;
		scrollTop.value = el.scrollTop;
	}

	function horizontalCenter() {
		const el = scroller.value;
		return el?.scrollWidth ? (el.scrollLeft + el.clientWidth / 2) / el.scrollWidth : CENTER;
	}

	useResizeObserver(scroller, () => {
		const { clientWidth: width, clientHeight: height } = scroller.value;
		const wasHidden = hidden;
		hidden = !width;
		// A hidden pane keeps its place, and goes back to it when it shows again.
		if (hidden) return;
		if (width === view.width && !wasHidden) {
			view.height = height;
			return;
		}
		keepPlace(() => Object.assign(view, { width, height }), TOP);
	});

	function setZoom(level) {
		if (level !== zoom.value) keepPlace(() => (zoom.value = level), CENTER);
	}

	// For a page stored without an image size, once its image tells its shape.
	function setRatio(pageNo, ratio) {
		if (measured.value.get(pageNo) === ratio) return;
		keepPlace(() => (measured.value = new Map(measured.value).set(pageNo, ratio)), TOP);
	}

	return {
		layout,
		shown,
		rushing,
		zoom,
		turnTo,
		step,
		onScroll,
		onUserScroll,
		setRatio,
		zoomBy: (direction) => setZoom(nextZoom(zoom.value, direction)),
		fitWidth: () => setZoom(1),
	};
}
