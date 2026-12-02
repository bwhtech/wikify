<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { TabButtons, dayjs, useList } from "frappe-ui";
import { useSocket } from "@/socket";

const props = defineProps({
	importName: { type: String, required: true },
	imp: { type: Object, default: null },
});

const logs = useList({
	doctype: "Import Log Entry",
	fields: ["name", "idx_seq", "level", "stage", "message", "creation"],
	filters: { import: props.importName },
	orderBy: "creation desc",
	limit: 500,
});
const logOrder = ref("desc");
const sortedLogs = computed(() =>
	[...(logs.data || [])].sort((a, b) =>
		logOrder.value === "desc" ? b.idx_seq - a.idx_seq : a.idx_seq - b.idx_seq
	)
);

const stats = useList({
	doctype: "Source Document",
	fields: ["name", "mean_score", "canonical_mean", "llm_cost"],
	filters: computed(() => ({ name: props.imp?.source_document || "__none__" })),
	limit: 1,
	auto: true,
});
const sourceStats = computed(() => stats.data?.[0] || null);
const docAudit = computed(
	() => sourceStats.value?.canonical_mean ?? sourceStats.value?.mean_score
);
watch(
	() => props.imp?.status,
	() => stats.reload()
);

const facts = computed(() => [
	{ label: "Pages", value: props.imp?.page_count ?? "—" },
	{ label: "Status", value: props.imp?.status },
	{ label: "Started", value: when(props.imp?.started_at) },
	{ label: "Completed", value: when(props.imp?.completed_at) },
	{
		label: "Audit score",
		value: docAudit.value != null ? Number(docAudit.value).toFixed(2) : "—",
	},
	{
		label: "LLM cost",
		value: sourceStats.value?.llm_cost
			? `$${Number(sourceStats.value.llm_cost).toFixed(4)}`
			: "—",
	},
]);

function when(value) {
	return value ? dayjs(value).format("D MMM YYYY, HH:mm") : "—";
}

const socket = useSocket();
function onLog(payload) {
	if (payload.import !== props.importName || !Array.isArray(logs.data)) return;
	logs.data.push({ ...payload, name: `live-${payload.idx_seq}` });
}
onMounted(() => socket?.on("wikify_import_log", onLog));
onUnmounted(() => socket?.off("wikify_import_log", onLog));

const levelColor = { info: "text-ink-gray-7", warn: "text-ink-amber-6", error: "text-ink-red-6" };
</script>

<template>
	<div class="body-container pt-5 pb-40">
		<div class="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-6">
			<div v-for="fact in facts" :key="fact.label">
				<p class="text-sm text-ink-gray-5">{{ fact.label }}</p>
				<p class="text-base tabular-nums text-ink-gray-8">{{ fact.value }}</p>
			</div>
		</div>

		<div
			v-if="imp?.error"
			class="mt-5 rounded border border-outline-red-3 bg-surface-red-2 p-3"
		>
			<p class="mb-1 text-sm font-medium text-ink-red-6">Error</p>
			<pre class="overflow-x-auto whitespace-pre-wrap text-xs text-ink-red-6">{{
				imp.error
			}}</pre>
		</div>

		<div class="mt-6">
			<div class="mb-2 flex items-center justify-between gap-2">
				<p class="text-sm text-ink-gray-5">Log</p>
				<TabButtons
					v-model="logOrder"
					:options="[
						{ label: 'Newest first', value: 'desc' },
						{ label: 'Oldest first', value: 'asc' },
					]"
				/>
			</div>
			<div
				class="rounded-md border border-outline-gray-1 bg-surface-gray-1 p-3 font-mono text-xs"
			>
				<p v-if="!logs.data?.length" class="text-ink-gray-5">No log entries yet.</p>
				<div
					v-for="entry in sortedLogs"
					:key="entry.name"
					class="flex gap-2 py-0.5"
					:class="levelColor[entry.level] || 'text-ink-gray-7'"
				>
					<span class="shrink-0 tabular-nums text-ink-gray-4">{{
						dayjs(entry.creation).format("D MMM, HH:mm:ss")
					}}</span>
					<span class="shrink-0 text-ink-gray-4">[{{ entry.stage }}]</span>
					<span class="min-w-0 break-words">{{ entry.message }}</span>
				</div>
			</div>
		</div>
	</div>
</template>
