<script setup>
import { computed, ref } from "vue";
import PdfPane from "@/components/PdfPane.vue";
import WikiPane from "@/components/workspace/WikiPane.vue";
import { flaggedPages } from "@/components/review/meta";
import { useIsNarrow } from "@/composables/useMediaQuery";
import { usePaneSplit } from "@/composables/usePaneSplit";

const props = defineProps({
	imp: { type: Object, default: null },
	// Open review spots.
	issues: { type: Array, default: () => [] },
});

const isNarrow = useIsNarrow();
const split = usePaneSplit();
const { wikiWidth, pdfOpen } = split;
const showPdf = computed(() => pdfOpen.value && !isNarrow.value && props.imp?.source_document);
const flagged = computed(() => flaggedPages(props.issues));
const pdfPage = ref(1);

const workspace = ref(null);
const wikiPane = ref(null);

defineExpose({ reload: () => wikiPane.value?.reload() });
</script>

<template>
	<div ref="workspace" class="flex h-[calc(100dvh-9.5rem)] min-h-0 sm:h-[calc(100vh-7rem)]">
		<div
			class="min-h-0 min-w-0"
			:class="showPdf ? 'shrink-0' : 'flex-1'"
			:style="showPdf ? { width: `${wikiWidth}%` } : undefined"
		>
			<WikiPane
				ref="wikiPane"
				:wiki-space="imp?.wiki_space"
				:status="imp?.status"
				:issues="issues"
				:pdf-open="Boolean(showPdf)"
				@show-pdf="split.setPdfOpen(true)"
				@source-page="pdfPage = $event"
			/>
		</div>
		<template v-if="showPdf">
			<div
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
				v-model:page="pdfPage"
				class="flex-1"
				collapsible
				:source-document="imp.source_document"
				:pdf="imp.pdf"
				:flagged="flagged"
				@collapse="split.setPdfOpen(false)"
			/>
		</template>
	</div>
</template>
