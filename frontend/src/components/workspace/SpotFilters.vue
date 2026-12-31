<script setup>
import { Button } from "frappe-ui";

defineProps({ filters: { type: Array, required: true } });
const active = defineModel({ type: String, required: true });
</script>

<template>
	<div
		class="flex gap-1 overflow-x-auto px-1.5 py-1.5 [scrollbar-width:none] max-sm:pr-8 max-sm:[mask-image:linear-gradient(to_right,black_calc(100%-2rem),transparent)] sm:flex-wrap"
		role="group"
		aria-label="Filter spots"
	>
		<Button
			v-for="filter in filters"
			:key="filter.key"
			size="sm"
			class="shrink-0 touch:h-11 touch:px-3"
			:variant="filter.key === active ? 'subtle' : 'ghost'"
			:label="filter.label"
			:aria-pressed="filter.key === active"
			@click="active = filter.key"
		>
			<template v-if="filter.key === 'blocks'" #prefix>
				<span class="size-2 rounded-full bg-surface-red-6" aria-hidden="true" />
			</template>
			<template #suffix>
				<span class="tabular-nums text-ink-gray-5">{{ filter.count }}</span>
			</template>
		</Button>
	</div>
</template>
