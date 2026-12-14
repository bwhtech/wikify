<script setup>
import { computed } from "vue";
import { Skeleton } from "frappe-ui";

const props = defineProps({
	numbers: { type: Array, default: () => [] },
	filtered: { type: Boolean, default: false },
});

const LOADING = ["Pages", "Documents", "Projects"].map((label) => ({ key: label, label }));

// Literal class names so Tailwind generates them.
const XL_COLUMNS = {
	3: "xl:grid-cols-3",
	4: "xl:grid-cols-4",
	5: "xl:grid-cols-5",
	6: "xl:grid-cols-6",
	7: "xl:grid-cols-7",
	8: "xl:grid-cols-8",
};

const items = computed(() => (props.numbers.length ? props.numbers : LOADING));
const format = (n) => new Intl.NumberFormat().format(n);

function hint(item) {
	if (item.key === "pages") {
		const documents = props.numbers.find((number) => number.key === "documents")?.value;
		return documents ? `About ${Math.round(item.value / documents)} per document` : "";
	}
	return item.top ? `Most in ${item.top.label} (${format(item.top.count)})` : "";
}
</script>

<template>
	<div
		class="grid grid-cols-2 divide-outline-gray-2 rounded-lg border border-outline-gray-1 sm:grid-cols-3 xl:divide-x"
		:class="XL_COLUMNS[Math.min(items.length, 8)]"
	>
		<div v-for="item in items" :key="item.key" class="px-4 py-3" :title="hint(item)">
			<p class="text-sm text-ink-gray-5">{{ item.label }}</p>
			<Skeleton v-if="item.value == null" class="mt-1.5 h-6 w-12 rounded" />
			<p v-else class="mt-1 text-2xl font-semibold tabular-nums text-ink-gray-9">
				{{ format(item.value) }}
				<span v-if="filtered" class="text-sm font-normal text-ink-gray-5">
					/ {{ format(item.total) }}
				</span>
			</p>
		</div>
	</div>
</template>
