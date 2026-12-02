<script setup>
import { computed, nextTick, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { Alert, Badge, Button, LoadingIndicator, useCall } from "frappe-ui";
import { useIsNarrow } from "@/composables/useMediaQuery";
import { setWikiPage } from "@/data/agentContext";
import { renderMermaidIn } from "@/utils/mermaid";

const props = defineProps({
	wikiSpace: { type: String, default: null },
	status: { type: String, default: null },
	// Open review spots; a page holding one gets a dot in the tree.
	issues: { type: Array, default: () => [] },
});
const route = useRoute();
const router = useRouter();
const isNarrow = useIsNarrow();

const tree = useCall({
	url: "/api/v2/method/wiki.api.wiki_space.get_wiki_tree",
	params: () => ({ space_id: props.wikiSpace }),
	immediate: false,
});
watch(
	() => props.wikiSpace,
	(space) => space && tree.reload(),
	{ immediate: true }
);

const nodes = computed(() => {
	const flat = [];
	const walk = (children, depth) => {
		for (const node of children) {
			flat.push({ ...node, depth });
			walk(node.children || [], depth + 1);
		}
	};
	walk(tree.data?.children || [], 0);
	return flat;
});
const spotCounts = computed(() => {
	const counts = {};
	for (const issue of props.issues) {
		const doc = issue.target.wiki_document;
		if (doc) counts[doc] = (counts[doc] || 0) + 1;
	}
	return counts;
});

const selected = computed(
	() =>
		route.query.page ||
		(isNarrow.value ? null : (nodes.value.find((n) => !n.is_group) || nodes.value[0])?.name)
);
function select(name) {
	router.replace({ query: { ...route.query, page: name } });
}
function back() {
	const query = { ...route.query };
	delete query.page;
	router.replace({ query });
}

const page = useCall({
	url: "/api/v2/method/wikify.api.wiki.render_wiki_page",
	immediate: false,
});
watch(selected, (name) => name && page.submit({ wiki_document: name }), { immediate: true });

// An assistant change can rename, move or rewrite the page on screen, so both reload.
defineExpose({
	reload() {
		if (!props.wikiSpace) return;
		tree.reload();
		if (selected.value) page.submit({ wiki_document: selected.value });
	},
});

watch(
	() => page.data,
	(shown) => shown && setWikiPage({ name: shown.name, label: shown.title })
);

const body = ref(null);
watch(
	() => page.data?.html,
	async () => {
		await nextTick();
		await renderMermaidIn(body.value);
	}
);

const pageRange = computed(() => {
	const { page_start: start, page_end: end } = page.data || {};
	if (!start) return null;
	return end && end !== start ? `PDF p. ${start}-${end}` : `PDF p. ${start}`;
});

function onBodyClick(event) {
	const href = event.target.closest("a")?.getAttribute("href");
	const target = href && nodes.value.find((n) => `/${n.route}` === href.split("#")[0]);
	if (!target) return;
	event.preventDefault();
	select(target.name);
}
</script>

<template>
	<div class="flex h-[calc(100dvh-9.5rem)] min-h-0 sm:h-[calc(100vh-7rem)]">
		<div
			v-if="!wikiSpace"
			class="flex flex-1 flex-col items-center justify-center gap-2 p-6 text-center"
		>
			<p class="text-base text-ink-gray-7">No wiki yet</p>
			<p class="text-sm text-ink-gray-5">The draft wiki appears when processing finishes.</p>
		</div>
		<template v-else>
			<nav
				v-if="!isNarrow || !selected"
				class="w-full shrink-0 space-y-0.5 overflow-y-auto p-2 lg:w-72 lg:border-r lg:border-outline-gray-1"
				aria-label="Wiki pages"
			>
				<div v-if="tree.loading && !tree.data" class="flex justify-center py-10">
					<LoadingIndicator class="size-4 text-ink-gray-5" />
				</div>
				<button
					v-for="node in nodes"
					:key="node.name"
					class="flex w-full items-center gap-2 rounded py-1.5 pr-2 text-left text-base"
					:class="
						node.name === selected
							? 'bg-surface-gray-3 text-ink-gray-9'
							: 'text-ink-gray-7 hover:bg-surface-gray-2'
					"
					:style="{ paddingLeft: `${0.5 + node.depth * 0.875}rem` }"
					:aria-current="node.name === selected ? 'page' : undefined"
					@click="select(node.name)"
				>
					<span class="min-w-0 flex-1 truncate">{{ node.title }}</span>
					<span
						v-if="spotCounts[node.name]"
						class="size-2 shrink-0 rounded-full bg-surface-amber-7"
						:title="`${spotCounts[node.name]} spots to review`"
					/>
				</button>
			</nav>

			<article v-if="selected" class="min-w-0 flex-1 overflow-y-auto">
				<div class="mx-auto max-w-3xl space-y-5 px-4 pt-4 pb-16 sm:px-6 sm:pt-6">
					<Button
						v-if="isNarrow"
						variant="ghost"
						icon-left="lucide-arrow-left"
						label="All pages"
						@click="back"
					/>
					<Alert
						v-if="status === 'In Review'"
						theme="yellow"
						:dismissible="false"
						title="Unpublished draft"
						description="Readers cannot see this wiki yet."
					/>
					<div v-if="page.loading && !page.data" class="flex justify-center py-10">
						<LoadingIndicator class="size-5 text-ink-gray-5" />
					</div>
					<template v-else-if="page.data">
						<div class="space-y-2">
							<div class="flex flex-wrap items-center gap-2 text-sm text-ink-gray-5">
								<span v-if="pageRange">{{ pageRange }}</span>
								<Badge
									v-if="page.data.section_type"
									:label="page.data.section_type"
									variant="subtle"
								/>
								<Button
									class="ml-auto"
									variant="ghost"
									size="sm"
									icon-right="lucide-arrow-up-right"
									label="Open in Wiki app"
									:link="`/wiki-app/spaces/${wikiSpace}/page/${page.data.name}`"
								/>
							</div>
							<h1 class="text-3xl font-semibold text-ink-gray-9">
								{{ page.data.title }}
							</h1>
						</div>
						<div
							ref="body"
							class="wiki-page-body prose prose-sm max-w-none dark:prose-invert"
							@click="onBodyClick"
							v-html="page.data.html"
						/>
					</template>
				</div>
			</article>
		</template>
	</div>
</template>

<style>
.wiki-page-body table {
	width: 100%;
	border-collapse: collapse;
}

/* Wide rowspan tables scroll on their own instead of widening the page. */
@media (max-width: 1023px) {
	.wiki-page-body table {
		display: block;
		width: max-content;
		max-width: 100%;
		overflow-x: auto;
	}
}
.wiki-page-body th,
.wiki-page-body td {
	border: 1px solid var(--outline-gray-2, #e5e7eb);
	padding: 0.375rem 0.625rem;
}
</style>
