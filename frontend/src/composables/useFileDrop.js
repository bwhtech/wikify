import { onMounted, onUnmounted, ref } from "vue";

const zones = new Set();

/** Take dropped files. Spread `dropHandlers` with `v-on` on an element that takes drops, or pass
 *  `anywhere` for a dialog, where a drop next to the target can only be meant for the dialog. */
export function useFileDrop(onFiles, { isAllowed = () => true, anywhere = false } = {}) {
	// dragenter and dragleave fire for each child element, so a boolean flickers.
	const dragDepth = ref(0);

	function accepts(event) {
		return isAllowed() && Array.from(event.dataTransfer?.types || []).includes("Files");
	}

	const dropHandlers = {
		dragenter(event) {
			if (accepts(event)) dragDepth.value += 1;
		},
		dragleave() {
			dragDepth.value = Math.max(0, dragDepth.value - 1);
		},
		drop(event) {
			dragDepth.value = 0;
			if (accepts(event)) onFiles(event.dataTransfer.files);
		},
	};

	const takes = (event) => accepts(event) && (anywhere || dragDepth.value > 0);

	const windowHandlers = {
		...(anywhere ? dropHandlers : {}),
		dragover: showWhereToDrop,
	};
	onMounted(() => {
		zones.add(takes);
		window.addEventListener("drop", preventNavigation);
		for (const [name, handler] of Object.entries(windowHandlers))
			window.addEventListener(name, handler);
	});
	onUnmounted(() => {
		zones.delete(takes);
		window.removeEventListener("drop", preventNavigation);
		for (const [name, handler] of Object.entries(windowHandlers))
			window.removeEventListener(name, handler);
	});

	return { dragDepth, dropHandlers };
}

/** The page and a dialog on it both listen, so the cursor follows all of them. */
function showWhereToDrop(event) {
	if (event.defaultPrevented) return;
	event.preventDefault();
	const isFile = Array.from(event.dataTransfer?.types || []).includes("Files");
	if (isFile && ![...zones].some((takes) => takes(event)))
		event.dataTransfer.dropEffect = "none";
}

/** The browser opens a file that is dropped next to the target, and leaves the app. */
function preventNavigation(event) {
	event.preventDefault();
}
