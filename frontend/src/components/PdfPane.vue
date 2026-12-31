<script setup>
import { computed, ref, toRef } from "vue";
import { Button, Skeleton, useList } from "frappe-ui";
import PdfPage from "@/components/pdf/PdfPage.vue";
import PdfPageJump from "@/components/pdf/PdfPageJump.vue";
import { usePdfScroll } from "@/composables/usePdfScroll";
import { ZOOM_LEVELS } from "@/utils/pdfLayout";

const props = defineProps({
	sourceDocument: { type: String, default: null },
	pdf: { type: String, default: null },
	// Page number to "blocks" or "review", from flaggedPages().
	flagged: { type: Map, default: () => new Map() },
	// Boxes to outline, as { page, label, box: [x0, y0, x1, y1] } in fractions of the page.
	regions: { type: Array, default: () => [] },
	// The pane covers the wiki instead of sitting beside it.
	sheet: { type: Boolean, default: false },
});
const emit = defineEmits(["collapse", "flag"]);
const current = defineModel("page", { type: Number, default: 1 });

const rows = useList({
	doctype: "Source Page",
	fields: ["name", "source_document", "page_no", "image", "image_width", "image_height"],
	filters: computed(() => ({ source_document: props.sourceDocument || "__none__" })),
	orderBy: "page_no asc",
	limit: 5000,
	auto: true,
});
const pages = computed(() => rows.data || []);
const count = computed(() => pages.value.length);

const scroller = ref(null);
const {
	layout,
	shown,
	rushing,
	zoom,
	turnTo,
	step,
	zoomBy,
	fitWidth,
	setRatio,
	onScroll,
	onUserScroll,
} = usePdfScroll({ scroller, pages, current, regions: toRef(props, "regions") });

const announced = ref("");
function turnBy(delta) {
	announced.value = `Page ${step(delta)} of ${count.value}`;
}

const showText = ref(false);
// Text already read, by page number. A page itself goes away when it scrolls out of view.
const texts = ref(new Map());
function toggleText() {
	// A page can be read again while its text is hidden.
	if (!showText.value) texts.value = new Map();
	showText.value = !showText.value;
}

function regionsOn(pageNo) {
	return props.regions.filter((region) => region.page === pageNo);
}

defineExpose({
	// Turns to a page, even when it is already the current page.
	show: turnTo,
	reload: () => rows.reload(),
});
</script>

<template>
	<section
		aria-label="Source PDF"
		class="flex h-full min-h-0 min-w-0 flex-col bg-surface-gray-1"
	>
		<div
			class="flex h-10 shrink-0 items-center justify-between gap-2 border-b border-outline-gray-1 px-3 touch:h-12"
		>
			<a
				v-if="pdf"
				:href="pdf"
				target="_blank"
				class="flex min-w-0 items-center gap-1 text-sm text-ink-gray-6 hover:text-ink-gray-8 hover:underline touch:py-3"
			>
				<span class="truncate"><span class="max-sm:hidden">Source </span>PDF</span>
				<span class="lucide-arrow-up-right size-3.5 shrink-0" aria-hidden="true" />
				<span class="sr-only">(opens in a new tab)</span>
			</a>
			<span v-else class="text-sm text-ink-gray-6"
				><span class="max-sm:hidden">Source </span>PDF</span
			>
			<span class="sr-only" role="status">{{ announced }}</span>
			<div class="flex shrink-0 items-center gap-1">
				<template v-if="count">
					<Button
						variant="ghost"
						size="sm"
						class="touch:size-10"
						icon="lucide-chevron-up"
						label="Previous page"
						:disabled="current <= 1"
						@click="turnBy(-1)"
					/>
					<PdfPageJump :current="current" :count="count" @jump="turnTo" />
					<Button
						variant="ghost"
						size="sm"
						class="touch:size-10"
						icon="lucide-chevron-down"
						label="Next page"
						:disabled="current >= count"
						@click="turnBy(1)"
					/>
				</template>
				<Button
					v-if="sheet"
					variant="ghost"
					size="sm"
					class="touch:h-10"
					icon-left="lucide-book-open"
					aria-label="Show wiki"
					@click="emit('collapse')"
				>
					<span class="max-sm:hidden">Show wiki</span>
					<span class="sm:hidden">Wiki</span>
				</Button>
				<Button
					v-else
					variant="ghost"
					size="sm"
					class="touch:size-10"
					icon="lucide-panel-right-close"
					label="Hide PDF"
					@click="emit('collapse')"
				/>
			</div>
		</div>
		<div class="relative min-h-0 flex-1">
			<!-- The scrollbar always has its room, or a page that just fits would switch it on and off. -->
			<div
				ref="scroller"
				class="h-full overflow-x-auto overflow-y-scroll [container-type:size] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-outline-gray-4"
				role="group"
				aria-label="PDF pages"
				tabindex="0"
				@scroll.passive="onScroll"
				@wheel.passive="onUserScroll"
				@touchmove.passive="onUserScroll"
				@pointerdown="onUserScroll"
				@keydown="onUserScroll"
			>
				<div v-if="count" class="mx-auto w-fit px-4">
					<div
						class="relative"
						:style="{ width: `${layout.width}px`, height: `${layout.height}px` }"
					>
						<PdfPage
							v-for="{ page, pageNo, top, height } in shown"
							:key="page.name"
							class="absolute inset-x-0"
							:style="{ top: `${top}px`, height: `${height}px` }"
							:page="page"
							:count="count"
							:flag="flagged.get(pageNo)"
							:regions="regionsOn(pageNo)"
							:show-text="showText"
							:wait="rushing"
							:text="texts.get(pageNo)"
							@flag="emit('flag', $event)"
							@read="texts.set(pageNo, $event)"
							@ratio="setRatio(pageNo, $event)"
						/>
					</div>
				</div>
				<div v-else-if="rows.loading || !sourceDocument" class="p-4" aria-busy="true">
					<Skeleton class="aspect-[1/1.414] w-full rounded-1" />
				</div>
				<div
					v-else-if="rows.error"
					role="alert"
					class="flex flex-col items-center gap-3 px-4 py-10 text-center"
				>
					<p class="text-sm text-ink-gray-6">Could not load the PDF pages.</p>
					<Button
						class="touch:h-10"
						size="sm"
						label="Try again"
						icon-left="lucide-rotate-cw"
						@click="rows.reload()"
					/>
				</div>
				<p v-else class="py-10 text-center text-sm text-ink-gray-5">No pages yet.</p>
			</div>
			<div
				v-if="count"
				class="pointer-events-none absolute inset-x-0 bottom-4 flex justify-center px-3"
			>
				<div
					role="group"
					aria-label="PDF view"
					class="pointer-events-auto flex items-center gap-0.5 rounded-5 border border-outline-gray-2 bg-surface-elevation-2 p-0.5 shadow-md"
				>
					<Button
						variant="ghost"
						size="sm"
						class="touch:size-10"
						icon="lucide-minus"
						label="Zoom out"
						:disabled="zoom <= ZOOM_LEVELS[0]"
						@click="zoomBy(-1)"
					/>
					<Button
						variant="ghost"
						size="sm"
						class="w-20 tabular-nums touch:h-10"
						:label="zoom === 1 ? 'Fit width' : `${zoom * 100}%`"
						:tooltip="zoom === 1 ? undefined : 'Fit width'"
						:aria-label="zoom === 1 ? 'Fit width' : `Fit width, now ${zoom * 100}%`"
						@click="fitWidth"
					/>
					<Button
						variant="ghost"
						size="sm"
						class="touch:size-10"
						icon="lucide-plus"
						label="Zoom in"
						:disabled="zoom >= ZOOM_LEVELS.at(-1)"
						@click="zoomBy(1)"
					/>
					<span class="mx-0.5 h-4 w-px bg-surface-gray-3" aria-hidden="true" />
					<Button
						:variant="showText ? 'subtle' : 'ghost'"
						size="sm"
						class="touch:size-10"
						icon="lucide-type"
						label="Show page text"
						tooltip="Show page text"
						:aria-pressed="showText"
						@click="toggleText"
					/>
				</div>
			</div>
		</div>
	</section>
</template>
