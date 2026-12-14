<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { Badge, Button, Tooltip, toast, useCall } from "frappe-ui";
import CategoryField from "@/components/categories/CategoryField.vue";
import { useCategoryFilters } from "@/data/categoryFilters";
import { errorText } from "@/utils/format";
import { useSocket } from "@/socket";

const props = defineProps({
	importName: { type: String, required: true },
	status: { type: String, default: null },
});
const emit = defineEmits(["changed"]);

const filters = useCategoryFilters();
const current = useCall({
	url: "/api/v2/method/wikify.api.categories.get_import_values",
	params: () => ({ import_name: props.importName }),
});
const setValues = useCall({
	url: "/api/v2/method/wikify.api.categories.set_values",
	method: "POST",
	immediate: false,
});

const suggest = useCall({
	url: "/api/v2/method/wikify.api.categories.suggest_again",
	method: "POST",
	immediate: false,
	onSuccess: () => current.reload(),
	onError: (error) => toast.error(errorText(error, "Could not start Wikify")),
});

const selected = ref({});
watch(
	[() => filters.data, () => current.data],
	([list, data]) => {
		if (!list || !data) return;
		selected.value = Object.fromEntries(
			list.map((filter) => [filter.name, [...(data.filters[filter.name]?.values || [])]])
		);
	},
	{ immediate: true }
);

const processing = computed(() => props.status === "Processing");
const sorting = computed(() => suggest.loading || Boolean(current.data?.sorting));
const disabled = computed(() => processing.value || !current.data?.can_write);

function source(filter) {
	return current.data?.filters[filter.name] || { source: "none", picks: [] };
}

function newValue(filter) {
	const chosen = selected.value[filter.name] || [];
	return filter.values.some((value) => value.needs_review && chosen.includes(value.name));
}

function note(filter) {
	const { source: from, picks } = source(filter);
	if (from === "project") return `From project ${current.data.project_name}`;
	if (from === "user") return "Set on this document";
	if (from === "wikify" && picks.length) return pickText(picks[0]);
	return filter.empty_label;
}

function pickText(pick) {
	return `Wikify, p.${pick.page_no}: "${pick.evidence}"`;
}

async function commit(filter, values) {
	await setValues.submit({
		doctype: "Wikify Import",
		name: props.importName,
		filter: filter.name,
		values,
	});
	if (setValues.error) toast.error(errorText(setValues.error, "Could not save the change"));
	await current.reload();
	emit("changed");
}

function onLog(payload) {
	if (payload.import !== props.importName) return;
	if (!payload.details?.event?.startsWith("categorize.")) return;
	current.reload();
	if (payload.details.event === "categorize.done") filters.reload();
}
watch(
	() => props.status,
	() => current.reload()
);

const socket = useSocket();
onMounted(() => socket?.on("wikify_import_log", onLog));
onUnmounted(() => socket?.off("wikify_import_log", onLog));
</script>

<template>
	<section aria-labelledby="categories-heading">
		<div class="mb-4 flex min-h-7 items-center justify-between gap-2">
			<h2 id="categories-heading" class="text-base-semibold text-ink-gray-8">Categories</h2>
			<Button
				v-if="current.data?.can_suggest"
				variant="ghost"
				size="sm"
				icon-left="lucide-sparkles"
				label="Suggest again"
				:loading="sorting"
				@click="suggest.submit({ import_name: importName })"
			/>
		</div>
		<p v-if="processing || sorting" class="-mt-2 mb-4 text-p-sm text-ink-gray-5">
			{{
				processing
					? "Wikify sorts the document after it reads it."
					: "Wikify is reading the PDF"
			}}
		</p>
		<div v-if="filters.data && current.data" class="grid gap-x-6 gap-y-5 sm:grid-cols-2">
			<CategoryField
				v-for="filter in filters.data"
				:key="filter.name"
				v-model="selected[filter.name]"
				:filter="filter"
				:disabled="disabled"
				@commit="commit(filter, $event)"
			>
				<template #label>
					<span class="inline-flex h-4 items-center gap-1.5">
						{{ filter.label }}
						<Tooltip
							v-if="newValue(filter)"
							text="Wikify added this value. An admin can keep, merge or remove it in Settings."
						>
							<Badge theme="violet" label="New">
								<template #prefix>
									<span class="lucide-sparkles size-3" aria-hidden="true" />
								</template>
							</Badge>
						</Tooltip>
					</span>
				</template>
				<template #description>
					<span class="line-clamp-2" :title="note(filter)">{{ note(filter) }}</span>
					<Tooltip
						v-if="
							source(filter).source === 'wikify' && source(filter).picks.length > 1
						"
						:text="source(filter).picks.slice(1).map(pickText).join('\n')"
					>
						<span class="text-ink-gray-6"
							>+{{ source(filter).picks.length - 1 }} more</span
						>
					</Tooltip>
				</template>
			</CategoryField>
		</div>
		<p v-else-if="filters.error || current.error" class="text-p-sm text-ink-red-6">
			{{ errorText(filters.error || current.error, "Could not load the categories") }}
		</p>
	</section>
</template>
