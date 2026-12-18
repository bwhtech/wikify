<script setup>
import { computed } from "vue";
import { Skeleton } from "frappe-ui";

const props = defineProps({
	numbers: { type: Array, default: () => [] },
});

// A first visit has no saved shape, so the filter-backed items show unlabeled placeholders.
const LOADING = ["Pages", "Documents", "Projects", "", ""].map((label, index) => ({
	key: index,
	label,
}));

// Read from the numbers on screen, not the URL, so a refetch never shows "294 / 294".
const filtered = computed(() => {
	const pages = props.numbers.find((item) => item.key === "pages");
	return pages?.value != null && pages.value !== pages.total;
});
const items = computed(() => {
	if (!props.numbers.length) return LOADING;
	if (!filtered.value) return props.numbers;
	return props.numbers.filter((item) => item.key === "pages" || item.value !== 0);
});
const format = (n) => new Intl.NumberFormat().format(n);
</script>

<template>
	<dl
		class="grid gap-x-4 gap-y-3 sm:flex sm:gap-0 sm:divide-x sm:divide-outline-gray-1"
		:class="items.length === 4 ? 'grid-cols-2' : 'grid-cols-3'"
	>
		<div
			v-for="item in items"
			:key="item.key"
			class="flex min-w-0 flex-col gap-0.5 sm:min-w-40 sm:px-5 sm:pr-10 sm:py-0.5 sm:first:pl-0"
		>
			<dt class="flex h-5 items-center text-sm text-ink-gray-5">
				<Skeleton v-if="!item.label" class="h-3 w-16 rounded" />
				<span v-else class="truncate">{{ item.label }}</span>
			</dt>
			<dd class="h-6 sm:h-7">
				<Skeleton v-if="item.value == null" class="mt-1 h-4 w-10 rounded sm:h-5" />
				<span
					v-else
					class="text-base font-semibold sm:text-lg tabular-nums text-ink-gray-9"
				>
					{{ format(item.value) }}
					<span v-if="filtered" class="text-sm font-normal text-ink-gray-5">
						/ {{ format(item.total) }}
					</span>
				</span>
			</dd>
		</div>
	</dl>
</template>
