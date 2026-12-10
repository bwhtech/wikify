<script setup>
import { computed } from "vue";
import { MultiSelect, Select } from "frappe-ui";
import { sameValues } from "@/data/categoryFilters";

const model = defineModel({ type: Array, default: () => [] });
const props = defineProps({
	filter: { type: Object, required: true },
	description: { type: String, default: "" },
	disabled: { type: Boolean, default: false },
});
// Fires once per edit: when the single select changes, or when the multi select closes.
const emit = defineEmits(["commit"]);

const options = computed(() =>
	props.filter.values.map((value) => ({ label: value.label, value: value.name }))
);

const single = computed({
	// undefined, not "", so an empty field shows the placeholder like the MultiSelect does.
	get: () => model.value[0],
	set: (value) => {
		const values = value ? [value] : [];
		model.value = values;
		emit("commit", values);
	},
});

let openedWith = null;
function onOpen(open) {
	if (open) {
		openedWith = [...model.value];
	} else if (openedWith && !sameValues(openedWith, model.value)) {
		emit("commit", model.value);
	}
}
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
		@update:open="onOpen"
	>
		<template #label
			><slot name="label">{{ filter.label }}</slot></template
		>
		<template #summary="{ displayValue, summary }">{{ displayValue || summary }}</template>
		<template v-if="$slots.description" #description><slot name="description" /></template>
	</MultiSelect>
	<Select
		v-else
		v-model="single"
		:label="filter.label"
		:description="description"
		:options="[{ label: 'Not set', value: '' }, ...options]"
		placeholder="Not set"
		:disabled="disabled"
	>
		<template #label
			><slot name="label">{{ filter.label }}</slot></template
		>
		<template v-if="$slots.description" #description><slot name="description" /></template>
	</Select>
</template>
