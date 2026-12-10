<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { Button, LoadingIndicator, dayjs, useCall } from "frappe-ui";
import { useIntervalFn, useThrottleFn } from "@vueuse/core";
import ActivityTimeline from "@/components/activity/ActivityTimeline.vue";
import CategoriesSection from "@/components/categories/CategoriesSection.vue";
import { clock, duration, errorText } from "@/utils/format";
import { useSocket } from "@/socket";

const props = defineProps({
	importName: { type: String, required: true },
	status: { type: String, default: null },
	openSpots: { type: Number, default: null },
});
const emit = defineEmits(["show-raw", "retry", "open-page"]);

const activity = useCall({
	url: "/api/v2/method/wikify.api.activity.get_activity",
	params: () => ({ import_name: props.importName }),
});
const stats = computed(() => activity.data?.stats);
const runs = computed(() => activity.data?.runs || []);

const now = ref(dayjs());
const ticker = useIntervalFn(() => (now.value = dayjs()), 1_000, { immediate: false });
watch(
	() => stats.value?.running,
	(running) => (running ? ticker.resume() : ticker.pause()),
	{ immediate: true }
);

const items = computed(() => {
	const data = stats.value || {};
	return [
		{
			label: "Reading quality",
			value: data.quality != null ? `${data.quality}%` : "—",
		},
		{ label: "Pages", value: data.pages ?? "—" },
		{ label: "Sections", value: data.sections ?? "—" },
		time(data),
		{ label: "Open spots", value: props.openSpots ?? "—" },
		{ label: "AI cost", value: data.cost ? `$${data.cost.toFixed(2)}` : "—" },
	];
});

function time(data) {
	if (data.running) {
		return {
			label: "Running for",
			value: data.started_at ? duration(data.started_at, now.value) || "0s" : "—",
		};
	}
	if (!data.started_at || !data.finished_at) return { label: "Processing time", value: "—" };
	const title =
		props.status === "Failed"
			? `Stopped at ${clock(data.finished_at)}`
			: `${dayjs(data.started_at).format("D MMM, HH:mm")} to ${clock(data.finished_at)}`;
	return {
		label: "Processing time",
		value: duration(data.started_at, data.finished_at),
		title,
	};
}

// A reload while one is in flight would abort it, so it waits for that one to finish.
let reloadAgain = false;
function reload() {
	if (activity.loading) reloadAgain = true;
	else activity.reload();
}
watch(
	() => activity.loading,
	(loading) => {
		if (loading || !reloadAgain) return;
		reloadAgain = false;
		activity.reload();
	}
);
const refresh = useThrottleFn(reload, 2000, true);
function onImportEvent(payload) {
	if (payload.import === props.importName) refresh();
}
watch(() => props.status, refresh);

const socket = useSocket();
onMounted(() => {
	socket?.on("wikify_import_log", onImportEvent);
	socket?.on("wikify_import_progress", onImportEvent);
});
onUnmounted(() => {
	socket?.off("wikify_import_log", onImportEvent);
	socket?.off("wikify_import_progress", onImportEvent);
});
</script>

<template>
	<div class="mx-auto max-w-[940px] space-y-10 px-3 pt-6 pb-24 sm:px-5">
		<div
			class="grid grid-cols-2 gap-y-5 sm:grid-cols-3 lg:grid-cols-6 lg:divide-x lg:divide-outline-gray-2"
		>
			<div
				v-for="item in items"
				:key="item.label"
				class="min-w-0 lg:px-4 lg:first:pl-0"
				:title="item.title"
			>
				<p class="truncate text-sm text-ink-gray-5">{{ item.label }}</p>
				<p class="mt-1 text-2xl font-semibold tabular-nums text-ink-gray-9">
					{{ item.value }}
				</p>
			</div>
		</div>

		<CategoriesSection
			v-if="!(status === 'Failed' && !stats?.sections)"
			:import-name="importName"
			:status="status"
			@changed="refresh"
		/>

		<section aria-labelledby="timeline-heading">
			<div class="mb-4 flex items-center justify-between gap-2">
				<h2 id="timeline-heading" class="text-base-semibold text-ink-gray-8">Timeline</h2>
				<Button
					variant="ghost"
					size="sm"
					icon-left="lucide-terminal"
					label="Raw log"
					@click="emit('show-raw')"
				/>
			</div>
			<div v-if="activity.loading && !activity.data" class="flex justify-center py-8">
				<LoadingIndicator class="size-5 text-ink-gray-5" />
			</div>
			<p v-else-if="activity.error" class="text-p-sm text-ink-red-6">
				{{ errorText(activity.error, "Could not load the activity") }}
			</p>
			<p v-else-if="!runs.length" class="text-p-sm text-ink-gray-5">
				Nothing has happened yet.
			</p>
			<ActivityTimeline
				v-else
				:runs="runs"
				@show-raw="emit('show-raw')"
				@retry="emit('retry')"
				@open-page="emit('open-page', $event)"
			/>
		</section>
	</div>
</template>
