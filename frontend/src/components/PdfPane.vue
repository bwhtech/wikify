<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import { Badge, Button, TextInput, useList } from "frappe-ui";
import { usePreferredReducedMotion, useResizeObserver } from "@vueuse/core";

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

const A4_RATIO = "210 / 297";
const FLAG = {
	blocks: { label: "Blocks publishing", theme: "red", ring: "ring-outline-red-3" },
	review: { label: "Needs review", theme: "amber", ring: "ring-outline-amber-3" },
};

const pages = useList({
	doctype: "Source Page",
	fields: ["name", "page_no", "image"],
	filters: computed(() => ({ source_document: props.sourceDocument || "__none__" })),
	orderBy: "page_no asc",
	limit: 5000,
	auto: true,
});
const count = computed(() => pages.data?.length || 0);
// Placeholders take the first page's shape, so lazy images do not shift a jump.
const pageRatio = ref(null);
const shownPages = computed(() => (pageRatio.value ? pages.data || [] : []));

const reducedMotion = usePreferredReducedMotion();
const scroller = ref(null);
const visible = new Map();
let shown = current.value;
let observer = null;

watch(
	() => pages.data,
	async (rows) => {
		const first = rows?.find((row) => row.image);
		pageRatio.value = first ? await imageRatio(first.image) : A4_RATIO;
		await nextTick();
		observePages();
		scrollTo(current.value);
	},
	{ immediate: true }
);

watch(current, (pageNo) => {
	if (pageNo !== shown) scrollTo(pageNo);
});

onBeforeUnmount(() => observer?.disconnect());

defineExpose({ show });

// Scrolls to the page top even when it is already the current page.
function show(pageNo) {
	current.value = pageNo;
	scrollTo(pageNo);
}

function observePages() {
	observer?.disconnect();
	visible.clear();
	observer = new IntersectionObserver(onIntersect, {
		root: scroller.value,
		threshold: [0, 0.25, 0.5, 0.75, 1],
	});
	scroller.value?.querySelectorAll("[data-page]").forEach((el) => observer.observe(el));
}

function onIntersect(entries) {
	for (const entry of entries) {
		visible.set(Number(entry.target.dataset.page), entry.intersectionRect.height);
	}
	let best = shown;
	let bestHeight = 0;
	for (const [pageNo, height] of visible) {
		if (height > bestHeight) [best, bestHeight] = [pageNo, height];
	}
	if (bestHeight && best !== shown) {
		shown = best;
		current.value = best;
	}
}

// Pages scale with the pane, so the same scroll offset is another page once its width changes.
let place = null;
let paneWidth = 0;

function rememberPlace() {
	const page = pageElement(shown);
	// A resize not handled yet: the pages have their new size but the offset is still the old one.
	const resizing = scroller.value.clientWidth !== paneWidth;
	if (page && paneWidth && !resizing)
		place = { page, share: scrolledPast(page) / page.offsetHeight };
}

useResizeObserver(scroller, () => {
	const resized = scroller.value.clientWidth !== paneWidth;
	paneWidth = scroller.value.clientWidth;
	if (!resized || !paneWidth) return;
	if (!place) return scrollTo(shown);
	if (!place.page.isConnected) return;
	scroller.value.scrollTop += place.share * place.page.offsetHeight - scrolledPast(place.page);
});

function scrolledPast(page) {
	return scroller.value.getBoundingClientRect().top - page.getBoundingClientRect().top;
}

function pageElement(pageNo) {
	return scroller.value?.querySelector(`[data-page="${pageNo}"]`);
}

function scrollTo(pageNo, behavior = "auto") {
	const target = pageElement(pageNo);
	if (!target) return;
	shown = pageNo;
	if (!scroller.value.clientWidth) {
		// A hidden pane cannot scroll, so it turns to the page when it shows again.
		place = null;
		return;
	}
	target.scrollIntoView({ behavior, block: "start" });
	// A page as wide as the sheet can be taller than the screen, with the spot below the fold.
	if (props.sheet && behavior === "auto")
		target.querySelector(".region")?.scrollIntoView({ block: "nearest" });
}

function step(delta) {
	const pageNo = Math.min(Math.max(current.value + delta, 1), count.value || 1);
	current.value = pageNo;
	scrollTo(pageNo, reducedMotion.value === "reduce" ? "auto" : "smooth");
}

const jumping = ref(false);
const jumpTo = ref("");
const jumpBox = ref(null);

async function startJump() {
	jumpTo.value = String(current.value);
	jumping.value = true;
	await nextTick();
	jumpBox.value?.querySelector("input")?.select();
}

function jump() {
	const pageNo = Number(jumpTo.value);
	if (pageNo >= 1 && pageNo <= count.value) current.value = pageNo;
	jumping.value = false;
}

function imageRatio(src) {
	const probe = new Image();
	probe.src = src;
	return probe
		.decode()
		.then(() => `${probe.naturalWidth} / ${probe.naturalHeight}`)
		.catch(() => A4_RATIO);
}

function regionsOn(pageNo) {
	return props.regions.filter((region) => region.page === pageNo);
}

function regionStyle({ box: [x0, y0, x1, y1] }) {
	const percent = (value) => `${value * 100}%`;
	return {
		left: percent(x0),
		top: percent(y0),
		width: percent(x1 - x0),
		height: percent(y1 - y0),
	};
}
</script>

<template>
	<section
		aria-label="Source PDF"
		class="flex h-full min-h-0 min-w-0 flex-col bg-surface-gray-1"
	>
		<div
			class="flex h-10 shrink-0 items-center justify-between gap-2 border-b border-outline-gray-1 px-3"
		>
			<a
				v-if="pdf"
				:href="pdf"
				target="_blank"
				class="flex min-w-0 items-center gap-1 text-sm text-ink-gray-6 hover:text-ink-gray-8 hover:underline"
			>
				<span class="truncate">Source PDF</span>
				<span class="lucide-arrow-up-right size-3.5 shrink-0" aria-hidden="true" />
				<span class="sr-only">(opens in a new tab)</span>
			</a>
			<span v-else class="text-sm text-ink-gray-6">Source PDF</span>
			<div class="flex shrink-0 items-center gap-1">
				<template v-if="count">
					<Button
						variant="ghost"
						size="sm"
						icon="lucide-chevron-up"
						label="Previous page"
						:disabled="current <= 1"
						@click="step(-1)"
					/>
					<div v-if="jumping" ref="jumpBox" class="w-16">
						<TextInput
							v-model="jumpTo"
							type="number"
							size="sm"
							:min="1"
							:max="count"
							aria-label="Go to page"
							@keydown.enter="jump"
							@keydown.esc.stop="jumping = false"
							@blur="jumping = false"
						/>
					</div>
					<Button
						v-else
						variant="ghost"
						size="sm"
						class="min-w-16 tabular-nums"
						:label="`${current} of ${count}`"
						@click="startJump"
					/>
					<Button
						variant="ghost"
						size="sm"
						icon="lucide-chevron-down"
						label="Next page"
						:disabled="current >= count"
						@click="step(1)"
					/>
				</template>
				<Button
					v-if="sheet"
					variant="ghost"
					size="sm"
					icon-left="lucide-book-open"
					label="Show wiki"
					@click="emit('collapse')"
				/>
				<Button
					v-else
					variant="ghost"
					size="sm"
					icon="lucide-panel-right-close"
					label="Hide PDF"
					@click="emit('collapse')"
				/>
			</div>
		</div>
		<div
			ref="scroller"
			class="min-h-0 flex-1 space-y-4 overflow-y-auto p-4"
			:style="{ '--page-ratio': pageRatio }"
			@scroll.passive="rememberPlace"
		>
			<div
				v-for="page in shownPages"
				:key="page.page_no"
				:data-page="page.page_no"
				class="relative mx-auto max-w-[48rem] scroll-mt-4 rounded-sm bg-surface-white shadow-sm"
				:class="
					flagged.has(page.page_no)
						? ['ring-2', FLAG[flagged.get(page.page_no)].ring]
						: 'ring-1 ring-outline-gray-2'
				"
			>
				<img
					v-if="page.image"
					:src="page.image"
					:alt="`PDF page ${page.page_no}`"
					loading="lazy"
					decoding="async"
					class="block h-auto w-full rounded-sm [aspect-ratio:auto_var(--page-ratio)]"
				/>
				<div
					v-else
					class="flex items-center justify-center bg-surface-gray-2 text-sm text-ink-gray-5 [aspect-ratio:var(--page-ratio)]"
				>
					No image for page {{ page.page_no }}
				</div>
				<button
					v-if="flagged.has(page.page_no)"
					class="absolute -top-2.5 right-3 rounded"
					:aria-label="`Review page ${page.page_no}`"
					@click="emit('flag', page.page_no)"
				>
					<Badge
						variant="subtle"
						:label="FLAG[flagged.get(page.page_no)].label"
						:theme="FLAG[flagged.get(page.page_no)].theme"
					/>
				</button>
				<div
					v-for="region in regionsOn(page.page_no)"
					:key="region.box.join()"
					class="region pointer-events-none scroll-my-4 absolute rounded-sm border-2 border-outline-amber-3 bg-surface-amber-2/20"
					:style="regionStyle(region)"
					:title="region.label"
				/>
			</div>
			<p v-if="!pages.loading && !count" class="py-10 text-center text-sm text-ink-gray-5">
				No pages yet.
			</p>
		</div>
	</section>
</template>

<style scoped>
@keyframes region-in {
	from {
		opacity: 0;
	}
}
.region {
	animation: region-in 150ms ease-out;
}
</style>
