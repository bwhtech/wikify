<script setup>
import { computed, nextTick, ref, watch } from "vue";
import { Button, useList } from "frappe-ui";

const props = defineProps({
	sourceDocument: { type: String, default: null },
	pdf: { type: String, default: null },
	// Pages the open spot covers; they get a dot in the strip.
	marked: { type: Array, default: () => [] },
	// Boxes to outline, as { page, label, box: [x0, y0, x1, y1] } in fractions of the page.
	regions: { type: Array, default: () => [] },
});
const current = defineModel("page", { type: Number, default: 1 });

const pages = useList({
	doctype: "Source Page",
	fields: ["name", "page_no", "image"],
	filters: computed(() => ({ source_document: props.sourceDocument || "__none__" })),
	orderBy: "page_no asc",
	limit: 5000,
	auto: true,
});
const count = computed(() => pages.data?.length || 0);
const page = computed(() => pages.data?.find((p) => p.page_no === current.value));
const markedSet = computed(() => new Set(props.marked));
const shownRegions = computed(() => props.regions.filter((r) => r.page === current.value));

function regionStyle({ box: [x0, y0, x1, y1] }) {
	const percent = (value) => `${value * 100}%`;
	return {
		left: percent(x0),
		top: percent(y0),
		width: percent(x1 - x0),
		height: percent(y1 - y0),
	};
}

function go(pageNo) {
	current.value = Math.min(Math.max(pageNo, 1), count.value || 1);
}

const strip = ref(null);
watch(current, async (pageNo) => {
	await nextTick();
	strip.value
		?.querySelector(`[data-page="${pageNo}"]`)
		?.scrollIntoView({ block: "nearest", inline: "center" });
});
</script>

<template>
	<section class="flex h-full min-h-0 flex-col bg-surface-gray-1">
		<div
			class="flex h-10 shrink-0 items-center justify-between gap-2 border-b border-outline-gray-1 px-3"
		>
			<a
				v-if="pdf"
				:href="pdf"
				target="_blank"
				class="truncate text-sm text-ink-gray-6 hover:text-ink-gray-8 hover:underline"
				>Source PDF</a
			>
			<span v-else class="text-sm text-ink-gray-6">Source PDF</span>
			<div class="flex items-center gap-1">
				<Button
					variant="ghost"
					size="sm"
					icon="lucide-chevron-left"
					label="Previous page"
					:disabled="current <= 1"
					@click="go(current - 1)"
				/>
				<span class="min-w-16 text-center text-sm tabular-nums text-ink-gray-7"
					>{{ current }} of {{ count }}</span
				>
				<Button
					variant="ghost"
					size="sm"
					icon="lucide-chevron-right"
					label="Next page"
					:disabled="current >= count"
					@click="go(current + 1)"
				/>
			</div>
		</div>
		<div class="min-h-0 flex-1 overflow-auto p-4">
			<div v-if="page?.image" class="relative">
				<img
					:key="page.image"
					:src="page.image"
					:alt="`PDF page ${page.page_no}`"
					class="mx-auto w-full rounded-sm border border-outline-gray-2 bg-surface-white shadow-sm"
				/>
				<div
					v-for="(region, index) in shownRegions"
					:key="index"
					class="pointer-events-none absolute rounded-sm border-2 border-outline-amber-3 bg-surface-amber-2/20"
					:style="regionStyle(region)"
					:title="region.label"
				/>
			</div>
			<p v-else-if="!pages.loading" class="py-10 text-center text-sm text-ink-gray-5">
				No image for this page.
			</p>
		</div>
		<div
			ref="strip"
			class="flex shrink-0 gap-1 overflow-x-auto border-t border-outline-gray-1 px-3 py-2"
		>
			<button
				v-for="p in pages.data || []"
				:key="p.page_no"
				:data-page="p.page_no"
				class="flex h-7 min-w-7 shrink-0 items-center justify-center gap-0.5 rounded px-1.5 text-xs tabular-nums"
				:class="
					p.page_no === current
						? 'bg-surface-gray-4 text-ink-gray-9'
						: 'text-ink-gray-6 hover:bg-surface-gray-2'
				"
				:aria-label="`Page ${p.page_no}`"
				:aria-current="p.page_no === current ? 'page' : undefined"
				@click="current = p.page_no"
			>
				{{ p.page_no }}
				<span
					v-if="markedSet.has(p.page_no)"
					class="size-1.5 rounded-full bg-surface-amber-7"
					aria-hidden="true"
				/>
			</button>
		</div>
	</section>
</template>
