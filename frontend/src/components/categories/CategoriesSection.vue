<script setup>
import { computed, ref, watch } from "vue";
import { Tooltip, toast, useCall } from "frappe-ui";
import CategoryField from "@/components/categories/CategoryField.vue";
import { useCategoryFilters } from "@/data/categoryFilters";
import { errorText } from "@/utils/format";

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
const disabled = computed(() => processing.value || !current.data?.can_write);

function source(filter) {
	return current.data?.filters[filter.name] || { source: "none", picks: [] };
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

defineExpose({ reload: () => current.reload() });
</script>

<template>
	<section aria-labelledby="categories-heading">
		<div class="mb-4 flex min-h-7 items-center justify-between gap-2">
			<h2 id="categories-heading" class="text-base-semibold text-ink-gray-8">Categories</h2>
			<slot name="actions" />
		</div>
		<p v-if="processing" class="-mt-2 mb-4 text-p-sm text-ink-gray-5">
			Wikify sorts the document after it reads it.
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
