<script setup>
import { computed, nextTick, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import {
	Badge,
	Button,
	LoadingIndicator,
	Tooltip,
	formatShortcutLabel,
	useCall,
	useShortcut,
} from "frappe-ui";
import { usePreferredReducedMotion } from "@vueuse/core";
import { useIsNarrow } from "@/composables/useMediaQuery";
import { setWikiPage } from "@/data/agentContext";
import { renderMermaidIn } from "@/utils/mermaid";

const props = defineProps({
	wikiSpace: { type: String, default: null },
	// Tree header when the space has no single top group, i.e. the document owns its space.
	title: { type: String, default: "" },
	// Open review spots; a page holding one gets a dot in the tree.
	issues: { type: Array, default: () => [] },
	pdfOpen: { type: Boolean, default: true },
	// Room to leave under the article for the floating tray, in pixels.
	bottomSpace: { type: Number, default: 0 },
	// A fix shown on its page before it is applied: { wiki_document, title, html } from preview_fix.
	preview: { type: Object, default: null },
	// A page shown for a moment, such as the page of a hovered spot, without leaving the selected one.
	peek: { type: String, default: null },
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

// A wiki built by Wikify has one top group named after the space. The tree header
// shows that name, so the group is not listed again above its pages.
const spaceRoot = computed(() => {
	const top = tree.data?.children || [];
	return top.length === 1 && top[0].is_group ? top[0] : null;
});
const treeTitle = computed(() => spaceRoot.value?.title || props.title || "Pages");
const nodes = computed(() => {
	const flat = [];
	const walk = (children, depth) => {
		for (const node of children) {
			flat.push({ ...node, depth });
			walk(node.children || [], depth + 1);
		}
	};
	walk(spaceRoot.value?.children || tree.data?.children || [], 0);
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

const TREE_SHORTCUT = { key: "\\", ctrl: true };
const treeShortcut = formatShortcutLabel(TREE_SHORTCUT);
useShortcut({
	...TREE_SHORTCUT,
	description: "Show or hide the wiki contents",
	handler: () => {
		if (!isNarrow.value && props.wikiSpace) treeOpen.value = !treeOpen.value;
	},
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

const current = computed(() => props.peek || selected.value);
const page = useCall({
	url: "/api/v2/method/wikify.api.wiki.render_wiki_page",
	immediate: false,
});
const loaded = ref(null);
// Kept so sweeping over spots and back does not fetch the same pages again.
const rendered = new Map();
watch(current, load, { immediate: true });

async function load(name) {
	if (!name) return;
	if (rendered.has(name)) {
		loaded.value = rendered.get(name);
		return;
	}
	const result = await page.submit({ wiki_document: name });
	if (!result) return;
	rendered.set(name, result);
	if (name === current.value) loaded.value = result;
}

// An assistant change can rename, move or rewrite the page on screen, so both reload.
defineExpose({
	reload() {
		if (!props.wikiSpace) return;
		rendered.clear();
		tree.reload();
		load(current.value);
	},
});

let sourced = null;
watch(loaded, (shown) => {
	if (!shown || shown.name === props.peek) return;
	setWikiPage({ name: shown.name, label: shown.title });
	if (shown.name !== sourced) emit("source-page", shown);
	sourced = shown.name;
});

const nav = ref(null);
watch(current, async (name) => {
	await nextTick();
	nav.value
		?.querySelector(`[data-page="${CSS.escape(name || "")}"]`)
		?.scrollIntoView({ block: "nearest" });
});

const fixPreview = computed(() =>
	props.preview?.wiki_document === current.value ? props.preview : null
);
const shown = computed(() => fixPreview.value || loaded.value);
const body = ref(null);
const article = ref(null);
const reducedMotion = usePreferredReducedMotion();
watch(
	() => shown.value?.html,
	async () => {
		await nextTick();
		await renderMermaidIn(body.value);
		if (!fixPreview.value) {
			if (props.peek && article.value) article.value.scrollTop = 0;
			return;
		}
		const smooth = !fixPreview.value.hover && reducedMotion.value !== "reduce";
		body.value
			?.querySelector(".wikify-change")
			?.scrollIntoView({ behavior: smooth ? "smooth" : "auto", block: "start" });
	}
);

let scrollBeforePreview = null;
watch(
	() => Boolean(fixPreview.value || props.peek),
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

// The top row of the article holds Show PDF while the PDF is closed, and the way back to
// the page list on a narrow screen.
const articleBar = computed(() => (isNarrow.value ? Boolean(selected.value) : !props.pdfOpen));

const pageRange = computed(() => {
	const { page_start: start, page_end: end } = loaded.value || {};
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
				class="flex w-full shrink-0 flex-col lg:w-[220px] lg:border-r lg:border-outline-gray-1"
				aria-label="Wiki pages"
			>
				<div class="flex h-10 shrink-0 items-center gap-1 pr-1.5 pl-4">
					<span
						class="min-w-0 flex-1 truncate text-sm-medium text-ink-gray-6"
						:title="treeTitle"
						>{{ treeTitle }}</span
					>
					<Button
						v-if="!isNarrow"
						variant="ghost"
						size="sm"
						icon="lucide-panel-left-close"
						label="Hide tree"
						:tooltip="`Hide tree (${treeShortcut})`"
						@click="treeOpen = false"
					/>
				</div>
				<div ref="nav" class="min-h-0 flex-1 space-y-0.5 overflow-y-auto px-2 pb-10">
					<div v-if="tree.loading && !tree.data" class="flex justify-center py-10">
						<LoadingIndicator class="size-4 text-ink-gray-5" />
					</div>
					<button
						v-for="node in nodes"
						:key="node.name"
						:data-page="node.name"
						class="flex w-full items-center gap-2 rounded py-1.5 pr-2 text-left text-sm"
						:class="
							node.name === current
								? 'bg-surface-gray-3 text-ink-gray-9'
								: 'text-ink-gray-7 hover:bg-surface-gray-2 active:bg-surface-gray-3'
						"
						:style="{ paddingLeft: `${0.5 + node.depth * 0.75}rem` }"
						:aria-current="node.name === current ? 'page' : undefined"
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
				</div>
			</nav>
			<div
				v-else-if="!isNarrow"
				class="flex w-11 shrink-0 flex-col items-center border-r border-outline-gray-1 pt-1.5"
			>
				<Tooltip :text="`Show tree (${treeShortcut})`" placement="right">
					<Button
						variant="ghost"
						size="sm"
						icon="lucide-panel-left-open"
						label="Show tree"
						@click="treeOpen = true"
					/>
				</Tooltip>
			</div>

			<article v-if="current" ref="article" class="min-w-0 flex-1 overflow-y-auto">
				<div
					v-if="articleBar"
					class="sticky top-0 z-10 flex h-10 items-center bg-surface-base px-3"
				>
					<Button
						v-if="isNarrow"
						variant="ghost"
						size="sm"
						icon-left="lucide-arrow-left"
						label="All pages"
						@click="back"
					/>
					<Button
						v-else
						class="ml-auto"
						variant="ghost"
						size="sm"
						icon-left="lucide-panel-right-open"
						label="Show PDF"
						@click="emit('show-pdf')"
					/>
				</div>
				<div
					class="mx-auto max-w-3xl space-y-5 px-4 pb-16 sm:px-6"
					:class="articleBar ? 'pt-2' : 'pt-4 sm:pt-6'"
					:style="bottomSpace ? { paddingBottom: `${bottomSpace}px` } : undefined"
				>
					<div v-if="!shown && page.loading" class="flex justify-center py-10">
						<LoadingIndicator class="size-5 text-ink-gray-5" />
					</div>
					<template v-else-if="shown">
						<div class="space-y-2">
							<div
								v-if="fixPreview"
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
								<Button
									class="ml-auto"
									variant="ghost"
									size="sm"
									icon="lucide-arrow-up-right"
									label="Open in Wiki"
									tooltip="Open in Wiki"
									:link="`/wiki-app/spaces/${wikiSpace}/page/${loaded.name}`"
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
/* A percentage max-width gives a cell image no width of its own, so the cell squeezes it to nothing. */
.wiki-page-body td img,
.wiki-page-body th img {
	max-width: none;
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
