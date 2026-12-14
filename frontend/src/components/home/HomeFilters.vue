<script setup>
import { computed, h } from "vue";
import { Button, MultiSelect, Skeleton } from "frappe-ui";

const props = defineProps({
	groups: { type: Array, required: true },
	loading: { type: Boolean, default: false },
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
	<div class="space-y-2.5">
		<div class="flex items-start gap-3">
			<!-- One scrolling row on phones keeps the list in view; desktop wraps. -->
			<div
				class="-ml-3 flex min-w-0 flex-1 gap-2 overflow-x-auto pl-3 pr-8 [scrollbar-width:none] max-sm:[mask-image:linear-gradient(to_right,black_calc(100%-2rem),transparent)] sm:ml-0 sm:flex-wrap sm:overflow-visible sm:px-0"
			>
				<template v-if="loading && !groups.length">
					<Skeleton
						v-for="(width, index) in ['w-24', 'w-32', 'w-28', 'w-28', 'w-36']"
						:key="index"
						class="h-7 shrink-0 rounded"
						:class="width"
						aria-hidden="true"
					/>
				</template>
				<div
					v-for="group in groups"
					v-else
					:key="group.key"
					class="shrink-0 transition-opacity duration-150"
					:class="{ 'opacity-60': loading }"
				>
					<MultiSelect
						size="sm"
						variant="subtle"
						:placeholder="group.label"
						:aria-label="group.label"
						:options="options(group)"
						:hide-search="group.options.length < 8"
						:disabled="loading"
						:model-value="group.selected"
						@update:model-value="(values) => emit('update', group.key, values)"
					>
						<template #summary>
							<span
								:class="
									group.selected.length ? 'text-ink-gray-8' : 'text-ink-gray-6'
								"
							>
								{{ group.label }}
							</span>
							<span
								v-if="group.selected.length"
								class="ml-1.5 tabular-nums text-ink-gray-5"
							>
								{{ group.selected.length }}
							</span>
						</template>
						<template #footer="{ clearAll, selectedOptions }">
							<div
								v-if="selectedOptions.length"
								class="border-t border-outline-gray-1 px-2 py-1.5"
							>
								<Button
									variant="ghost"
									size="sm"
									label="Clear"
									@click="clearAll"
								/>
							</div>
						</template>
					</MultiSelect>
				</div>
			</div>
			<div class="shrink-0 max-sm:border-l max-sm:border-outline-gray-1 max-sm:pl-2">
				<slot />
			</div>
		</div>
		<div v-if="chips.length" class="flex flex-wrap items-center gap-1.5">
			<Button
				v-for="chip in chips"
				:key="`${chip.group.key}:${chip.name}`"
				size="sm"
				variant="outline"
				class="max-w-full"
				:label="chip.label"
				:title="`Remove ${chip.group.label}: ${chip.label}`"
				@click="remove(chip)"
			>
				<template #prefix>
					<span :class="chip.group.icon" class="size-4 shrink-0" aria-hidden="true" />
				</template>
				<template #suffix>
					<span class="lucide-x size-4 shrink-0" aria-hidden="true" />
				</template>
			</Button>
			<Button size="sm" variant="ghost" label="Clear all" @click="emit('clear')" />
		</div>
	</div>
</template>
