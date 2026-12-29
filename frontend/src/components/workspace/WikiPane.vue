<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import {
	Badge,
	Button,
	LoadingIndicator,
	call,
	toast,
	useCall,
	useKeyboardShortcut,
} from "frappe-ui";
import { usePreferredReducedMotion } from "@vueuse/core";
import { useIsNarrow } from "@/composables/useMediaQuery";
import { useCategoryFilters } from "@/data/categoryFilters";
import { useCurrentView } from "@/data/currentView";
import ShortcutTooltip from "@/components/ShortcutTooltip.vue";
import PageTagsBar from "@/components/workspace/PageTagsBar.vue";
import { errorText } from "@/utils/format";
import { renderMermaidIn } from "@/utils/mermaid";
import { sanitizeHtml } from "@/utils/sanitizeHtml";
import { useTheme } from "@/utils/useTheme";

const props = defineProps({
	wikiSpace: { type: String, default: null },
	// Tree header when the space has no single top group, i.e. the document owns its space.
	title: { type: String, default: "" },
	// Open review spots; a page holding one gets a dot in the tree.
	issues: { type: Array, default: () => [] },
	pdfOpen: { type: Boolean, default: true },
	hasPdf: { type: Boolean, default: false },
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
	url: "/api/v2/method/wikify.api.wiki.get_wiki_tree",
	method: "GET",
	params: () => ({ wiki_space: props.wikiSpace }),
	immediate: false,
});
const spaceTags = useCall({
	url: "/api/v2/method/wikify.api.wiki.get_space_tags",
	method: "GET",
	params: () => ({ wiki_space: props.wikiSpace }),
	immediate: false,
});
const spaceTagMap = ref({});
watch(
	() => spaceTags.data,
	(val) => {
		spaceTagMap.value = val ? { ...val } : {};
	},
	{ immediate: true }
);

const tagsReady = ref(false);
let tagsTimer = null;

function loadSpaceTags() {
	clearTimeout(tagsTimer);
	tagsReady.value = false;
	tagsTimer = setTimeout(() => {
		tagsReady.value = true;
	}, 350);
	spaceTags.reload().finally(() => {
		clearTimeout(tagsTimer);
		tagsReady.value = true;
	});
}

onBeforeUnmount(() => clearTimeout(tagsTimer));

watch(
	() => props.wikiSpace,
	(space) => {
		if (!space) return;
		tree.reload();
		loadSpaceTags();
	},
	{ immediate: true }
);

function pageTags(wikiDocName) {
	return spaceTagMap.value[wikiDocName] || [];
}

function pageTagCaption(wikiDocName) {
	return pageTags(wikiDocName)
		.map((tag) => tag.label)
		.join(", ");
}

const treeLoading = computed(
	() =>
		(tree.loading && !tree.data) || (!tagsReady.value && spaceTags.loading && !spaceTags.data)
);

// When an admin renames, merges, or removes a page tag in Settings, refresh cached page
// tags. Adding a brand-new tag leaves existing page caches valid (and avoids racing Add tag).
const categoryFilters = useCategoryFilters();
watch(
	() => categoryFilters.data,
	(next, prev) => {
		if (!prev || !next || !props.wikiSpace) return;
		const mapPageValues = (list) =>
			new Map(
				list
					.filter((filter) => filter.level === "Page")
					.flatMap((filter) =>
						(filter.values || []).map((value) => [value.name, value.label])
					)
			);
		const before = mapPageValues(prev);
		const after = mapPageValues(next);
		const existingChanged = [...before.entries()].some(
			([name, label]) => after.get(name) !== label
		);
		if (!existingChanged) return;
		rendered.clear();
		spaceTags.reload();
		load(current.value);
	}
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

const TREE_SHORTCUT = "Mod+Backslash";
useKeyboardShortcut({
	combo: TREE_SHORTCUT,
	description: "Show or hide the wiki contents",
	handler: () => {
		if (!isNarrow.value && props.wikiSpace) treeOpen.value = !treeOpen.value;
	},
});

const selected = computed(
	() =>
		route.query.page ||
		(isNarrow.value
			? null
			: (
					nodes.value.find((n) => !n.is_group && n.title !== "Contents") ||
					nodes.value.find((n) => !n.is_group) ||
					nodes.value[0]
			  )?.name)
);
useCurrentView(() => ({ wiki_page: selected.value }));
function select(name) {
	router.replace({ query: { ...route.query, page: name, pdf: undefined } });
}
function back() {
	const query = { ...route.query };
	delete query.page;
	router.replace({ query });
}

// The assistant can delete the page on screen.
watch(nodes, (now, before) => {
	const isOpen = (node) => node.name === route.query.page;
	if (before.some(isOpen) && now.length && !now.some(isOpen)) back();
});

const current = computed(() => props.peek || selected.value);
const page = useCall({
	url: "/api/v2/method/wikify.api.wiki.render_wiki_page",
	immediate: false,
});
const loaded = ref(null);
const pageError = ref(null);
// Kept so sweeping over spots and back does not fetch the same pages again.
const rendered = new Map();
watch(current, load, { immediate: true });

async function load(name) {
	if (!name) return;
	pageError.value = null;
	if (rendered.has(name)) {
		loaded.value = rendered.get(name);
		return;
	}
	try {
		const result = await page.submit({ wiki_document: name });
		if (!result) {
			if (name === current.value) pageError.value = page.error || new Error("Load failed");
			return;
		}
		rendered.set(name, result);
		if (name === current.value) loaded.value = result;
	} catch (error) {
		if (error.name !== "AbortError" && name === current.value) pageError.value = error;
	}
}

// An assistant change can rename, move or rewrite the page on screen, so both reload.
defineExpose({
	reload() {
		if (!props.wikiSpace) return;
		rendered.clear();
		tree.reload();
		spaceTags.reload();
		load(current.value);
	},
});

let sourced = null;
watch(loaded, (shown) => {
	if (!shown || shown.name === props.peek) return;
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

const currentLoaded = computed(() => (loaded.value?.name === current.value ? loaded.value : null));
const fixPreview = computed(() =>
	props.preview?.wiki_document === current.value ? props.preview : null
);
const shown = computed(() => fixPreview.value || currentLoaded.value);
const shownHtml = computed(() => sanitizeHtml(shown.value?.html));
const body = ref(null);
const article = ref(null);
const reducedMotion = usePreferredReducedMotion();
watch(
	() => shown.value?.html,
	async (_html, _before, onCleanup) => {
		let stale = false;
		onCleanup(() => (stale = true));
		await renderMermaidIn(body.value);
		if (stale) return;
		if (!fixPreview.value) {
			if (props.peek && article.value) article.value.scrollTop = 0;
			return;
		}
		const smooth = !fixPreview.value.hover && reducedMotion.value !== "reduce";
		body.value
			?.querySelector(".wikify-change")
			?.scrollIntoView({ behavior: smooth ? "smooth" : "auto", block: "start" });
	},
	// Runs before the body watcher below can take the diagrams, so the scroll waits for them.
	{ flush: "post" }
);

const { resolvedTheme } = useTheme();
watch([body, resolvedTheme], () => renderMermaidIn(body.value));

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

// The top row of the article holds Show PDF while the PDF is closed, and on a narrow screen
// also the way back to the page list.
const articleBar = computed(() => (isNarrow.value ? Boolean(selected.value) : !props.pdfOpen));

const pageRange = computed(() => {
	const { page_start: start, page_end: end } = currentLoaded.value || {};
	if (!start) return null;
	return end && end !== start ? `PDF p. ${start}-${end}` : `PDF p. ${start}`;
});

// Per-(section, filter) save queue lives in WikiPane so navigating to another page mid-save
// never drops the update, and back-to-back failed saves always roll back to the last
// server-confirmed state.
const tagSaveQueues = new Map();
const tagSaveSeq = new Map();
const tagConfirmed = new Map();

function applySectionTags(section, filterName, values, chips) {
	let updatedPageName = null;
	for (const [docName, entry] of rendered.entries()) {
		if (entry.section !== section) continue;
		const nextEntry = {
			...entry,
			tags: { ...(entry.tags || {}), [filterName]: [...values] },
		};
		rendered.set(docName, nextEntry);
		updatedPageName = docName;
	}
	if (loaded.value?.section === section) {
		loaded.value = {
			...loaded.value,
			tags: { ...(loaded.value.tags || {}), [filterName]: [...values] },
		};
		updatedPageName ??= loaded.value.name;
	}
	if (updatedPageName) {
		const others = (spaceTagMap.value[updatedPageName] || []).filter(
			(tag) => tag.filter !== filterName
		);
		const merged = [...others, ...(chips || [])];
		const nextMap = { ...spaceTagMap.value };
		if (merged.length) nextMap[updatedPageName] = merged;
		else delete nextMap[updatedPageName];
		spaceTagMap.value = nextMap;
	}
}

function snapshotSectionTags(section, filterName) {
	let docName = null;
	let values = [];
	for (const [name, entry] of rendered.entries()) {
		if (entry.section !== section) continue;
		docName = name;
		values = [...(entry.tags?.[filterName] || [])];
		break;
	}
	if (!docName && loaded.value?.section === section) {
		docName = loaded.value.name;
		values = [...(loaded.value.tags?.[filterName] || [])];
	}
	const chips = docName
		? (spaceTagMap.value[docName] || []).filter((tag) => tag.filter === filterName)
		: [];
	return { values, chips };
}

function saveSectionTags(section, filterName, values, chips) {
	const key = `${section}:${filterName}`;
	if (!tagConfirmed.has(key)) {
		tagConfirmed.set(key, snapshotSectionTags(section, filterName));
	}
	const seq = (tagSaveSeq.get(key) || 0) + 1;
	tagSaveSeq.set(key, seq);
	applySectionTags(section, filterName, values, chips);

	const run = (tagSaveQueues.get(key) || Promise.resolve())
		.catch(() => {})
		.then(async () => {
			try {
				await call("wikify.api.categories.set_values", {
					doctype: "Source Section",
					name: section,
					filter: filterName,
					values,
				});
				tagConfirmed.set(key, { values: [...values], chips: [...(chips || [])] });
			} catch (error) {
				if (tagSaveSeq.get(key) === seq) {
					const fallback = tagConfirmed.get(key) || { values: [], chips: [] };
					applySectionTags(section, filterName, fallback.values, fallback.chips);
				}
				toast.error(errorText(error, "Could not save tags"));
			} finally {
				if (tagSaveQueues.get(key) === run) {
					tagSaveQueues.delete(key);
					tagConfirmed.delete(key);
				}
			}
		});
	tagSaveQueues.set(key, run);
	return run;
}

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
					<ShortcutTooltip v-if="!isNarrow" text="Hide tree" :combo="TREE_SHORTCUT">
						<Button
							variant="ghost"
							size="sm"
							icon="lucide-panel-left-close"
							label="Hide tree"
							@click="treeOpen = false"
						/>
					</ShortcutTooltip>
					<Button
						v-else-if="hasPdf"
						variant="ghost"
						size="sm"
						icon-left="lucide-file-text"
						label="Show PDF"
						@click="emit('show-pdf')"
					/>
				</div>
				<div ref="nav" class="min-h-0 flex-1 space-y-0.5 overflow-y-auto px-2 pb-10">
					<div v-if="treeLoading" class="flex justify-center py-10">
						<LoadingIndicator class="size-4 text-ink-gray-5" />
					</div>
					<div
						v-else-if="tree.error && !tree.data"
						class="flex flex-col items-center gap-2 px-2 py-8 text-center"
					>
						<p class="text-sm text-ink-gray-6">Could not load pages</p>
						<Button
							variant="subtle"
							size="sm"
							label="Retry"
							@click="
								tree.reload();
								loadSpaceTags();
							"
						/>
					</div>
					<button
						v-for="node in nodes"
						v-else
						:key="node.name"
						:data-page="node.name"
						:aria-describedby="
							pageTagCaption(node.name) ? `tree-tags-${node.name}` : undefined
						"
						class="flex min-h-[44px] w-full touch-manipulation select-none flex-col justify-center gap-0.5 rounded-4 py-2 pr-2 text-left text-sm transition-colors lg:min-h-0 lg:py-1.5"
						:class="
							node.name === current
								? 'bg-surface-gray-3 text-ink-gray-9'
								: 'text-ink-gray-7 active:bg-surface-gray-3 [@media(hover:hover)]:hover:bg-surface-gray-2'
						"
						:style="{ paddingLeft: `${0.5 + node.depth * 0.75}rem` }"
						:aria-current="node.name === current ? 'page' : undefined"
						@click="select(node.name)"
					>
						<span class="flex w-full items-center gap-2">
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
							<span v-if="spotSeverity[node.name]" class="sr-only">
								{{
									spotSeverity[node.name] === "blocks"
										? ", has spots that block publishing"
										: ", has spots to review"
								}}
							</span>
						</span>
						<span
							v-if="pageTagCaption(node.name)"
							:id="`tree-tags-${node.name}`"
							class="block w-full truncate text-xs"
							:class="node.name === current ? 'text-ink-gray-7' : 'text-ink-gray-6'"
							:title="pageTagCaption(node.name)"
						>
							{{ pageTagCaption(node.name) }}
						</span>
					</button>
				</div>
			</nav>
			<div
				v-else-if="!isNarrow"
				class="flex w-11 shrink-0 flex-col items-center border-r border-outline-gray-1 pt-1.5"
			>
				<ShortcutTooltip text="Show tree" :combo="TREE_SHORTCUT" side="right">
					<Button
						variant="ghost"
						size="sm"
						icon="lucide-panel-left-open"
						label="Show tree"
						@click="treeOpen = true"
					/>
				</ShortcutTooltip>
			</div>

			<!-- contain-layout and isolate keep position: fixed in a page's own HTML from covering the app. -->
			<article
				v-if="current"
				ref="article"
				class="min-w-0 flex-1 overflow-y-auto contain-layout"
			>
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
						v-if="!isNarrow || hasPdf"
						class="ml-auto"
						variant="ghost"
						size="sm"
						:icon-left="isNarrow ? 'lucide-file-text' : 'lucide-panel-right-open'"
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
					<div
						v-else-if="!shown && pageError"
						class="flex flex-col items-center gap-3 py-12 text-center"
					>
						<p class="text-sm text-ink-gray-6">Could not load this page</p>
						<Button variant="subtle" size="sm" label="Retry" @click="load(current)" />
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
									:href="`/wiki-app/spaces/${wikiSpace}/page/${currentLoaded.name}`"
								/>
							</div>
							<h1 class="text-3xl font-semibold text-ink-gray-9">
								{{ shown.title }}
							</h1>
							<PageTagsBar
								v-if="!fixPreview && currentLoaded?.section"
								:key="currentLoaded.section"
								:section="currentLoaded.section"
								:tags="currentLoaded.tags"
								:can-write="Boolean(currentLoaded.can_write)"
								:on-save="saveSectionTags"
							/>
						</div>
						<div
							ref="body"
							class="wiki-page-body isolate prose prose-sm max-w-none dark:prose-invert"
							@click="onBodyClick"
							v-html="shownHtml"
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
	@apply -ml-3 scroll-mt-6 rounded-r-1 border-l-2 pl-2.5;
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
