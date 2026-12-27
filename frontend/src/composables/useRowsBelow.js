import { onMounted, onUnmounted, ref } from "vue";

/** How many rows of a scrolling list end under its bottom edge. */
export function useRowsBelow(list) {
	const count = ref(0);
	const observer = new ResizeObserver(measure);
	const mutations = new MutationObserver(measure);

	function measure() {
		const { scrollTop, clientHeight, children } = list.value;
		// Not scrollHeight: rows that slide to a new place make it larger while they move.
		// Zoom gives fractional positions.
		const edge = scrollTop + clientHeight + 2;
		const isBelow = (row) => row.offsetTop + row.offsetHeight > edge;
		count.value = Array.from(children).filter(isBelow).length;
	}

	onMounted(() => {
		list.value.addEventListener("scroll", measure, { passive: true });
		observer.observe(list.value);
		mutations.observe(list.value, { childList: true, subtree: true });
		measure();
	});
	onUnmounted(() => {
		observer.disconnect();
		mutations.disconnect();
	});

	return count;
}
