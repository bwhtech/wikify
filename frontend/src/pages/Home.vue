<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { useStorage, watchDebounced } from "@vueuse/core";
import { Button, TabButtons, TextInput, call, toast, useCall } from "frappe-ui";
import AppPageHeader from "@/components/AppPageHeader.vue";
import NewImportDialog from "@/components/NewImportDialog.vue";
import HomeFacetGrid from "@/components/home/HomeFacetGrid.vue";
import HomePageGrid from "@/components/home/HomePageGrid.vue";
import HomePageList from "@/components/home/HomePageList.vue";
import HomeRollupGrid from "@/components/home/HomeRollupGrid.vue";
import HomeRollupList from "@/components/home/HomeRollupList.vue";
import { useIsMobile } from "@/composables/useMediaQuery";
import { actionButtonProps } from "@/utils/actionButton";
import { clear as clearAgentContext } from "@/data/agentContext";
import { canCreateImport } from "@/data/permissions";
import { useSocket } from "@/socket";

const route = useRoute();
const router = useRouter();
const isMobile = useIsMobile();
const canUpload = canCreateImport();
const showUpload = ref(false);
const view = useStorage("wikify.home.view", "list");
const VIEWS = [
	{ label: "List", value: "list", icon: "lucide-list" },
	{ label: "Grid", value: "grid", icon: "lucide-layout-grid" },
];

const socket = useSocket();
function onAgentMutation(payload) {
	const layers = payload?.layers || [];
	if (layers.includes("tags") || layers.includes("wiki")) {
		home.reload();
	}
}
onMounted(() => {
	clearAgentContext();
	socket?.on("wikify_agent_mutation", onAgentMutation);
});
onBeforeUnmount(() => {
	socket?.off("wikify_agent_mutation", onAgentMutation);
});

const search = ref(String(route.query.q || ""));
watch(
	() => route.query.q,
	(q) => (search.value = String(q || ""))
);
watchDebounced(
	search,
	(q) => {
		const trimmed = q.trim();
		if (trimmed === String(route.query.q || "")) return;
		router.replace({
			query: { ...route.query, q: trimmed || undefined, by: undefined },
		});
	},
	{ debounce: 300 }
);

const params = computed(() => {
	const { q, by, ...filters } = route.query;
	return {
		filters: JSON.stringify(filters),
		search: q || "",
		by: typeof by === "string" && by ? by : "auto",
	};
});

const home = useCall({
	url: "/api/v2/method/wikify.api.home.get_home",
	method: "GET",
	params: () => params.value,
	refetch: true,
});

const morePages = ref([]);
const morePagesHasMore = ref(null);
const moreRows = ref([]);
const moreRowsHasMore = ref(null);
const moreRequest = ref(null);
const loadingMore = computed(() => moreRequest.value === params.value);
// The search the shown results came from, so the no-match copy does not change before they do.
const shownQuery = ref(route.query.q);
watch(
	() => home.data,
	() => {
		morePages.value = [];
		morePagesHasMore.value = null;
		moreRows.value = [];
		moreRowsHasMore.value = null;
		shownQuery.value = route.query.q;
	}
);

const pages = computed(() => [...(home.data?.pages || []), ...morePages.value]);
const pagesHasMore = computed(() => morePagesHasMore.value ?? home.data?.has_more);
const rows = computed(() => [...(home.data?.rows || []), ...moreRows.value]);
const rowsHasMore = computed(() => moreRowsHasMore.value ?? home.data?.rows_has_more);
const rowsTotal = computed(() => home.data?.rows_total ?? rows.value.length);

function columnWeight(group) {
	const labels = (group.options || [])
		.map((option) => option.label.length)
		.sort((a, b) => b - a);
	const longest = Math.max(labels[0] || 0, (group.empty_label || "").length);
	return Math.min(Math.max(longest / 14, 0.9), 1.25).toFixed(2);
}

const shape = useStorage("wikify.home.shape", { groups: [], facets: [] });
watch(
	() => home.data,
	(data) => {
		if (!data) return;
		shape.value = {
			groups: groups.value.map(
				({ key, label, icon, kind, level, show_in_list, weight }) => ({
					key,
					label,
					icon,
					kind,
					level,
					show_in_list,
					weight,
				})
			),
			facets: (data.facets || []).map(
				({ key, label, plural_label, icon, kind, filterable }) => ({
					key,
					label,
					plural_label,
					icon,
					kind,
					filterable,
				})
			),
		};
	}
);

const groups = computed(() => {
	if (!home.data) {
		return (shape.value.groups || []).map((group) => ({
			...group,
			options: [],
			selected: [],
		}));
	}
	return (home.data.groups || []).map((group) => ({
		...group,
		weight: columnWeight(group),
	}));
});

const facets = computed(() => {
	if (!home.data) {
		return (shape.value.facets || []).map((facet) => ({
			...facet,
			value: null,
			total: null,
			selected: [],
			preview: [],
			preview_more: 0,
			options: [],
		}));
	}
	return home.data.facets || [];
});

const resolvedBy = computed(() => {
	if (home.data?.resolved_by) return home.data.resolved_by;
	const by = route.query.by;
	return typeof by === "string" && by ? by : "project";
});
const isPagesView = computed(() => resolvedBy.value === "pages");
const activeFacet = computed(
	() => facets.value.find((facet) => facet.key === resolvedBy.value) || null
);

const hasFilters = computed(() => facets.value.some((facet) => (facet.selected || []).length > 0));
const matchingPages = computed(
	() => home.data?.numbers?.find((number) => number.key === "pages")?.value
);
const totalPages = computed(
	() => home.data?.numbers?.find((number) => number.key === "pages")?.total
);
const isFiltered = computed(
	() => matchingPages.value != null && matchingPages.value !== totalPages.value
);
const noPagesYet = computed(() => totalPages.value === 0);
const failed = computed(() => home.error && !home.data);
const refetchFailed = computed(() => Boolean(home.error && home.data));
const hasResults = computed(() =>
	isPagesView.value ? pages.value.length > 0 : rows.value.length > 0
);
const activeHasMore = computed(() => (isPagesView.value ? pagesHasMore.value : rowsHasMore.value));
const shownCount = computed(() => (isPagesView.value ? pages.value.length : rows.value.length));
const activeTotal = computed(() => (isPagesView.value ? matchingPages.value : rowsTotal.value));

const stale = computed(() => home.loading && !!home.data);
const showStale = ref(false);
let staleTimer = null;
watch(stale, (isStale) => {
	clearTimeout(staleTimer);
	if (!isStale) {
		showStale.value = false;
		return;
	}
	staleTimer = setTimeout(() => {
		showStale.value = true;
	}, 160);
});
onBeforeUnmount(() => clearTimeout(staleTimer));

const format = (n) => new Intl.NumberFormat().format(n);

const resultsHeading = computed(() => activeFacet.value?.plural_label || "Projects");
const resultsCount = computed(() => {
	if (!home.data) return "";
	return format(isPagesView.value ? matchingPages.value ?? 0 : rowsTotal.value);
});
const resultsSecondary = computed(() => {
	if (!home.data || isPagesView.value) return "";
	const pg = matchingPages.value ?? 0;
	return `${format(pg)} ${pg === 1 ? "page" : "pages"}`;
});
const liveAnnouncement = computed(() => {
	if (!home.data) return "";
	if (!hasResults.value) return noMatch.value.title;
	return resultsSecondary.value
		? `${resultsCount.value} ${resultsHeading.value}, ${resultsSecondary.value}`
		: `${resultsCount.value} ${resultsHeading.value}`;
});

const noMatch = computed(() => {
	const query = shownQuery.value;
	if (hasFilters.value && query)
		return {
			title: "No pages match",
			hint: "Change the search or remove a filter.",
			button: "Clear all",
		};
	if (query)
		return {
			title: `No pages match “${query}”`,
			hint: "Try another word.",
			button: "Clear search",
		};
	return {
		title: "No pages match these filters",
		hint: "Remove a filter to see more.",
		button: "Clear filters",
	};
});

async function loadMore() {
	const request = params.value;
	moreRequest.value = request;
	try {
		const data = await call("wikify.api.home.get_home", {
			...request,
			start: shownCount.value,
		});
		// The search or filters changed while this page was loading.
		if (request !== params.value) return;
		if (data.resolved_by === "pages") {
			morePages.value.push(...(data.pages || []));
			morePagesHasMore.value = data.has_more;
		} else {
			moreRows.value.push(...(data.rows || []));
			moreRowsHasMore.value = data.rows_has_more;
		}
	} catch (error) {
		if (request !== params.value) return;
		toast.error(error.messages?.[0] || "Could not load more items.");
	} finally {
		if (moreRequest.value === request) moreRequest.value = null;
	}
}

function browseBy(key) {
	router.push({
		query: { ...route.query, by: key },
	});
}

function setFacet(key, values) {
	const next = { ...route.query, [key]: values.length ? values : undefined, by: undefined };
	if (key === "project") {
		next.document = undefined;
	}
	router.push({ query: next });
}

function selectRollupRow(row) {
	const key = row.filter_key;
	const next = { ...route.query, [key]: [row.name], by: undefined };
	if (key === "project") {
		next.document = undefined;
	}
	router.push({ query: next });
}

function clearSearch() {
	search.value = "";
	router.replace({ query: { ...route.query, q: undefined, by: undefined } });
}

function clearAll() {
	search.value = "";
	router.push({ query: {} });
}
</script>

<template>
	<div>
		<AppPageHeader>
			<h1 class="text-md text-ink-gray-9">Home</h1>
			<template #actions>
				<div
					class="ml-auto flex min-w-0 flex-1 items-center justify-end gap-2 pl-3 sm:flex-none"
				>
					<TextInput
						v-if="!noPagesYet && !failed"
						v-model="search"
						type="search"
						enterkeyhint="search"
						placeholder="Search pages"
						aria-label="Search wiki pages"
						class="min-w-0 flex-1 sm:w-64 sm:flex-none"
					>
						<template #prefix>
							<span
								class="lucide-search size-4 text-ink-gray-5"
								aria-hidden="true"
							/>
						</template>
						<template v-if="search" #suffix>
							<Button
								variant="ghost"
								size="sm"
								icon="lucide-x"
								label="Clear search"
								class="-mr-1"
								@click="clearSearch"
							/>
						</template>
					</TextInput>
					<Button
						v-if="!noPagesYet && canUpload"
						variant="solid"
						theme="gray"
						v-bind="actionButtonProps(isMobile, 'lucide-upload', 'Upload PDF')"
						@click="showUpload = true"
					/>
				</div>
			</template>
		</AppPageHeader>

		<div v-if="failed" class="flex flex-col items-center px-3 py-24 text-center" role="alert">
			<span class="lucide-cloud-off size-6 text-ink-gray-4" aria-hidden="true" />
			<h2 class="mt-3 text-base-semibold text-ink-gray-8">Could not load pages</h2>
			<p class="mt-1 max-w-xs text-balance text-p-sm text-ink-gray-5">
				Something went wrong. Try again in a moment.
			</p>
			<Button
				class="mt-4"
				label="Try again"
				icon-left="lucide-rotate-cw"
				:loading="home.loading"
				@click="home.reload()"
			/>
		</div>

		<div v-else-if="noPagesYet" class="flex flex-col items-center px-3 py-24 text-center">
			<span class="lucide-library size-6 text-ink-gray-4" aria-hidden="true" />
			<h2 class="mt-3 text-base-semibold text-ink-gray-8">No wiki pages yet</h2>
			<p class="mt-1 max-w-xs text-balance text-p-sm text-ink-gray-5">
				{{
					canUpload
						? "Upload a PDF. Wikify turns it into a wiki."
						: "Published wiki pages will appear here."
				}}
			</p>
			<Button
				v-if="canUpload"
				variant="solid"
				theme="gray"
				class="mt-4"
				icon-left="lucide-upload"
				label="Upload PDF"
				@click="showUpload = true"
			/>
		</div>

		<div v-else class="space-y-4 px-3 pt-3 pb-40 sm:space-y-5 sm:px-5 sm:pt-4">
			<HomeFacetGrid
				:facets="facets"
				:active-by="resolvedBy"
				:filtered="isFiltered"
				:loading="!home.data"
				@browse="browseBy"
				@update="setFacet"
				@clear="clearAll"
			/>

			<div
				v-if="refetchFailed"
				role="alert"
				class="flex items-center justify-between gap-3 rounded-5 border border-outline-red-2 bg-surface-base px-3.5 py-2.5 text-sm text-ink-gray-8"
			>
				<div class="flex min-w-0 items-center gap-2">
					<span
						class="lucide-cloud-off size-4 shrink-0 text-ink-red-3"
						aria-hidden="true"
					/>
					<span class="min-w-0 break-words"
						>Could not update the list. Showing previous results.</span
					>
				</div>
				<Button
					size="sm"
					variant="outline"
					label="Try again"
					icon-left="lucide-rotate-cw"
					class="shrink-0"
					:loading="home.loading"
					@click="home.reload()"
				/>
			</div>

			<p class="sr-only" aria-live="polite">{{ liveAnnouncement }}</p>

			<div
				v-if="home.data && !hasResults"
				class="flex flex-col items-center py-16 text-center transition-opacity duration-150"
				:class="{ 'opacity-60': showStale }"
				:aria-busy="stale"
			>
				<span class="lucide-search-x size-6 text-ink-gray-4" aria-hidden="true" />
				<h2 class="mt-3 max-w-full break-words text-base-semibold text-ink-gray-8">
					{{ noMatch.title }}
				</h2>
				<p class="mt-1 max-w-xs text-balance text-p-sm text-ink-gray-5">
					{{ noMatch.hint }}
				</p>
				<Button class="mt-4" :label="noMatch.button" @click="clearAll" />
			</div>

			<div
				v-else
				class="space-y-2.5 transition-opacity duration-150"
				:class="{ 'opacity-60': showStale }"
				:aria-busy="stale || !home.data"
			>
				<div class="flex items-center justify-between gap-2">
					<div class="flex min-w-0 items-baseline gap-2">
						<h2 class="text-base-semibold text-ink-gray-9">
							{{ resultsHeading }}
						</h2>
						<span v-if="resultsCount" class="text-sm text-ink-gray-5">
							{{ resultsCount
							}}<template v-if="resultsSecondary">
								· {{ resultsSecondary }}</template
							>
						</span>
					</div>
					<TabButtons v-model="view" :options="VIEWS" aria-label="View" />
				</div>

				<Transition
					enter-active-class="transition-[opacity,transform] duration-150 ease-out-strong motion-reduce:transition-none"
					enter-from-class="opacity-0 translate-y-1 motion-reduce:translate-y-0"
				>
					<HomePageGrid
						v-if="isPagesView && view === 'grid'"
						key="pages-grid"
						:pages="pages"
						:groups="groups"
						:loading="!home.data"
					/>
					<HomePageList
						v-else-if="isPagesView"
						key="pages-list"
						:pages="pages"
						:groups="groups"
						:loading="!home.data"
					/>
					<HomeRollupGrid
						v-else-if="view === 'grid'"
						:key="`${resolvedBy}-grid`"
						:rows="rows"
						:active-by="resolvedBy"
						:active-facet="activeFacet"
						:groups="groups"
						:loading="!home.data"
						@select="selectRollupRow"
					/>
					<HomeRollupList
						v-else
						:key="`${resolvedBy}-list`"
						:rows="rows"
						:active-by="resolvedBy"
						:active-facet="activeFacet"
						:groups="groups"
						:loading="!home.data"
						@select="selectRollupRow"
					/>
				</Transition>

				<div v-if="activeHasMore" class="flex flex-col items-center gap-2 pt-2">
					<Button
						label="Load more"
						:loading="loadingMore"
						:disabled="stale"
						@click="loadMore"
					/>
					<p class="text-sm text-ink-gray-5">
						{{ format(shownCount) }} of {{ format(activeTotal) }}
					</p>
				</div>
			</div>
		</div>

		<NewImportDialog v-if="canUpload" v-model:open="showUpload" />
	</div>
</template>
