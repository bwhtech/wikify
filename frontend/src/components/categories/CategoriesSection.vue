<script setup>
import { ref, watch } from "vue";
import { toast, useCall } from "frappe-ui";
import CategoryField from "@/components/categories/CategoryField.vue";
import { useCategoryFilters } from "@/data/categoryFilters";
import { errorText } from "@/utils/format";

const props = defineProps({ importName: { type: String, required: true } });

const filters = useCategoryFilters();
const current = useCall({
	url: "/api/v2/method/wikify.api.categories.get_values",
	method: "GET",
	params: () => ({ doctype: "Wikify Import", name: props.importName }),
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
			list.map((filter) => [filter.name, [...(data.values[filter.name] || [])]])
		);
	},
	{ immediate: true }
);

async function commit(filter, values) {
	await setValues.submit({
		doctype: "Wikify Import",
		name: props.importName,
		filter: filter.name,
		values,
	});
	if (setValues.error) toast.error(errorText(setValues.error, "Could not save the change"));
	await current.reload();
}
</script>

<template>
	<section v-if="filters.data?.length" aria-labelledby="categories-heading">
		<h2 id="categories-heading" class="mb-4 text-base-semibold text-ink-gray-8">Categories</h2>
		<div v-if="current.data" class="grid gap-x-6 gap-y-5 sm:grid-cols-2">
			<CategoryField
				v-for="filter in filters.data"
				:key="filter.name"
				v-model="selected[filter.name]"
				:filter="filter"
				:reload-filters="filters.reload"
				:disabled="!current.data.can_write"
				@commit="commit(filter, $event)"
			/>
		</div>
		<p v-else-if="current.error" class="text-p-sm text-ink-red-6">
			{{ errorText(current.error, "Could not load the categories") }}
		</p>
	</section>
</template>
