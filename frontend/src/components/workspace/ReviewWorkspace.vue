<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import { useEventListener, useThrottleFn } from "@vueuse/core";
import { NavigationFailureType, isNavigationFailure, useRoute, useRouter } from "vue-router";
import PdfPane from "@/components/PdfPane.vue";
import ProcessingState from "@/components/workspace/ProcessingState.vue";
import ReviewTray from "@/components/workspace/ReviewTray.vue";
import WikiPane from "@/components/workspace/WikiPane.vue";
import { flaggedPages, sortIssues } from "@/components/review/meta";
import { useIsNarrow } from "@/composables/useMediaQuery";
import { useDragOffset } from "@/composables/useDragOffset";
import { HOVER_DELAY, useFixPreview } from "@/composables/useFixPreview";
import { usePaneSplit } from "@/composables/usePaneSplit";
import { usePdfSheet } from "@/composables/usePdfSheet";
import { useCurrentView } from "@/data/currentView";

const props = defineProps({
	importName: { type: String, required: true },
	imp: { type: Object, default: null },
	// The get_review call.
	review: { type: Object, required: true },
	// From useRemainingWork.
	work: { type: Object, required: true },
});
const emit = defineEmits(["changed", "show-raw"]);
const route = useRoute();
const router = useRouter();

const isNarrow = useIsNarrow();
const split = usePaneSplit();
const { wikiWidth, pdfOpen } = split;
// Until the document is here its PDF pane holds its place, or the page would jump aside.
const hasPdf = computed(() => !props.imp || Boolean(props.imp.source_document));
const showPdf = computed(
	() => hasPdf.value && (isNarrow.value ? Boolean(route.query.pdf) : pdfOpen.value)
);
const sideBySide = computed(() => showPdf.value && !isNarrow.value);
const sheetOpen = computed(() => showPdf.value && isNarrow.value);

const status = computed(() => props.imp?.status);
const issues = computed(() => sortIssues(props.review.data?.issues || []));
const inReview = computed(() => status.value === "In Review");
// Outside review nobody can act on a spot here, so the tree and the PDF stay plain.
const marked = computed(() => (inReview.value ? issues.value : []));
const flagged = computed(() => flaggedPages(marked.value));
const showTray = computed(() => inReview.value && props.review.data);

const spotId = computed(() => route.query.spot || null);
const pdfPage = ref(1);
const pdfPane = ref(null);
// An import adds the PDF pages one by one while it reads them.
const reloadPdf = useThrottleFn(() => pdfPane.value?.reload(), 2000, true);
watch(
	() =>
		props.imp &&
		(props.imp.stage_key === "read" ? props.imp.stage_label : props.imp.stage_key),
	(_, before) => before !== null && reloadPdf()
);
const sheet = usePdfSheet(sheetOpen, pdfPage);
const regions = ref([]);
const hoverId = ref(null);
const peekPage = ref(null);
const chosenFix = ref("");
let pageBeforeHover = null;
let hoverTimer = null;

// A hovered spot turns the PDF for a moment; the page the user was on is still the one they mean.
useCurrentView(() => ({
	pdf_page: showPdf.value ? pageBeforeHover ?? pdfPage.value : null,
	spot: spotId.value,
}));

const previewTarget = computed(() => {
	if (hoverId.value && hoverId.value !== spotId.value)
		return { issueId: hoverId.value, hover: true };
	if (spotId.value) return { issueId: spotId.value, suggestion: chosenFix.value };
	return null;
});
const { preview, refresh: refreshPreview } = useFixPreview(props.importName, previewTarget);
watch(() => props.review.data, refreshPreview);

// Waits like the preview does, so sweeping the list does not turn the wiki and PDF on every row.
function hoverSpot(id) {
	clearTimeout(hoverTimer);
	hoverId.value = id;
	const issue = id && issues.value.find((found) => found.id === id);
	if (issue) {
		hoverTimer = setTimeout(() => {
			peekPage.value = issue.target.wiki_document || null;
			if (!issue.first_page) return;
			pageBeforeHover ??= pdfPage.value;
			showPdfPage(issue.first_page);
		}, HOVER_DELAY);
		return;
	}
	peekPage.value = null;
	if (pageBeforeHover != null) showPdfPage(pageBeforeHover);
	pageBeforeHover = null;
}

let isLeaving = false;
async function selectSpot(id) {
	clearTimeout(hoverTimer);
	const pageToKeep = pageBeforeHover;
	pageBeforeHover = null;
	peekPage.value = null;
	chosenFix.value = "";
	const issue = issues.value.find((found) => found.id === id);
	const page = issue?.target.wiki_document || route.query.page;
	const query = { ...route.query, spot: id, page, pdf: undefined };
	isLeaving = true;
	const failure = await router.replace({ query });
	isLeaving = false;
	const stopped = isNavigationFailure(failure, NavigationFailureType.aborted);
	const pdfTarget = stopped ? pageToKeep : issue?.first_page;
	if (pdfTarget) showPdfPage(pdfTarget);
	// Unsaved text can keep the user on a page after its spot was settled.
	if (stopped && spotId.value && !issues.value.some((found) => found.id === spotId.value))
		clearSpot();
}

function clearSpot() {
	// `selectSpot` clears the spot itself when the user stays.
	if (isLeaving) return;
	const query = { ...route.query };
	delete query.spot;
	router.replace({ query });
	regions.value = [];
	chosenFix.value = "";
}

// The page in ?pdf= is one that a link asked for or the user turned to, so the wiki leaves it
// alone. But Show PDF can be tapped before the wiki page and its spot load, and then the PDF
// still has to turn to them, until the user touches it.
let followsWiki = false;
let loadedSpot = null;
// A spot in the URL beside another page: the user went on to that page and left the spot open.
let openSpot = route.query.page ? spotId.value : null;
watch(spotId, () => (openSpot = null));

async function onSpotLoaded(issue) {
	const page = issue.target.wiki_document;
	const isAway = Boolean(page) && route.query.page !== page;
	const stays = isAway && Boolean(route.query.page || isNarrow.value) && issue.id === openSpot;
	const turns = !route.query.pdf || (followsWiki && issue.id !== loadedSpot);
	loadedSpot = openSpot = issue.id;
	regions.value = (issue.regions || []).map((region) => ({ ...region, page: issue.pages[0] }));
	if (stays) return;
	if (isAway && (await router.replace({ query: { ...route.query, page } }))) return;
	if (!issue.first_page || !turns) return;
	await nextTick();
	showPdfPage(issue.first_page);
}

function selectPageSpot(pageNo) {
	const issue =
		issues.value.find((found) => found.target.page_no === pageNo && !found.target.page_end) ||
		issues.value.find((found) => found.pages.includes(pageNo));
	if (issue) selectSpot(issue.id);
}

// The open spot's page shows where the spot is, not where the page starts.
function onSourcePage(page) {
	if (route.query.pdf && !followsWiki) return;
	const spot = spotId.value && issues.value.find((found) => found.id === spotId.value);
	const pageNo =
		spot?.first_page && spot.target.wiki_document === page.name
			? spot.first_page
			: page.page_start;
	// On a narrow screen nobody sees where the PDF was, so a page without a source opens it at page 1.
	if (pageNo || isNarrow.value) showPdfPage(pageNo || 1);
}

watch(
	() => route.query.pdf,
	(pageNo) => {
		if (!pageNo) {
			followsWiki = false;
			return;
		}
		if (!isNarrow.value) split.setPdfOpen(true);
		if (Number(pageNo) !== pdfPage.value) showPdfPage(Number(pageNo));
	},
	{ immediate: true }
);
watch(isNarrow, (narrow) => {
	if (!narrow && route.query.pdf) split.setPdfOpen(true);
});

// A closed sheet stays mounted, so going back and forth to compare does not load the PDF again.
const keepPdf = ref(false);
watch(
	[showPdf, isNarrow],
	([shown, narrow]) => (keepPdf.value = shown || (narrow && keepPdf.value)),
	{ immediate: true }
);

let openedFrom = null;
watch(sheetOpen, async (open) => {
	if (open) openedFrom = document.activeElement;
	await nextTick();
	const target = open ? pdfPane.value?.$el : openedFrom;
	target?.focus({ preventScroll: true });
});

function openPdf() {
	if (!isNarrow.value) return split.setPdfOpen(true);
	followsWiki = true;
	sheet.open();
}

function closePdf() {
	if (!isNarrow.value) split.setPdfOpen(false);
	if (route.query.pdf) sheet.close();
}

// A button that turns disabled or goes away drops the focus to the body, outside the sheet.
useEventListener(window, "keydown", (event) => {
	if (event.key !== "Escape" || !sheetOpen.value) return;
	const inSheet = pdfPane.value?.$el.contains(event.target);
	if (inSheet || event.target === document.body) closePdf();
});

function showPdfPage(pageNo) {
	pdfPage.value = pageNo;
	pdfPane.value?.show(pageNo);
}

const workspace = ref(null);
const wikiPane = ref(null);
// The browser does not scroll the text cursor out from behind the tray.
const hidesTray = computed(() => Boolean(wikiPane.value?.isEditing));
const stage = ref(null);
const trayBox = ref(null);
const trayDrag = useDragOffset(trayBox, stage, "wikify.workspace.tray", isNarrow);
const { offset: trayOffset, dragging: trayDragging, docking: trayDocking } = trayDrag;
const trayHeight = ref(0);
const TRAY_GAP = 24;
const traySpace = computed(
	() => trayHeight.value && trayHeight.value + (isNarrow.value ? TRAY_GAP : 2 * TRAY_GAP)
);
const trayObserver = new ResizeObserver(([entry]) => {
	trayHeight.value = entry.contentRect.height;
});
watch(trayBox, (box, before) => {
	if (before) trayObserver.unobserve(before);
	if (box) trayObserver.observe(box);
	else trayHeight.value = 0;
});
onBeforeUnmount(() => {
	trayObserver.disconnect();
	clearTimeout(hoverTimer);
});

defineExpose({
	reload: () => wikiPane.value?.reload(),
	isEditing: computed(() => Boolean(wikiPane.value?.isEditing)),
	// Resolves to false when the user stays with text that is not saved.
	leaveEditor: async () => (await wikiPane.value?.leaveEditor()) ?? true,
});
</script>

<template>
	<div ref="workspace" class="relative flex min-h-0 flex-1">
		<div
			ref="stage"
			class="relative min-h-0 min-w-0"
			:class="sideBySide ? 'shrink-0' : 'flex-1'"
			:style="sideBySide ? { width: `${wikiWidth}%` } : undefined"
			:inert="sheetOpen"
		>
			<ProcessingState
				v-if="status === 'Processing' || status === 'Failed'"
				class="h-full overflow-y-auto"
				:imp="imp"
				:work="work"
				@show-raw="emit('show-raw')"
			/>
			<WikiPane
				v-else
				ref="wikiPane"
				:wiki-space="imp?.wiki_space"
				:pending="!imp"
				:title="imp?.import_title"
				:issues="marked"
				:pdf-open="showPdf"
				:has-pdf="hasPdf"
				:preview="preview"
				:peek="peekPage"
				:bottom-space="traySpace"
				:editable="inReview && review.data?.read_only === false"
				@show-pdf="openPdf"
				@source-page="onSourcePage"
				@changed="emit('changed')"
			/>
			<div
				v-if="showTray"
				v-show="!hidesTray"
				class="pointer-events-none absolute inset-x-0 flex justify-center"
				:class="isNarrow ? 'bottom-0' : 'bottom-6 px-4'"
			>
				<div
					ref="trayBox"
					class="pointer-events-auto max-w-full"
					:class="{
						'w-full': isNarrow,
						'select-none [&_*]:!cursor-grabbing': trayDragging,
						'transition-transform duration-200 ease-out-strong motion-reduce:transition-none':
							trayDocking,
					}"
					:style="
						isNarrow
							? undefined
							: { transform: `translate(${trayOffset.x}px, ${trayOffset.y}px)` }
					"
					@pointerdown="trayDrag.onPointerDown"
					@pointermove="trayDrag.onPointerMove"
					@pointerup="trayDrag.onPointerUp"
					@pointercancel="trayDrag.onPointerUp"
					@dblclick="trayDrag.onDoubleClick"
				>
					<ReviewTray
						:import-name="importName"
						:review="review.data"
						:issues="issues"
						:selected-id="spotId"
						:docked="isNarrow"
						@select="selectSpot"
						@clear="clearSpot"
						@changed="emit('changed')"
						@loaded="onSpotLoaded"
						@hover="hoverSpot"
						@choose="chosenFix = $event"
						@move="trayDrag.moveBy"
						@dock="trayDrag.dock"
					/>
				</div>
			</div>
		</div>
		<template v-if="keepPdf">
			<div
				v-if="sideBySide"
				class="w-[5px] shrink-0 cursor-col-resize border-x border-outline-gray-1 bg-surface-base hover:bg-surface-gray-3 focus-visible:bg-surface-gray-4 focus-visible:outline-none"
				role="separator"
				tabindex="0"
				aria-label="Resize wiki and PDF"
				aria-orientation="vertical"
				:aria-valuenow="wikiWidth"
				:aria-valuemin="split.minWidth"
				:aria-valuemax="split.maxWidth"
				@pointerdown="split.startDrag($event, workspace)"
				@keydown="split.onKeydown"
				@dblclick="split.reset"
			/>
			<PdfPane
				v-show="showPdf"
				ref="pdfPane"
				v-model:page="pdfPage"
				:class="isNarrow ? 'absolute inset-0 z-20 focus:outline-none' : 'flex-1'"
				:tabindex="isNarrow ? -1 : undefined"
				:sheet="isNarrow"
				:source-document="imp?.source_document"
				:pdf="imp?.pdf"
				:flagged="flagged"
				:regions="regions"
				@collapse="closePdf"
				@flag="selectPageSpot"
				@pointerdown="followsWiki = false"
				@keydown="followsWiki = false"
				@wheel.passive="followsWiki = false"
			/>
		</template>
	</div>
</template>
