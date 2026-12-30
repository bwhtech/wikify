<script setup>
import { computed, onBeforeUnmount, ref, shallowRef, watch } from "vue";
import { useIntervalFn } from "@vueuse/core";
import { Alert, Button, LoadingIndicator, Progress, dayjs, dayjsLocal, useCall } from "frappe-ui";
import { canWriteImport } from "@/data/permissions";
import { duration } from "@/utils/format";
import {
	STEPS,
	firstEstimate,
	queueText,
	remainingText,
	stepIndex,
	timeLeft,
} from "@/utils/importProgress";
import { isCancelled } from "@/utils/status";

const canWrite = canWriteImport();

const props = defineProps({
	importName: { type: String, required: true },
	imp: { type: Object, required: true },
});
const emit = defineEmits(["retry", "show-raw", "stopping"]);

const stopped = computed(() => props.imp.status === "Failed");
const cancelled = computed(() => isCancelled(props.imp));
// The job stamps started_at as it begins; until then no step is running.
const queued = computed(() => !stopped.value && !props.imp.started_at);
const running = computed(() => !stopped.value && !queued.value);
const currentStep = computed(() => (running.value ? stepIndex(props.imp.stage_key) : -1));
const failure = computed(() => props.imp.error || "No wiki was built.");

const work = useCall({
	url: "/api/v2/method/wikify.api.imports.get_remaining_work",
	method: "GET",
	params: () => ({ import_name: props.importName }),
	immediate: false,
});
// useCall drops its data when the server answers with an error, and the wait has to go on.
const known = shallowRef(null);
watch(
	() => work.data,
	(data) => data && (known.value = data)
);
const stopping = computed(() => stopped.value && Boolean(known.value?.is_stopping));
watch(stopping, (value) => emit("stopping", value));
onBeforeUnmount(() => emit("stopping", false));
watch(
	[stopped, queued],
	() => {
		if (!running.value) work.reload();
	},
	{ immediate: true }
);
const poll = useIntervalFn(() => !work.loading && work.reload(), 5_000, { immediate: false });
watch(
	() => queued.value || stopping.value,
	(waits) => (waits ? poll.resume() : poll.pause()),
	{ immediate: true }
);

const now = ref(dayjs());
const clock = useIntervalFn(() => (now.value = dayjs()), 1_000, { immediate: false });
watch(
	running,
	(runs) => {
		now.value = dayjs();
		if (runs) clock.resume();
		else clock.pause();
	},
	{ immediate: true }
);
const percent = computed(() => Math.floor(props.imp.stage_progress || 0));
const facts = computed(() => {
	const end = props.imp.expected_end;
	return [
		currentStep.value < 0 && props.imp.stage_label,
		`Running for ${duration(props.imp.started_at, now.value) || "0s"}`,
		end && timeLeft(dayjsLocal(end).diff(now.value, "second")),
	]
		.filter(Boolean)
		.join(" · ");
});

const action = computed(() => (cancelled.value ? "Continue" : "Retry"));
const remaining = computed(() =>
	canWrite && known.value ? remainingText(known.value.pages, action.value) : ""
);
</script>

<template>
	<div class="mx-auto w-full max-w-[44rem] px-5 pt-6 pb-10">
		<Alert
			v-if="stopped"
			:theme="cancelled ? 'gray' : 'red'"
			:dismissible="false"
			:title="
				cancelled ? 'The import was cancelled' : 'The import stopped before it finished'
			"
		>
			<template #description>
				<p v-if="!cancelled" class="[overflow-wrap:anywhere]">{{ failure }}</p>
				<p v-if="stopping">
					Wikify is still finishing the pages it was reading. You can continue in a
					moment.
				</p>
				<p v-else-if="remaining" :class="{ 'mt-1': !cancelled }">{{ remaining }}</p>
			</template>
			<template #actions>
				<div class="flex gap-2">
					<Button
						v-if="canWrite"
						size="sm"
						:icon-left="cancelled ? 'lucide-play' : 'lucide-rotate-ccw'"
						:label="action"
						:disabled="stopping"
						@click="emit('retry')"
					/>
					<Button size="sm" label="Show details" @click="emit('show-raw')" />
				</div>
			</template>
		</Alert>
		<template v-else>
			<div class="space-y-4 rounded-5 border border-outline-gray-1 p-5">
				<div class="flex items-center gap-2">
					<span
						v-if="queued"
						class="lucide-clock size-4 text-ink-gray-6"
						aria-hidden="true"
					/>
					<LoadingIndicator v-else class="size-4 text-ink-gray-6" />
					<p class="flex-1 text-base font-medium text-ink-gray-8">
						{{ queued ? "Waiting to start" : "Building the wiki draft" }}
					</p>
					<p
						v-if="currentStep >= 0"
						class="text-base font-medium tabular-nums text-ink-gray-8"
					>
						{{ percent }}%
					</p>
				</div>
				<template v-if="running">
					<Progress v-if="currentStep >= 0" :value="imp.stage_progress || 0" size="md" />
					<p class="text-p-sm tabular-nums text-ink-gray-6">{{ facts }}</p>
				</template>
				<p v-else class="text-p-sm text-ink-gray-6">
					{{ queueText(known?.jobs_ahead) }}
					{{ firstEstimate(known?.pages) }}
				</p>
				<ol class="space-y-3">
					<li
						v-for="(step, index) in STEPS"
						:key="step.key"
						class="flex items-start gap-3"
						:aria-current="index === currentStep ? 'step' : undefined"
					>
						<span
							v-if="index < currentStep"
							class="lucide-circle-check size-4 shrink-0 text-ink-green-4"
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
						<div class="min-w-0 flex-1 text-base">
							<p
								class="leading-4"
								:class="
									index > currentStep ? 'text-ink-gray-5' : 'text-ink-gray-8'
								"
							>
								{{ step.label }}
							</p>
							<p
								v-if="index === currentStep"
								class="mt-1 text-sm tabular-nums text-ink-gray-5 [overflow-wrap:anywhere]"
							>
								{{ imp.stage_label }}
							</p>
						</div>
					</li>
				</ol>
			</div>
			<p class="mt-4 text-p-sm text-ink-gray-6">
				You can leave this page. The import goes on, and the wiki opens here when the draft
				is ready.
			</p>
		</template>
	</div>
</template>
