<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { Badge, Button, Skeleton, call, toast, useCall, useKeyboardShortcut } from "frappe-ui";
import { usePreferredReducedMotion } from "@vueuse/core";
import { useIsNarrow } from "@/composables/useMediaQuery";
import { useWikiEdits } from "@/composables/useWikiEdits";
import { useCategoryFilters } from "@/data/categoryFilters";
import { useCurrentView } from "@/data/currentView";
import { hasDraft } from "@/data/pageDraft";
import ShortcutTooltip from "@/components/ShortcutTooltip.vue";
import PageEditor from "@/components/workspace/PageEditor.vue";
import PageMenu from "@/components/workspace/PageMenu.vue";
import PageTagsBar from "@/components/workspace/PageTagsBar.vue";
import PageSkeleton from "@/components/workspace/PageSkeleton.vue";
import WikiTree from "@/components/workspace/WikiTree.vue";
import { errorText } from "@/utils/format";
import { renderMermaidIn } from "@/utils/mermaid";
import { sanitizeHtml } from "@/utils/sanitizeHtml";
import { useTheme } from "@/utils/useTheme";
import { allNodes } from "@/utils/wikiTree";

const props = defineProps({
	wikiSpace: { type: String, default: null },
	// The document itself is still on its way.
	pending: { type: Boolean, default: false },
	// Tree header when the space has no single top group, i.e. the document owns its space.
	title: { type: String, default: "" },
	// Open review spots; the tree counts them per page.
	issues: { type: Array, default: () => [] },
	pdfOpen: { type: Boolean, default: true },
	hasPdf: { type: Boolean, default: false },
	// Room to leave under the article for the floating tray, in pixels.
	bottomSpace: { type: Number, default: 0 },
	// A fix shown on its page before it is applied: { wiki_document, title, html } from preview_fix.
	preview: { type: Object, default: null },
	// A page shown for a moment, such as the page of a hovered spot, without leaving the selected one.
	peek: { type: String, default: null },
	// Whether the user may rename, move and edit pages here.
	editable: { type: Boolean, default: false },
});
// "changed" asks the parent to reload the review and this pane.
const emit = defineEmits(["show-pdf", "source-page", "changed"]);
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

const tagCaptions = computed(() =>
	Object.fromEntries(
		Object.entries(spaceTagMap.value).map(([page, tags]) => [
			page,
			tags.map((tag) => tag.label).join(", "),
		])
	)
);

const treeLoading = computed(
	() =>
		props.pending ||
		(tree.loading && !tree.data) ||
		(!tagsReady.value && spaceTags.loading && !spaceTags.data)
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

// In a space that several documents share, one top group holds this document. The tree header
// shows its name, so the group is not listed again above its pages.
const spaceRoot = computed(() => {
	const top = tree.data?.children || [];
	return top.length === 1 && top[0].name === tree.data.document_group ? top[0] : null;
});
const treeTitle = computed(() => spaceRoot.value?.title || props.title || "Pages");
const savedNodes = computed(() => spaceRoot.value?.children || tree.data?.children || []);
const edits = useWikiEdits({
	saved: savedNodes,
	top: computed(() => spaceRoot.value?.name || tree.data?.root_group),
	fixed: computed(() => tree.data?.group_texts || []),
	onChanged: () => emit("changed"),
});
const { nodes: topNodes, announcement } = edits;
const nodes = computed(() => allNodes(topNodes.value));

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

// Stays the same page when a move puts another one first.
const firstPage = computed((shown) => {
	const page =
		nodes.value.find((n) => n.name === shown) ||
		nodes.value.find((n) => !n.is_group && n.title !== "Contents") ||
		nodes.value.find((n) => !n.is_group) ||
		nodes.value[0];
	return page?.name;
});
const selected = computed(() => route.query.page || (isNarrow.value ? null : firstPage.value));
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

const editing = ref(hasDraft(route.query.page) ? route.query.page : null);
const editor = ref(null);
const editButton = ref(null);
watch(selected, (name) => {
	if (editing.value !== name) editing.value = null;
});

async function edit(name) {
	if (route.query.page !== name)
		await router.replace({ query: { ...route.query, page: name, pdf: undefined } });
	// The question about unsaved text can keep the user on the page they were editing.
	if (route.query.page === name) editing.value = name;
}

async function closeEditor() {
	editing.value = null;
	await nextTick();
	editButton.value?.$el.focus({ preventScroll: true });
}

let loading = null;
async function onSaved() {
	emit("changed");
	await loading;
}

// An assistant change can rename, move or rewrite the page on screen, so both reload.
defineExpose({
	reload() {
		if (!props.wikiSpace) return;
		rendered.clear();
		tree.reload();
		spaceTags.reload();
		loading = load(current.value);
		editor.value?.check();
	},
	async leaveEditor() {
		if (editor.value && !(await editor.value.mayLeave())) return false;
		editing.value = null;
		return true;
	},
	isEditing: computed(() => Boolean(editing.value)),
});

let sourced = null;
watch(loaded, (shown) => {
	if (!shown || shown.name === props.peek) return;
	if (shown.name !== sourced) emit("source-page", shown);
	sourced = shown.name;
});

const wikiTree = ref(null);
// Moving a row in the page takes the focus off it, and a closing menu or dialog sets it later.
function focusRow(name) {
	requestAnimationFrame(() => wikiTree.value?.focusRow(name));
}
async function step(name, by) {
	const sent = edits.step(name, by);
	focusRow(name);
	if (!(await sent)) focusRow(name);
}
async function backToRow(name) {
	await wikiTree.value?.reveal(name);
	focusRow(name);
}
const treeFilter = ref("");
const closedGroups = ref(new Set());
// A spot can open on the page that is already open, after the user closed its group.
watch(
	() => route.query.spot,
	(spot) => spot && wikiTree.value?.reveal(selected.value),
	{ flush: "post" }
);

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
		showChange();
	},
	// Runs before the body watcher below can take the diagrams, so the scroll waits for them.
	{ flush: "post" }
);

function showChange() {
	const smooth = !fixPreview.value.hover && reducedMotion.value !== "reduce";
	body.value
		?.querySelector(".wikify-change")
		?.scrollIntoView({ behavior: smooth ? "smooth" : "auto", block: "start" });
}

// A taller tray can cover the change, and before it grew the page could not scroll far enough.
watch(
	() => props.bottomSpace,
	(space) => {
		const change = fixPreview.value && body.value?.querySelector(".wikify-change");
		if (!change || !article.value) return;
		const visibleEnd = article.value.getBoundingClientRect().bottom - space;
		if (change.getBoundingClientRect().top > visibleEnd) showChange();
	},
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

const nodeOf = (name) => nodes.value.find((node) => node.name === name);
const editedTitle = computed(() => nodeOf(editing.value)?.title || loaded.value?.title);
const isPage = computed(() => nodeOf(current.value)?.is_group === 0);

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
			v-if="!wikiSpace && !pending"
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
				<div class="flex h-10 shrink-0 items-center gap-1 pr-1.5 pl-4 touch:h-12">
					<div v-if="pending" class="flex-1">
						<Skeleton class="h-3.5 w-24 rounded-4" />
					</div>
					<span
						v-else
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
						class="touch:h-10"
						icon-left="lucide-file-text"
						label="Show PDF"
						@click="emit('show-pdf')"
					/>
				</div>
				<div v-if="treeLoading" class="px-2" aria-busy="true">
					<Skeleton class="mr-8 h-7 rounded-4 touch:mr-11 touch:h-10" />
					<div class="space-y-7 px-2 pt-6 lg:space-y-4 lg:pt-4">
						<Skeleton
							v-for="i in 8"
							:key="i"
							class="h-4 rounded-4"
							:class="i % 3 ? 'w-3/4' : 'w-1/2'"
						/>
					</div>
				</div>
				<div
					v-else-if="tree.error && !tree.data"
					class="flex flex-col items-center gap-2 px-4 py-8 text-center"
				>
					<p class="text-sm text-ink-gray-6">Could not load the pages.</p>
					<Button
						size="sm"
						class="touch:h-10"
						label="Try again"
						icon-left="lucide-rotate-cw"
						@click="
							tree.reload();
							loadSpaceTags();
						"
					/>
				</div>
				<WikiTree
					v-else-if="tree.data"
					ref="wikiTree"
					v-model:filter="treeFilter"
					v-model:closed="closedGroups"
					:nodes="topNodes"
					:selected="selected"
					:peek="peek"
					:issues="issues"
					:captions="tagCaptions"
					:bottom-space="bottomSpace"
					:movable="editable"
					:can-drop="edits.canDrop"
					@select="select"
					@move="edits.moveTo"
					@step="step"
				>
					<template v-if="editable" #row-end="{ row, focusable }">
						<PageMenu
							:row="row"
							:focusable="focusable"
							:current="row.name === (peek || selected)"
							:can-move-up="!treeFilter.trim() && edits.canStep(row.name, -1)"
							:can-move-down="!treeFilter.trim() && edits.canStep(row.name, 1)"
							:can-move-to="edits.destinations(row.name).length > 0"
							@edit="edit(row.name)"
							@rename="edits.askNewTitle(row, backToRow)"
							@step="step(row.name, $event)"
							@move-to="edits.askWhereTo(row, backToRow)"
						/>
					</template>
				</WikiTree>
				<p class="sr-only" role="status">{{ announcement }}</p>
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
			<!-- No scroll-padding here: Chrome then loses the scroll position while the PDF hides the page. -->
			<article
				v-if="current"
				ref="article"
				class="min-w-0 flex-1 overflow-y-auto contain-layout"
				:class="
					articleBar
						? '[&_.wikify-change]:scroll-mt-14'
						: '[&_.wikify-change]:scroll-mt-4'
				"
			>
				<PageEditor
					v-if="editing"
					:key="editing"
					ref="editor"
					:page="editing"
					:title="editedTitle"
					:show-pdf-button="isNarrow ? hasPdf : !pdfOpen"
					:bottom-space="bottomSpace"
					:on-saved="onSaved"
					@close="closeEditor"
					@show-pdf="emit('show-pdf')"
				/>
				<div
					v-if="articleBar"
					v-show="!editing"
					class="sticky top-0 z-10 flex h-10 items-center bg-surface-base px-3 touch:h-12"
				>
					<Button
						v-if="isNarrow"
						variant="ghost"
						size="sm"
						class="-ml-2 touch:h-10"
						icon-left="lucide-arrow-left"
						label="All pages"
						@click="back"
					/>
					<Button
						v-if="!isNarrow || hasPdf"
						class="-mr-2 ml-auto touch:h-10"
						variant="ghost"
						size="sm"
						:icon-left="isNarrow ? 'lucide-file-text' : 'lucide-panel-right-open'"
						label="Show PDF"
						@click="emit('show-pdf')"
					/>
				</div>
				<div
					v-show="!editing"
					class="mx-auto max-w-3xl space-y-5 px-4 pb-16 sm:px-6"
					:class="articleBar ? 'pt-2' : 'pt-4 sm:pt-6'"
					:style="bottomSpace ? { paddingBottom: `${bottomSpace}px` } : undefined"
				>
					<PageSkeleton v-if="!shown && page.loading" />
					<div
						v-else-if="!shown && pageError"
						class="flex flex-col items-center gap-3 py-12 text-center"
					>
						<p class="text-sm text-ink-gray-6">Could not load this page.</p>
						<Button
							size="sm"
							class="touch:h-10"
							label="Try again"
							icon-left="lucide-rotate-cw"
							@click="load(current)"
						/>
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
									v-if="editable && isPage"
									ref="editButton"
									class="ml-auto touch:h-10"
									variant="ghost"
									size="sm"
									icon-left="lucide-pencil"
									label="Edit text"
									@click="edit(currentLoaded.name)"
								/>
								<Button
									:class="{ 'ml-auto': !(editable && isPage) }"
									variant="ghost"
									size="sm"
									class="touch:size-10"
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
			<div
				v-else-if="treeLoading && !isNarrow"
				class="mx-auto w-full max-w-3xl min-w-0 flex-1 px-6 pt-6"
			>
				<PageSkeleton />
			</div>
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
