<script setup>
import CategoryField from "@/components/categories/CategoryField.vue";

const defaults = defineModel({ type: Object, default: () => ({}) });
defineProps({
	filters: { type: Array, required: true },
	reloadFilters: { type: Function, required: true },
	help: { type: String, required: true },
});
</script>

<template>
	<section aria-labelledby="project-defaults-heading">
		<h3 id="project-defaults-heading" class="text-base-semibold text-ink-gray-8">
			New documents start with
		</h3>
		<div class="mt-4 grid gap-x-6 gap-y-5 sm:grid-cols-2">
			<CategoryField
				v-for="filter in filters"
				:key="filter.name"
				:model-value="defaults[filter.name]"
				:filter="filter"
				:reload-filters="reloadFilters"
				@update:model-value="defaults = { ...defaults, [filter.name]: $event }"
			/>
		</div>
		<p class="mt-1.5 text-pretty text-p-sm text-ink-gray-5">{{ help }}</p>
	</section>
</template>
