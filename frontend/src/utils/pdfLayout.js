// Where every page of a PDF sits in the scrolled pane. Heights come from the stored image
// sizes, so a page has its place before it is rendered.

export const PAGE_GAP = 16;
// Room at the bottom for the floating zoom controls.
export const END_SPACE = 64;
export const ZOOM_LEVELS = [0.5, 0.75, 1, 1.25, 1.5, 2, 3, 4];
const A4_RATIO = 297 / 210;

export function pageRatio({ image_width: width, image_height: height } = {}) {
	return width && height ? height / width : null;
}

// `measured` holds the ratio of loaded images by page number, for pages stored without a size.
export function layoutPages(pages, width, measured = new Map()) {
	const fallback = pages.map(pageRatio).find(Boolean) || A4_RATIO;
	let top = PAGE_GAP;
	const boxes = pages.map((page) => {
		const ratio = pageRatio(page) || measured.get(page.page_no) || fallback;
		const box = { page, pageNo: page.page_no, top, height: Math.round(width * ratio) };
		top += box.height + PAGE_GAP;
		return box;
	});
	return { boxes, width, height: boxes.length ? top - PAGE_GAP + END_SPACE : 0 };
}

export function pagesBetween(boxes, from, to) {
	const first = lastStartingBy(boxes, from);
	const start = boxes[first] && bottomOf(boxes[first]) < from ? first + 1 : first;
	const shown = [];
	for (let i = Math.max(start, 0); i < boxes.length && boxes[i].top <= to; i++) {
		shown.push(boxes[i]);
	}
	return shown;
}

export function mostVisiblePage(boxes, from, to) {
	let best = null;
	let bestHeight = 0;
	for (const box of pagesBetween(boxes, from, to)) {
		const height = Math.min(bottomOf(box), to) - Math.max(box.top, from);
		if (height > bestHeight) [best, bestHeight] = [box.pageNo, height];
	}
	return best;
}

// A place in the document that stays the same when the pages get another size.
export function placeAt(boxes, offset) {
	const box = boxes[Math.max(lastStartingBy(boxes, offset), 0)];
	return box ? { pageNo: box.pageNo, share: (offset - box.top) / box.height } : null;
}

export function offsetOf(boxes, { pageNo, share }) {
	const box = nearestPage(boxes, pageNo);
	return box ? box.top + share * box.height : 0;
}

export function nearestPage(boxes, pageNo) {
	const wanted = Number(pageNo) || 1;
	const index = boxes.findIndex((box) => box.pageNo >= wanted);
	return boxes.at(index);
}

// Scroll offset that puts the page at the top, or lower down when its marked region would
// be below the fold.
export function pageScrollTop(box, region, viewHeight) {
	const top = box.top - PAGE_GAP;
	if (!region) return top;
	const [, y0, , y1] = region.box;
	const regionTop = box.top + y0 * box.height - 2 * PAGE_GAP;
	const regionBottom = box.top + y1 * box.height + END_SPACE;
	return Math.max(top, Math.min(regionBottom - viewHeight, regionTop));
}

export function regionScrollLeft(layout, region, viewWidth, scrollLeft) {
	const [x0, , x1] = region.box;
	const left = x0 * layout.width;
	const right = x1 * layout.width + 2 * PAGE_GAP;
	return Math.min(Math.max(scrollLeft, right - viewWidth), left);
}

export function nextZoom(zoom, direction) {
	return direction > 0
		? ZOOM_LEVELS.find((level) => level > zoom) ?? zoom
		: ZOOM_LEVELS.findLast((level) => level < zoom) ?? zoom;
}

export function isPageNumber(text, count) {
	return /^\d+$/.test(String(text).trim()) && Number(text) >= 1 && Number(text) <= count;
}

function bottomOf(box) {
	return box.top + box.height;
}

function lastStartingBy(boxes, offset) {
	let low = 0;
	let high = boxes.length - 1;
	while (low <= high) {
		const middle = (low + high) >> 1;
		if (boxes[middle].top <= offset) low = middle + 1;
		else high = middle - 1;
	}
	return high;
}
