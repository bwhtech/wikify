<script setup>
import { computed, ref, useId, watch } from "vue";
import { Button, Combobox, MultiSelect } from "frappe-ui";
import { sameValues } from "@/data/categoryFilters";
import { canManageFilters } from "@/data/permissions";
import { addValueLabel, promptCategoryValue } from "@/utils/addCategoryValue";

const model = defineModel({ type: Array, default: () => [] });
const props = defineProps({
	filter: { type: Object, required: true },
	disabled: { type: Boolean, default: false },
	reloadFilters: { type: Function, required: true },
});
// Fires once per edit: when the single select changes, when the multi select closes, or when a
// new value is added.
const emit = defineEmits(["commit"]);

const id = useId();
const canAdd = canManageFilters();

const emptyLabel = computed(() => props.filter.empty_label || "Not set");
const options = computed(() =>
	props.filter.values.map((value) => ({ label: value.label, value: value.name }))
);
const emptyText = computed(() => {
	if (options.value.length) return "No results";
	return canAdd ? "No values yet" : "No values yet. Ask an admin to add one.";
});
const addButton = computed(() => ({
	label: addValueLabel(props.filter),
	iconLeft: "lucide-plus",
	variant: "ghost",
	class: "w-full !justify-start",
}));

const single = computed({
	// undefined, not "", so an empty field shows the placeholder like the MultiSelect does.
	get: () => model.value[0],
	set: (value) => {
		// null: the Combobox toggles the picked value off when it is picked again.
		if (value === null) return;
		const values = value ? [value] : [];
		if (!sameValues(values, model.value)) save(values);
	},
});

// The Combobox opens with its first row highlighted, so the current value goes first: Enter
// must not change it.
const firstValue = ref("");
const singleOptions = computed(() => {
	if (!options.value.length) return [];
	const all = [{ label: emptyLabel.value, value: "" }, ...options.value];
	const first = all.filter((option) => option.value === firstValue.value);
	return [...first, ...all.filter((option) => option.value !== firstValue.value)];
});
function onSingleOpen(isOpen) {
	if (isOpen) firstValue.value = model.value[0] ?? "";
}

const open = ref(false);
let openedWith = [];
watch(open, (isOpen) => {
	if (isOpen) openedWith = [...model.value];
	else if (!sameValues(openedWith, model.value)) emit("commit", model.value);
});

function save(values) {
	model.value = values;
	emit("commit", values);
}

function addValue(label) {
	const picked = props.filter.allow_multiple ? [...model.value] : [];
	// The prompt gives focus back to the element that had it, and the menu is gone by then.
	document.getElementById(id).focus();
	promptCategoryValue({
		filter: props.filter,
		label,
		onAdded: async (name) => {
			await props.reloadFilters();
			save([...picked, name]);
		},
	});
}
</script>

<!-- The footers stop Enter because the menu would pick its highlighted option instead. -->
<template>
	<MultiSelect
		v-if="filter.allow_multiple"
		:id="id"
		v-model="model"
		v-model:open="open"
		:label="filter.label"
		:options="options"
		:placeholder="emptyLabel"
		:empty-text="emptyText"
		:disabled="disabled"
	>
		<template #summary="{ selectedOptions, summary }">{{
			selectedOptions.map((option) => option.label).join(", ") || summary
		}}</template>
		<template #footer="{ clear, selectAll, selectedOptions, query }">
			<div @keydown.enter.stop>
				<div
					v-if="options.length"
					class="flex items-center justify-between gap-2 border-t border-outline-gray-1 px-2 py-1.5"
				>
					<Button
						v-if="selectedOptions.length"
						variant="ghost"
						label="Clear All"
						@click="clear"
					/>
					<Button
						v-if="selectedOptions.length < options.length"
						class="ml-auto"
						variant="ghost"
						label="Select All"
						@click="selectAll"
					/>
				</div>
				<div v-if="canAdd" class="border-t border-outline-gray-1 p-1">
					<Button
						v-bind="addButton"
						@click="
							open = false;
							addValue(query);
						"
					/>
				</div>
			</div>
		</template>
	</MultiSelect>
	<Combobox
		v-else
		:id="id"
		v-model="single"
		trigger="button"
		:label="filter.label"
		:options="singleOptions"
		:placeholder="emptyLabel"
		:empty-text="emptyText"
		:disabled="disabled"
		@update:open="onSingleOpen"
	>
		<template #footer="{ query, setOpen }">
			<div class="min-w-[--reka-combobox-trigger-width]" @keydown.enter.stop>
				<div v-if="canAdd" class="border-t border-outline-gray-1 p-1">
					<Button
						v-bind="addButton"
						@click="
							setOpen(false);
							addValue(query);
						"
					/>
				</div>
			</div>
		</template>
	</Combobox>
</template>
