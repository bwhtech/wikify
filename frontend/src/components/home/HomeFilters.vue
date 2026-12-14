<script setup>
import { computed, h } from "vue";
import { Button, MultiSelect } from "frappe-ui";

const props = defineProps({
	groups: { type: Array, required: true },
});
const emit = defineEmits(["update", "clear"]);

function options(group) {
	return group.options.map((option) => ({
		label: option.label,
		value: option.name,
		slots: {
			suffix: () =>
				h("span", { class: "text-xs tabular-nums text-ink-gray-5" }, String(option.count)),
		},
	}));
}

const chips = computed(() =>
	props.groups.flatMap((group) =>
		group.selected.map((name) => ({
			group,
			name,
			label: group.options.find((option) => option.name === name)?.label ?? name,
		}))
	)
);

function remove(chip) {
	emit(
		"update",
		chip.group.key,
		chip.group.selected.filter((name) => name !== chip.name)
	);
}
</script>

<template>
	<div class="space-y-3">
		<div class="grid grid-cols-2 gap-2 sm:flex sm:flex-wrap">
			<div v-for="group in groups" :key="group.key" class="min-w-0">
				<MultiSelect
					size="sm"
					variant="subtle"
					class="w-full sm:w-auto"
					:placeholder="group.label"
					:aria-label="group.label"
					:options="options(group)"
					:model-value="group.selected"
					@update:model-value="(values) => emit('update', group.key, values)"
				/>
			</div>
		</div>
		<div v-if="chips.length" class="flex flex-wrap items-center gap-1.5">
			<Button
				v-for="chip in chips"
				:key="`${chip.group.key}:${chip.name}`"
				size="sm"
				variant="outline"
				:icon-left="chip.group.icon"
				icon-right="lucide-x"
				:label="chip.label"
				:aria-label="`Remove ${chip.group.label} filter ${chip.label}`"
				@click="remove(chip)"
			/>
			<Button size="sm" variant="ghost" label="Clear all" @click="emit('clear')" />
		</div>
	</div>
</template>
