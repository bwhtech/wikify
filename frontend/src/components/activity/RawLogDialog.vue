<script setup>
import { computed, watch } from "vue";
import { Button, Dialog, LoadingIndicator, dayjsLocal, toast, useCall } from "frappe-ui";

const props = defineProps({
	importName: { type: String, required: true },
	// The traceback of a failed import, or its plain error for a user who may not see that.
	error: { type: String, default: null },
});
const open = defineModel("open", { type: Boolean, default: false });

const activity = useCall({
	url: "/api/v2/method/wikify.api.activity.get_activity",
	params: () => ({ import_name: props.importName }),
	immediate: false,
});
watch(open, (shown) => shown && activity.reload());

const text = computed(() =>
	(activity.data?.raw || [])
		.map(
			(entry) =>
				`${dayjsLocal(entry.creation).format("D MMM, HH:mm:ss")} [${entry.stage}] ${
					entry.message
				}`
		)
		.join("\n")
);
const levelColor = { warn: "text-ink-amber-6", error: "text-ink-red-6" };

function full() {
	return props.error ? `${text.value}\n\n${props.error}` : text.value;
}

async function copy() {
	try {
		await navigator.clipboard.writeText(full());
		toast.success("Copied the log");
	} catch {
		toast.error("Could not copy. Use Download instead.");
	}
}

function download() {
	const link = document.createElement("a");
	link.href = URL.createObjectURL(new Blob([full()], { type: "text/plain" }));
	link.download = `${props.importName}-log.txt`;
	link.click();
	URL.revokeObjectURL(link.href);
}
</script>

<template>
	<Dialog v-model:open="open" title="Raw log" size="3xl">
		<p class="mb-3 text-p-sm text-ink-gray-6">
			The exact lines the import wrote. Useful when you report a problem.
		</p>
		<pre
			v-if="error"
			class="mb-3 max-h-48 overflow-auto rounded-4 bg-surface-red-1 p-3 font-mono text-xs whitespace-pre-wrap text-ink-red-6"
			>{{ error }}</pre
		>
		<div
			class="max-h-[55vh] overflow-auto rounded-4 bg-surface-gray-1 p-3 font-mono text-xs text-ink-gray-7"
		>
			<div v-if="activity.loading && !activity.data" class="flex justify-center py-4">
				<LoadingIndicator class="size-4 text-ink-gray-5" />
			</div>
			<p v-else-if="!activity.data?.raw.length" class="text-ink-gray-5">No log lines yet.</p>
			<div
				v-for="(entry, index) in activity.data?.raw"
				:key="index"
				class="flex gap-2 py-0.5"
				:class="levelColor[entry.level]"
			>
				<span class="shrink-0 tabular-nums text-ink-gray-4">{{
					dayjsLocal(entry.creation).format("D MMM, HH:mm:ss")
				}}</span>
				<span class="shrink-0 text-ink-gray-4">[{{ entry.stage }}]</span>
				<span class="min-w-0 [overflow-wrap:anywhere]">{{ entry.message }}</span>
			</div>
		</div>
		<div class="mt-4 flex justify-end gap-2">
			<Button icon-left="lucide-copy" label="Copy" @click="copy" />
			<Button icon-left="lucide-download" label="Download" @click="download" />
		</div>
	</Dialog>
</template>
