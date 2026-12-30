import { computed, nextTick, reactive, ref, shallowRef, watch, watchEffect } from "vue";
import { useRoute, useRouter } from "vue-router";
import { until, useTimeoutFn } from "@vueuse/core";
import { useCall } from "frappe-ui";
import { readFilters } from "@/utils/documentFilters";

const PAGE_SIZE = 50;
const SEARCH_DELAY = 300;

/** The documents of a project. The server applies the filters, so they also find what is not loaded. */
export function useDocumentList(project) {
	const { filters, search, status, clearFilters } = useUrlFilters();

	const limit = ref(PAGE_SIZE);
	const goToFirstPage = () => (limit.value = PAGE_SIZE);
	// Sync, so new filters and the first page are one request.
	watch([() => filters.value.search, () => filters.value.status], goToFirstPage, {
		flush: "sync",
	});

	const list = useCall({
		url: "/api/v2/method/wikify.api.imports.list_imports",
		method: "GET",
		params: () => ({ project, ...filters.value, limit: limit.value }),
		refetch: true,
		// useCall does not track a change inside its data, and progress events change the rows.
		transform: reactive,
	});

	// useCall drops its data when the server answers with an error, and the list has to stay.
	const loaded = shallowRef(null);
	const shownFilters = ref(filters.value);
	watch(
		() => list.data,
		(data) => {
			if (!data) return;
			loaded.value = data;
			shownFilters.value = filters.value;
		},
		{ flush: "sync" }
	);

	const rows = computed(() => loaded.value?.rows || []);
	const total = computed(() => loaded.value?.total || 0);
	const projectTotal = computed(() => loaded.value?.project_total || 0);
	const hasMore = computed(() => rows.value.length < total.value);
	const isMoreWanted = computed(() => hasMore.value && rows.value.length < limit.value);

	const isStale = computed(
		() =>
			list.loading &&
			(shownFilters.value.search !== filters.value.search ||
				shownFilters.value.status !== filters.value.status)
	);

	// Kept through a retry, so the message does not blink.
	const hasFailed = ref(false);
	watchEffect(() => {
		if (!list.loading) hasFailed.value = Boolean(list.error);
	});

	async function settled() {
		await nextTick();
		// An event from the server can replace a request, and then the first one ends without data.
		await until(() => list.loading).toBe(false);
	}

	/** Load everything on screen again. */
	async function refresh() {
		await list.reload().catch(() => {});
		await settled();
	}

	async function loadMore() {
		const next = rows.value.length + PAGE_SIZE;
		if (limit.value === next) return refresh();
		limit.value = next;
		await settled();
	}

	return reactive({
		rows,
		total,
		projectTotal,
		hasMore,
		isMoreWanted,
		isLoaded: computed(() => Boolean(loaded.value)),
		isLoading: computed(() => list.loading),
		isStale,
		hasFailed,
		search,
		status,
		shownFilters,
		clearFilters,
		refresh,
		loadMore,
	});
}

function useUrlFilters() {
	const route = useRoute();
	const router = useRouter();
	const filters = computed(() => readFilters(route.query));
	const withQuery = (changes) => ({ query: { ...route.query, ...changes } });

	const search = ref(filters.value.search);
	// Stops with the page, so a late search does not change the URL of the next one.
	const { start: searchSoon } = useTimeoutFn(
		() => router.replace(withQuery({ q: search.value.trim() || undefined })),
		SEARCH_DELAY,
		{ immediate: false }
	);
	watch(search, searchSoon);
	watch(
		() => filters.value.search,
		(text) => {
			if (search.value.trim() !== text) search.value = text;
		}
	);

	const status = computed({
		get: () => filters.value.status,
		set: (value) => router.push(withQuery({ status: value || undefined })),
	});

	function clearFilters() {
		search.value = "";
		return router.push(withQuery({ q: undefined, status: undefined }));
	}

	return { filters, search, status, clearFilters };
}
