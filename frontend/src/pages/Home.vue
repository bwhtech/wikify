<script setup>
import { computed, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { useStorage, watchDebounced } from "@vueuse/core";
import { Button, TabButtons, TextInput, call, toast, useCall } from "frappe-ui";
import AppPageHeader from "@/components/AppPageHeader.vue";
import NewImportDialog from "@/components/NewImportDialog.vue";
import HomeFilters from "@/components/home/HomeFilters.vue";
import HomeNumbers from "@/components/home/HomeNumbers.vue";
import HomePageGrid from "@/components/home/HomePageGrid.vue";
import HomePageList from "@/components/home/HomePageList.vue";
import { useIsMobile } from "@/composables/useMediaQuery";
import { actionButtonProps } from "@/utils/actionButton";
import { clear as clearAgentContext } from "@/data/agentContext";

const route = useRoute();
const router = useRouter();
const isMobile = useIsMobile();
const showUpload = ref(false);
const view = useStorage("wikify.home.view", "list");
const VIEWS = [
	{ label: "List", value: "list", icon: "lucide-list" },
	{ label: "Grid", value: "grid", icon: "lucide-layout-grid" },
];

onMounted(clearAgentContext);

const search = ref(String(route.query.q || ""));
watch(
	() => route.query.q,
	(q) => (search.value = String(q || ""))
);
watchDebounced(
	search,
	(q) => {
		if (q.trim() === String(route.query.q || "")) return;
		router.replace({ query: { ...route.query, q: q.trim() || undefined } });
	},
	{ debounce: 300 }
);

const params = computed(() => {
	const { q, ...filters } = route.query;
	return { filters: JSON.stringify(filters), search: q || "" };
});

const home = useCall({
	url: "/api/v2/method/wikify.api.home.get_home",
	method: "GET",
	params: () => params.value,
	refetch: true,
});

const morePages = ref([]);
const moreHasMore = ref(null);
// The request "Load more" is waiting on, so a search change never inherits its spinner.
const moreRequest = ref(null);
const loadingMore = computed(() => moreRequest.value === params.value);
// The search the shown results came from, so the no-match copy does not change before they do.
const shownQuery = ref(route.query.q);
watch(
	() => home.data,
	() => {
		morePages.value = [];
		moreHasMore.value = null;
		shownQuery.value = route.query.q;
	}
);

const pages = computed(() => [...(home.data?.pages || []), ...morePages.value]);
const hasMore = computed(() => moreHasMore.value ?? home.data?.has_more);
// List column width from the group's options, not the rows, so columns stay put while searching.
function columnWeight(group) {
	const labels = (group.options || [])
		.map((option) => option.label.length)
		.sort((a, b) => b - a);
	const longest = Math.max(
		labels[0] + (labels[1] || 0) + 2 || 0,
		(group.empty_label || "").length
	);
	return Math.min(Math.max(longest / 14, 1), 1.6).toFixed(2);
}

// Remember the last layout so the loading state has the same filters and numbers.
const shape = useStorage("wikify.home.shape", { groups: [], numbers: [] });
watch(
	() => home.data,
	(data) => {
		if (!data) return;
		shape.value = {
			groups: groups.value.map(({ key, label, icon, show_in_list, weight }) => ({
				key,
				label,
				icon,
				show_in_list,
				weight,
			})),
			numbers: data.numbers.map(({ key, label }) => ({ key, label })),
		};
	}
);
const groups = computed(() => {
	if (!home.data) {
		return shape.value.groups.map((group) => ({ ...group, options: [], selected: [] }));
	}
	return home.data.groups.map((group) => ({ ...group, weight: columnWeight(group) }));
});
const hasFilters = computed(() => groups.value.some((group) => group.selected.length));
const matchingPages = computed(
	() => home.data?.numbers.find((number) => number.key === "pages")?.value
);
const totalPages = computed(
	() => home.data?.numbers.find((number) => number.key === "pages")?.total
);
const noPagesYet = computed(() => totalPages.value === 0);
const failed = computed(() => home.error && !home.data);
watch(
	() => home.error,
	(error) => {
		if (error && home.data) toast.error("Could not update the list. Try again in a moment.");
	}
);
// A tile for a filter in use repeats its chips, so it drops out.
const numbers = computed(() => {
	if (!home.data) return shape.value.numbers;
	const selected = new Set(groups.value.filter((g) => g.selected.length).map((g) => g.key));
	return home.data.numbers.filter((item) => !selected.has(item.key));
});
const stale = computed(() => home.loading && !!home.data);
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
			start: pages.value.length,
		});
		// The search or filters changed while this page was loading.
		if (request !== params.value) return;
		morePages.value.push(...data.pages);
		moreHasMore.value = data.has_more;
	} catch (error) {
		if (request !== params.value) return;
		toast.error(error.messages?.[0] || "Could not load more pages.");
	} finally {
		if (moreRequest.value === request) moreRequest.value = null;
	}
}

function setGroup(key, values) {
	router.push({ query: { ...route.query, [key]: values.length ? values : undefined } });
}

function clearSearch() {
	search.value = "";
	router.replace({ query: { ...route.query, q: undefined } });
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
						v-if="!noPagesYet"
						variant="solid"
						theme="gray"
						v-bind="actionButtonProps(isMobile, 'lucide-upload', 'Upload PDF')"
						@click="showUpload = true"
					/>
				</div>
			</template>
		</AppPageHeader>

		<div
			v-if="!failed && !noPagesYet"
			class="border-b border-outline-gray-1 bg-surface-base px-3 py-2.5 sm:sticky sm:top-0 sm:z-10 sm:px-5"
		>
			<HomeFilters
				:groups="groups"
				:loading="!home.data"
				@update="setGroup"
				@clear="clearAll"
			>
				<TabButtons v-model="view" :options="VIEWS" aria-label="View" />
			</HomeFilters>
		</div>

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
				Upload a PDF. Wikify turns it into a wiki and sorts it for you.
			</p>
			<Button
				variant="solid"
				theme="gray"
				class="mt-4"
				icon-left="lucide-upload"
				label="Upload PDF"
				@click="showUpload = true"
			/>
		</div>

		<div v-else class="space-y-4 px-3 pt-4 pb-40 sm:space-y-5 sm:px-5 sm:pt-5">
			<HomeNumbers
				v-if="!home.data || pages.length"
				class="transition-opacity duration-150"
				:class="{ 'opacity-60': stale }"
				:numbers="numbers"
			/>

			<div
				v-if="home.data && !pages.length"
				class="flex flex-col items-center py-16 text-center transition-opacity duration-150"
				:class="{ 'opacity-60': stale }"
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
				class="space-y-5 transition-opacity duration-150"
				:class="{ 'opacity-60': stale }"
				:aria-busy="stale || !home.data"
			>
				<Transition
					mode="out-in"
					enter-active-class="transition-opacity duration-150 ease-out"
					enter-from-class="opacity-0"
					leave-active-class="transition-opacity duration-100 ease-out"
					leave-to-class="opacity-0"
				>
					<HomePageGrid
						v-if="view === 'grid'"
						:pages="pages"
						:groups="groups"
						:loading="!home.data"
					/>
					<HomePageList v-else :pages="pages" :groups="groups" :loading="!home.data" />
				</Transition>
				<div v-if="hasMore" class="flex flex-col items-center gap-2">
					<Button
						label="Load more"
						:loading="loadingMore"
						:disabled="stale"
						@click="loadMore"
					/>
					<p class="text-sm tabular-nums text-ink-gray-5">
						{{ pages.length }} of {{ matchingPages }}
					</p>
				</div>
			</div>
		</div>

		<NewImportDialog v-model:open="showUpload" />
	</div>
</template>
