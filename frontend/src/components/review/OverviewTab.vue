<script setup>
import { computed, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { Alert, Button, LoadingIndicator, Progress } from "frappe-ui";
import PdfPane from "@/components/PdfPane.vue";
import ReviewDashboard from "@/components/review/ReviewDashboard.vue";
import ReviewItem from "@/components/review/ReviewItem.vue";
import { sortIssues } from "@/components/review/meta";
import { useIsNarrow } from "@/composables/useMediaQuery";

const props = defineProps({
	importName: { type: String, required: true },
	imp: { type: Object, default: null },
	review: { type: Object, required: true },
});
const route = useRoute();
const router = useRouter();

const status = computed(() => props.imp?.status);
const issues = computed(() => sortIssues(props.review.data?.issues || []));
const spotId = computed(() => route.query.spot || null);

const STEPS = [
	{ label: "Parsing", match: /^(Queued|Parsing|Removing)/ },
	{ label: "Improving pages", match: /^Improv/ },
	{ label: "Sorting sections", match: /^(Building section|Classif)/ },
	{ label: "Building wiki", match: /^(Building wiki|Preparing wiki|Resolving)/ },
];
const currentStep = computed(() =>
	Math.max(
		0,
		STEPS.findIndex((s) => s.match.test(props.imp?.stage_label || ""))
	)
);

const pdfPage = ref(1);
const markedPages = ref([]);
const regions = ref([]);
const isNarrow = useIsNarrow();
const pdfOpen = ref(false);

function openSpot(id) {
	router.push({ query: { ...route.query, spot: id } });
}

function closeSpot() {
	const query = { ...route.query };
	delete query.spot;
	router.push({ query });
	markedPages.value = [];
	regions.value = [];
}

function showPages(pages, found = []) {
	markedPages.value = pages;
	regions.value = found.map((region) => ({ ...region, page: pages[0] }));
	if (pages.length) pdfPage.value = pages[0];
}

function previewIssue(issue) {
	if (issue.pages.length) pdfPage.value = issue.pages[0];
}
</script>

<template>
	<div class="flex h-[calc(100dvh-9.5rem)] min-h-0 flex-col sm:h-[calc(100vh-7rem)] lg:flex-row">
		<div class="flex min-h-0 min-w-0 flex-1 flex-col overflow-y-auto">
			<div
				v-if="status === 'Processing'"
				class="mx-auto w-full max-w-[44rem] px-5 pt-6 pb-10"
			>
				<div class="space-y-4 rounded-md border border-outline-gray-1 p-5">
					<div class="flex items-center gap-2">
						<LoadingIndicator class="size-4 text-ink-gray-6" />
						<p class="text-base font-medium text-ink-gray-8">
							Building the wiki draft
						</p>
					</div>
					<ol class="space-y-3">
						<li
							v-for="(step, index) in STEPS"
							:key="step.label"
							class="flex items-center gap-3"
						>
							<span
								v-if="index < currentStep"
								class="lucide-circle-check size-4 shrink-0 text-ink-green-5"
								aria-hidden="true"
							/>
							<LoadingIndicator
								v-else-if="index === currentStep"
								class="size-4 shrink-0 text-ink-gray-6"
							/>
							<span
								v-else
								class="lucide-circle size-4 shrink-0 text-ink-gray-4"
								aria-hidden="true"
							/>
							<span
								class="flex-1 text-base"
								:class="
									index > currentStep ? 'text-ink-gray-5' : 'text-ink-gray-8'
								"
								>{{ step.label }}</span
							>
							<span
								v-if="index === currentStep"
								class="truncate text-sm tabular-nums text-ink-gray-5"
								>{{ imp.stage_label }}</span
							>
						</li>
					</ol>
					<Progress :value="imp.stage_progress || 0" size="sm" />
				</div>
				<p class="mt-4 text-p-sm text-ink-gray-5">
					The review queue opens when the draft is ready.
				</p>
			</div>

			<div v-else-if="status === 'Failed'" class="mx-auto w-full max-w-[44rem] px-5 pt-6">
				<Alert
					theme="red"
					:dismissible="false"
					title="This document could not be processed"
					description="No wiki was built. The error is on the Logs tab. Retry parses the PDF again."
				/>
			</div>

			<ReviewItem
				v-else-if="spotId"
				:import-name="importName"
				:issue-id="spotId"
				:queue="issues"
				@open="openSpot"
				@close="closeSpot"
				@pages="showPages"
				@changed="review.reload()"
			/>
			<ReviewDashboard
				v-else
				:import-name="importName"
				:review="review.data"
				:issues="issues"
				:loading="review.loading && !review.data"
				@open="openSpot"
				@preview="previewIssue"
				@changed="review.reload()"
			/>
		</div>

		<div
			v-if="imp?.source_document"
			class="flex shrink-0 flex-col border-t border-outline-gray-1 lg:w-[42%] lg:max-w-[36rem] lg:border-t-0 lg:border-l"
			:class="isNarrow && pdfOpen && 'h-[55%]'"
		>
			<Button
				v-if="isNarrow"
				variant="ghost"
				class="!h-10 shrink-0 !justify-start !rounded-none px-3"
				:icon-left="pdfOpen ? 'lucide-chevron-down' : 'lucide-chevron-up'"
				:label="pdfOpen ? 'Hide PDF' : `Show PDF page ${pdfPage}`"
				@click="pdfOpen = !pdfOpen"
			/>
			<PdfPane
				v-if="!isNarrow || pdfOpen"
				v-model:page="pdfPage"
				class="min-h-0 flex-1"
				:source-document="imp.source_document"
				:pdf="imp.pdf"
				:marked="markedPages"
				:regions="regions"
			/>
		</div>
	</div>
</template>
