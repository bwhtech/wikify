<script setup>
import { computed, ref, watch } from "vue";
import { Badge, Button, LoadingIndicator, useCall } from "frappe-ui";
import { sanitizeHtml } from "@/utils/sanitizeHtml";

const props = defineProps({
	// A Source Page row.
	page: { type: Object, required: true },
	count: { type: Number, required: true },
	// "blocks", "review" or nothing.
	flag: { type: String, default: null },
	regions: { type: Array, default: () => [] },
	showText: { type: Boolean, default: false },
	// Loading waits while the user scrolls fast past the page.
	wait: { type: Boolean, default: false },
	// The text of the page as HTML, once a "read" event has given it.
	text: { type: String, default: null },
});
const emit = defineEmits(["flag", "ratio", "read"]);

const FLAG = {
	blocks: { label: "Blocks publishing", theme: "red", ring: "ring-outline-red-3" },
	review: { label: "Needs review", theme: "amber", ring: "ring-outline-amber-3" },
};
const flagged = computed(() => FLAG[props.flag]);

const started = ref(!props.wait);
watch(
	() => props.wait,
	(wait) => (started.value ||= !wait)
);

const imageFailed = ref(false);
function onImageLoad({ target }) {
	if (!props.page.image_width) emit("ratio", target.naturalHeight / target.naturalWidth);
}

const reading = useCall({
	url: "/api/v2/method/wikify.api.wiki.get_source_page_text",
	method: "GET",
	params: () => ({ source_document: props.page.source_document, page_no: props.page.page_no }),
	immediate: false,
});
const html = computed(() => sanitizeHtml(props.text));
const isRead = computed(() => props.text != null);
watch(
	() => props.showText && started.value && !isRead.value,
	(needed) => needed && readText(),
	{
		immediate: true,
	}
);

async function readText() {
	const result = await reading.reload();
	if (!reading.error) emit("read", result || "");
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
	<div
		role="group"
		:aria-label="`Page ${page.page_no} of ${count}`"
		:data-page="page.page_no"
		class="rounded-1 bg-surface-base shadow-sm"
		:class="flagged ? ['ring-2', flagged.ring] : 'ring-1 ring-outline-gray-2'"
	>
		<!-- Sticks to the visible part of a page that is taller or wider than the pane. -->
		<div
			v-if="showText"
			class="sticky left-0 top-0 h-full max-h-[100cqh] max-w-[100cqw] overflow-auto rounded-1 bg-surface-base p-4 pb-16 pt-6 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-outline-gray-4"
			tabindex="0"
			role="group"
			:aria-label="`Text of page ${page.page_no}`"
		>
			<div
				v-if="html"
				class="prose prose-sm max-w-none select-text break-words dark:prose-invert"
				v-html="html"
			/>
			<p v-else-if="isRead" class="text-sm text-ink-gray-6">
				No text was read from this page.
			</p>
			<div
				v-else-if="reading.error"
				class="flex flex-col items-center gap-2 py-6 text-center"
			>
				<p class="text-sm text-ink-gray-6">
					Could not load the text of page {{ page.page_no }}.
				</p>
				<Button
					size="sm"
					class="touch:h-10"
					label="Try again"
					icon-left="lucide-rotate-cw"
					@click="readText"
				/>
			</div>
			<div v-else class="flex justify-center py-6">
				<LoadingIndicator class="size-4 text-ink-gray-5" />
			</div>
		</div>
		<template v-else>
			<div
				v-if="!page.image || imageFailed"
				class="flex h-full flex-col items-center justify-center gap-2 rounded-1 bg-surface-gray-2 text-center text-sm text-ink-gray-6"
			>
				<template v-if="imageFailed">
					<p>Could not load page {{ page.page_no }}.</p>
					<Button
						variant="outline"
						size="sm"
						class="touch:h-10"
						label="Try again"
						icon-left="lucide-rotate-cw"
						@click="imageFailed = false"
					/>
				</template>
				<p v-else>No image for page {{ page.page_no }}</p>
			</div>
			<img
				v-else-if="started"
				:src="page.image"
				:alt="`PDF page ${page.page_no}`"
				decoding="async"
				class="block size-full rounded-1"
				@load="onImageLoad"
				@error="imageFailed = true"
			/>
			<div
				v-for="region in regions"
				:key="region.box.join()"
				class="region pointer-events-none absolute rounded-1 border-2 border-outline-amber-3 bg-surface-amber-2/20"
				:style="regionStyle(region)"
			>
				<span
					class="absolute -left-0.5 rounded-1 bg-surface-amber-2 px-1.5 py-0.5 text-xs-medium text-ink-amber-8"
					:class="region.box[1] > 0.04 ? 'bottom-full' : 'top-0'"
					>{{ region.label }}</span
				>
			</div>
		</template>
		<button
			v-if="flagged"
			class="absolute -top-2.5 right-3 rounded-4 after:absolute after:-inset-2"
			:aria-label="`Review page ${page.page_no}`"
			@click="emit('flag', page.page_no)"
		>
			<Badge variant="subtle" :label="flagged.label" :theme="flagged.theme" />
		</button>
	</div>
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
