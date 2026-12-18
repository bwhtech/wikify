<script setup>
import { useId } from "vue";
import CategoryField from "@/components/categories/CategoryField.vue";

const defaults = defineModel({ type: Object, default: () => ({}) });
defineProps({
	filters: { type: Array, required: true },
	reloadFilters: { type: Function, required: true },
	help: { type: String, required: true },
});

const helpId = useId();
</script>

<template>
	<div role="group" :aria-labelledby="helpId">
		<div class="grid gap-x-6 gap-y-5 sm:grid-cols-2">
			<CategoryField
				v-for="filter in filters"
				:key="filter.name"
				:model-value="defaults[filter.name]"
				:filter="filter"
				:reload-filters="reloadFilters"
				@update:model-value="defaults = { ...defaults, [filter.name]: $event }"
			/>
		</div>
		<p :id="helpId" class="mt-1.5 text-pretty text-p-sm text-ink-gray-5">{{ help }}</p>
	</div>
</template>
