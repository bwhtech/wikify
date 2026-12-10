<script setup>
import { computed } from "vue";
import { MultiSelect, Select } from "frappe-ui";

const model = defineModel({ type: Array, default: () => [] });
const props = defineProps({
	filter: { type: Object, required: true },
	description: { type: String, default: "" },
	disabled: { type: Boolean, default: false },
});

const options = computed(() =>
	props.filter.values.map((value) => ({ label: value.label, value: value.name }))
);

const single = computed({
	get: () => model.value[0] || "",
	set: (value) => (model.value = value ? [value] : []),
});
</script>

<template>
	<MultiSelect
		v-if="filter.allow_multiple"
		v-model="model"
		:label="filter.label"
		:description="description"
		:options="options"
		:placeholder="filter.empty_label"
		:disabled="disabled"
	>
		<template #label
			><slot name="label">{{ filter.label }}</slot></template
		>
		<template #summary="{ displayValue, summary }">{{ displayValue || summary }}</template>
	</MultiSelect>
	<Select
		v-else
		v-model="single"
		:label="filter.label"
		:description="description"
		:options="[{ label: 'Not set', value: '' }, ...options]"
		:disabled="disabled"
	>
		<template #label
			><slot name="label">{{ filter.label }}</slot></template
		>
	</Select>
</template>
