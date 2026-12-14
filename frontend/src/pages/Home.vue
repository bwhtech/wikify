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
const loadingMore = ref(false);
watch(
	() => home.data,
	() => {
		morePages.value = [];
		moreHasMore.value = null;
	}
);

const pages = computed(() => [...(home.data?.pages || []), ...morePages.value]);
const hasMore = computed(() => moreHasMore.value ?? home.data?.has_more);
const groups = computed(() => home.data?.groups || []);
const filtered = computed(
	() => groups.value.some((group) => group.selected.length) || !!route.query.q
);
const totalPages = computed(
	() => home.data?.numbers.find((number) => number.key === "pages")?.total
);

async function loadMore() {
	loadingMore.value = true;
	try {
		const data = await call("wikify.api.home.get_home", {
			...params.value,
			start: pages.value.length,
		});
		morePages.value.push(...data.pages);
		moreHasMore.value = data.has_more;
	} catch (error) {
		toast.error(error.messages?.[0] || "Could not load more pages.");
	} finally {
		loadingMore.value = false;
	}
}

function setGroup(key, values) {
	router.push({ query: { ...route.query, [key]: values.length ? values : undefined } });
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
				<div class="ml-auto flex shrink-0 items-center gap-2 pl-2">
					<TextInput
						v-model="search"
						type="search"
						placeholder="Search wiki pages"
						aria-label="Search wiki pages"
						class="w-36 sm:w-64"
					>
						<template #prefix>
							<span
								class="lucide-search size-4 text-ink-gray-5"
								aria-hidden="true"
							/>
						</template>
					</TextInput>
					<Button
						variant="solid"
						theme="gray"
						v-bind="actionButtonProps(isMobile, 'lucide-upload', 'Upload PDF')"
						@click="showUpload = true"
					/>
				</div>
			</template>
		</AppPageHeader>

		<div
			class="sticky top-0 z-10 flex items-start gap-3 border-b border-outline-gray-1 bg-surface-base px-3 py-3 sm:px-5"
		>
			<HomeFilters
				class="min-w-0 flex-1"
				:groups="groups"
				@update="setGroup"
				@clear="clearAll"
			/>
			<TabButtons v-model="view" :options="VIEWS" aria-label="View" />
		</div>

		<div class="space-y-5 px-3 pt-5 pb-40 sm:px-5">
			<HomeNumbers :numbers="home.data?.numbers" :filtered="filtered" />

			<div
				v-if="home.data && !pages.length"
				class="flex flex-col items-center gap-3 py-16 text-center"
			>
				<div class="rounded-full bg-surface-gray-2 p-3 text-ink-gray-5">
					<span
						:class="totalPages ? 'lucide-search-x' : 'lucide-library'"
						class="size-6"
						aria-hidden="true"
					/>
				</div>
				<template v-if="totalPages">
					<p class="text-base text-ink-gray-7">No pages match these filters</p>
					<p class="text-sm text-ink-gray-5">
						Remove a filter or search for something else.
					</p>
					<Button label="Clear filters" class="mt-2" @click="clearAll" />
				</template>
				<template v-else>
					<p class="text-base text-ink-gray-7">No wiki pages yet</p>
					<p class="text-sm text-ink-gray-5">
						Upload a PDF. Wikify turns it into a wiki and sorts it for you.
					</p>
					<Button
						variant="solid"
						theme="gray"
						icon-left="lucide-upload"
						label="Upload PDF"
						class="mt-2"
						@click="showUpload = true"
					/>
				</template>
			</div>

			<template v-else>
				<HomePageGrid
					v-if="view === 'grid'"
					:pages="pages"
					:groups="groups"
					:loading="!home.data"
				/>
				<HomePageList v-else :pages="pages" :groups="groups" :loading="!home.data" />
				<div v-if="hasMore" class="flex justify-center">
					<Button label="Load more" :loading="loadingMore" @click="loadMore" />
				</div>
			</template>
		</div>

		<NewImportDialog v-model:open="showUpload" />
	</div>
</template>
