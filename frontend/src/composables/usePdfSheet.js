import { watchDebounced } from "@vueuse/core";
import { useRoute, useRouter } from "vue-router";

// The PDF over the wiki on a narrow screen. It is open while the route has ?pdf=<page>, so
// Back closes it, and a reload or a rotation keeps it on the same page.
export function usePdfSheet(isOpen, pdfPage) {
	const route = useRoute();
	const router = useRouter();

	function open() {
		router.push({ query: { ...route.query, pdf: pdfPage.value } });
	}

	function close() {
		const wiki = router.resolve({ query: { ...route.query, pdf: undefined } });
		if (window.history.state?.back === wiki.fullPath) router.back();
		else router.replace(wiki);
	}

	// Safari allows 100 history writes in 30 seconds, and a fast scroll passes more pages than that.
	watchDebounced(
		pdfPage,
		(pageNo) => {
			if (isOpen.value) router.replace({ query: { ...route.query, pdf: pageNo } });
		},
		{ debounce: 300 }
	);

	return { open, close };
}
