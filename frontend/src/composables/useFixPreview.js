import { ref, watch } from "vue";
import { useCall } from "frappe-ui";
import { send } from "@/utils/send";

// Long enough that only a pointer that rests on a row swaps the pages under it.
export const HOVER_DELAY = 300;
const CACHE_SIZE = 20;

// The wiki page with a fix applied, for `target`: { issueId, suggestion, hover } or null.
// The result carries `hover` so the page can skip motion the user did not ask for.
// Writes nothing. Hover targets wait a beat, so sweeping the list does not fetch every row.
export function useFixPreview(importName, target) {
	const preview = ref(null);
	const cache = new Map();
	const call = useCall({
		url: "/api/v2/method/wikify.api.review.preview_fix",
		immediate: false,
	});
	let current = null;
	let timer = null;

	watch(target, show);

	function show(next) {
		clearTimeout(timer);
		current = next && `${next.issueId}|${next.suggestion || ""}`;
		if (!next) {
			preview.value = null;
			return;
		}
		if (cache.has(current)) {
			preview.value = withHover(cache.get(current), next);
			return;
		}
		preview.value = null;
		timer = setTimeout(() => load(next, current), next.hover ? HOVER_DELAY : 0);
	}

	async function load(next, key) {
		const result = await send(call, {
			import_name: importName,
			issue_id: next.issueId,
			suggestion: next.suggestion || "",
		});
		if (key !== current || !result) return;
		const found = result.previewable ? result : null;
		remember(key, found);
		if (found) remember(`${next.issueId}|${found.suggestion}`, found);
		preview.value = withHover(found, next);
	}

	function remember(key, result) {
		cache.delete(key);
		cache.set(key, result);
		if (cache.size > CACHE_SIZE) cache.delete(cache.keys().next().value);
	}

	// Any write can change a page, so every cached preview may be stale.
	function refresh() {
		cache.clear();
		show(target.value);
	}

	return { preview, refresh };
}

function withHover(result, target) {
	return result && { ...result, hover: Boolean(target.hover) };
}
