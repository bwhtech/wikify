<script setup>
import { computed } from "vue";
import { Alert, LoadingIndicator, Progress } from "frappe-ui";

const props = defineProps({
	imp: { type: Object, required: true },
});

const STEPS = [
	{ label: "Parsing", match: /^(Queued|Parsing|Removing)/ },
	{ label: "Improving pages", match: /^Improv/ },
	{ label: "Sorting sections", match: /^(Building section|Classif)/ },
	{ label: "Building wiki", match: /^(Building wiki|Preparing wiki|Resolving)/ },
];
const currentStep = computed(() =>
	Math.max(
		0,
		STEPS.findIndex((step) => step.match.test(props.imp.stage_label || ""))
	)
);
</script>

<template>
	<div class="mx-auto w-full max-w-[44rem] px-5 pt-6 pb-10">
		<Alert
			v-if="imp.status === 'Failed'"
			theme="red"
			:dismissible="false"
			title="This document could not be processed"
			description="No wiki was built. The error is on the Activity tab. Retry parses the PDF again."
		/>
		<template v-else>
			<div class="space-y-4 rounded-md border border-outline-gray-1 p-5">
				<div class="flex items-center gap-2">
					<LoadingIndicator class="size-4 text-ink-gray-6" />
					<p class="text-base font-medium text-ink-gray-8">Building the wiki draft</p>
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
							:class="index > currentStep ? 'text-ink-gray-5' : 'text-ink-gray-8'"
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
				The wiki opens here when the draft is ready.
			</p>
		</template>
	</div>
</template>
