<script setup>
import { computed, nextTick, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { Badge, Button, LoadingIndicator, useCall } from "frappe-ui";
import { useIsNarrow } from "@/composables/useMediaQuery";
import { setWikiPage } from "@/data/agentContext";
import { renderMermaidIn } from "@/utils/mermaid";

const props = defineProps({
	wikiSpace: { type: String, default: null },
	status: { type: String, default: null },
	// Open review spots; a page holding one gets a dot in the tree.
	issues: { type: Array, default: () => [] },
	pdfOpen: { type: Boolean, default: true },
	// Room to leave under the article for the floating tray, in pixels.
	bottomSpace: { type: Number, default: 0 },
	// A fix shown on its page before it is applied: { title, html } from preview_fix.
	preview: { type: Object, default: null },
});
const emit = defineEmits(["show-pdf", "source-page"]);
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
const spotSeverity = computed(() => {
	const severity = {};
	for (const issue of props.issues) {
		const doc = issue.target.wiki_document;
		if (doc && severity[doc] !== "blocks") severity[doc] = issue.severity;
	}
	return severity;
});

const TREE_KEY = "wikify.workspace.tree";
const treeOpen = ref(readTreeOpen());
watch(treeOpen, (open) => {
	try {
		localStorage.setItem(TREE_KEY, String(open));
	} catch {
		// Blocked storage only loses the remembered layout.
	}
});
const showTree = computed(() => (isNarrow.value ? !selected.value : treeOpen.value));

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
	(shown) => {
		if (!shown) return;
		setWikiPage({ name: shown.name, label: shown.title });
		if (shown.page_start) emit("source-page", shown.page_start);
	}
);

const shown = computed(() => props.preview || page.data);
const body = ref(null);
const article = ref(null);
watch(
	() => shown.value?.html,
	async () => {
		await nextTick();
		await renderMermaidIn(body.value);
		if (props.preview) {
			body.value
				?.querySelector(".wikify-change")
				?.scrollIntoView({ behavior: "smooth", block: "start" });
		}
	}
);

let scrollBeforePreview = null;
watch(
	() => Boolean(props.preview),
	async (previewing) => {
		if (previewing) {
			scrollBeforePreview = article.value?.scrollTop ?? null;
			return;
		}
		await nextTick();
		if (article.value && scrollBeforePreview != null)
			article.value.scrollTop = scrollBeforePreview;
		scrollBeforePreview = null;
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

function readTreeOpen() {
	try {
		return localStorage.getItem(TREE_KEY) !== "false";
	} catch {
		return true;
	}
}
</script>

<template>
	<div class="flex h-full min-h-0 min-w-0 flex-col">
		<div class="flex h-10 shrink-0 items-center gap-1 border-b border-outline-gray-1 px-2">
			<Button
				v-if="wikiSpace && !isNarrow"
				variant="ghost"
				size="sm"
				:icon="treeOpen ? 'lucide-panel-left-close' : 'lucide-panel-left-open'"
				:label="treeOpen ? 'Hide contents' : 'Show contents'"
				@click="treeOpen = !treeOpen"
			/>
			<Button
				v-if="isNarrow && selected"
				variant="ghost"
				size="sm"
				icon-left="lucide-arrow-left"
				label="All pages"
				@click="back"
			/>
			<template v-if="status === 'In Review'">
				<span class="shrink-0 px-1 text-sm text-ink-gray-7">Unpublished draft</span>
				<span class="hidden truncate text-sm text-ink-gray-5 sm:inline"
					>Readers cannot see this wiki yet.</span
				>
			</template>
			<span v-else-if="status === 'Published'" class="truncate px-1 text-sm text-ink-gray-7"
				>Published. Edit pages in the Wiki app.</span
			>
			<span v-else class="px-1 text-sm text-ink-gray-7">Wiki</span>
			<Button
				v-if="!pdfOpen && !isNarrow"
				class="ml-auto"
				variant="outline"
				size="sm"
				icon-left="lucide-panel-right-open"
				label="Show PDF"
				@click="emit('show-pdf')"
			/>
		</div>

		<div
			v-if="!wikiSpace"
			class="flex flex-1 flex-col items-center justify-center gap-2 p-6 text-center"
		>
			<p class="text-base text-ink-gray-7">No wiki yet</p>
			<p class="text-sm text-ink-gray-5">The draft wiki appears when processing finishes.</p>
		</div>
		<div v-else class="flex min-h-0 flex-1">
			<nav
				v-if="showTree"
				class="w-full shrink-0 space-y-0.5 overflow-y-auto p-2 lg:w-[200px] lg:border-r lg:border-outline-gray-1"
				aria-label="Wiki pages"
			>
				<div v-if="tree.loading && !tree.data" class="flex justify-center py-10">
					<LoadingIndicator class="size-4 text-ink-gray-5" />
				</div>
				<button
					v-for="node in nodes"
					:key="node.name"
					class="flex w-full items-center gap-2 rounded py-1.5 pr-2 text-left text-sm"
					:class="
						node.name === selected
							? 'bg-surface-gray-3 text-ink-gray-9'
							: 'text-ink-gray-7 hover:bg-surface-gray-2'
					"
					:style="{ paddingLeft: `${0.5 + node.depth * 0.75}rem` }"
					:aria-current="node.name === selected ? 'page' : undefined"
					@click="select(node.name)"
				>
					<span class="min-w-0 flex-1 truncate">{{ node.title }}</span>
					<span
						v-if="spotSeverity[node.name]"
						class="size-2 shrink-0 rounded-full"
						:class="
							spotSeverity[node.name] === 'blocks'
								? 'bg-surface-red-6'
								: 'bg-surface-amber-7'
						"
						:title="
							spotSeverity[node.name] === 'blocks'
								? 'Has spots that block publishing'
								: 'Has spots to review'
						"
					/>
				</button>
			</nav>

			<article
				v-if="selected || preview"
				ref="article"
				class="min-w-0 flex-1 overflow-y-auto"
			>
				<div
					class="mx-auto max-w-3xl space-y-5 px-4 pt-4 pb-16 sm:px-6 sm:pt-6"
					:style="bottomSpace ? { paddingBottom: `${bottomSpace}px` } : undefined"
				>
					<div v-if="!shown && page.loading" class="flex justify-center py-10">
						<LoadingIndicator class="size-5 text-ink-gray-5" />
					</div>
					<template v-else-if="shown">
						<div class="space-y-2">
							<div
								v-if="preview"
								class="flex flex-wrap items-center gap-2 text-sm text-ink-gray-5"
							>
								<Badge label="Preview" theme="blue" variant="subtle" />
								<span
									>Not applied yet. Green is added, struck red is removed.</span
								>
							</div>
							<div
								v-else
								class="flex flex-wrap items-center gap-2 text-sm text-ink-gray-5"
							>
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
									icon="lucide-arrow-up-right"
									label="Open in Wiki"
									tooltip="Open in Wiki"
									:link="`/wiki-app/spaces/${wikiSpace}/page/${page.data.name}`"
								/>
							</div>
							<h1 class="text-3xl font-semibold text-ink-gray-9">
								{{ shown.title }}
							</h1>
						</div>
						<div
							ref="body"
							class="wiki-page-body prose prose-sm max-w-none dark:prose-invert"
							@click="onBodyClick"
							v-html="shown.html"
						/>
					</template>
				</div>
			</article>
		</div>
	</div>
</template>

<style>
/* Wide tables scroll on their own instead of widening the pane. */
.wiki-page-body table {
	display: block;
	width: max-content;
	max-width: 100%;
	overflow-x: auto;
	border-collapse: collapse;
}
.wiki-page-body .wikify-change {
	@apply -ml-3 scroll-mt-6 rounded-r-sm border-l-2 pl-2.5;
}
.wiki-page-body .wikify-change[data-change="added"] {
	@apply border-outline-green-3 bg-surface-green-2;
}
.wiki-page-body .wikify-change[data-change="removed"] {
	@apply border-outline-red-3 bg-surface-red-1 text-ink-gray-5 line-through;
}
.wiki-page-body th,
.wiki-page-body td {
	border: 1px solid var(--outline-gray-2, #e5e7eb);
	padding: 0.375rem 0.625rem;
}
</style>
