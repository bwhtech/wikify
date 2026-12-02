<script setup>
defineProps({
	// Rows from the review API: { kind: "add" | "remove" | "same" | "gap", text }.
	rows: { type: Array, required: true },
});

const STYLES = {
	add: { row: "bg-surface-green-2", sign: "+" },
	remove: { row: "bg-surface-red-2", sign: "-" },
	same: { row: "", sign: "" },
};
</script>

<template>
	<div
		class="max-h-96 overflow-auto rounded-md border border-outline-gray-1 bg-surface-base py-1 font-mono text-xs leading-5"
	>
		<p v-if="!rows.length" class="px-3 py-1 text-ink-gray-5">No change.</p>
		<template v-for="(row, index) in rows" :key="index">
			<div v-if="row.kind === 'gap'" class="px-3 text-ink-gray-4" aria-hidden="true">⋯</div>
			<div v-else class="flex" :class="STYLES[row.kind].row">
				<span class="w-6 shrink-0 select-none text-center text-ink-gray-5">{{
					STYLES[row.kind].sign
				}}</span>
				<span class="min-w-0 whitespace-pre-wrap break-words pr-3 text-ink-gray-8">{{
					row.text || " "
				}}</span>
			</div>
		</template>
	</div>
</template>
