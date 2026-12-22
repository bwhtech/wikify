<script setup>
import { computed } from "vue";
import { Alert, Button, LoadingIndicator, Progress } from "frappe-ui";
import { canWriteImport } from "@/data/permissions";

const canWrite = canWriteImport();

const props = defineProps({
	imp: { type: Object, required: true },
});
const emit = defineEmits(["retry", "show-raw"]);

const STEPS = [
	{ label: "Read the pages", match: /^(Queued|Parsing|Removing)/ },
	{ label: "Improve the pages", match: /^Improv/ },
	{ label: "Split into sections", match: /^Building section/ },
	{ label: "Tag sections", match: /^Tagging/ },
	{ label: "Build the wiki", match: /^(Building wiki|Preparing wiki|Resolving)/ },
];
// The job stamps started_at as it begins; until then no step is running.
const queued = computed(() => !props.imp.started_at);
const currentStep = computed(() =>
	queued.value
		? -1
		: Math.max(
				0,
				STEPS.findIndex((step) => step.match.test(props.imp.stage_label || ""))
		  )
);
// A plain message is shown as is; a traceback is left for Show details.
const failure = computed(() => {
	const error = props.imp.error || "";
	return error && !error.startsWith("Traceback") ? error : "No wiki was built.";
});
</script>

<template>
	<div class="mx-auto w-full max-w-[44rem] px-5 pt-6 pb-10">
		<Alert
			v-if="imp.status === 'Failed'"
			theme="red"
			:dismissible="false"
			title="The import stopped before it finished"
			:description="failure"
		>
			<template #footer>
				<div class="mt-3 flex gap-2">
					<Button
						v-if="canWrite"
						variant="solid"
						size="sm"
						icon-left="lucide-rotate-ccw"
						label="Retry"
						@click="emit('retry')"
					/>
					<Button size="sm" label="Show details" @click="emit('show-raw')" />
				</div>
			</template>
		</Alert>
		<template v-else>
			<div class="space-y-4 rounded-md border border-outline-gray-1 p-5">
				<div class="flex items-center gap-2">
					<span
						v-if="queued"
						class="lucide-clock size-4 text-ink-gray-6"
						aria-hidden="true"
					/>
					<LoadingIndicator v-else class="size-4 text-ink-gray-6" />
					<p class="text-base font-medium text-ink-gray-8">
						{{ queued ? "Waiting to start" : "Building the wiki draft" }}
					</p>
				</div>
				<p v-if="queued" class="text-p-sm text-ink-gray-5">
					It starts as soon as a background worker is free.
				</p>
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
								index > currentStep || queued
									? 'text-ink-gray-5'
									: 'text-ink-gray-8'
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
				<Progress v-if="!queued" :value="imp.stage_progress || 0" size="sm" />
			</div>
			<p class="mt-4 text-p-sm text-ink-gray-5">
				The wiki opens here when the draft is ready.
			</p>
		</template>
	</div>
</template>
