<script setup>
import { ref } from "vue";
import { Button, Select, TextInput } from "frappe-ui";
import { STATUSES } from "@/utils/status";

defineProps({
	count: { type: String, default: "" },
});
const search = defineModel("search", { type: String, default: "" });
const status = defineModel("status", { type: String, default: "" });

const searchBox = ref(null);
function clearSearch() {
	search.value = "";
	searchBox.value.focus();
}

const STATUS_OPTIONS = [
	{ label: "All statuses", value: "" },
	...STATUSES.map((name) => ({ label: name, value: name })),
];
</script>

<template>
	<div class="flex flex-wrap items-center gap-2">
		<TextInput
			ref="searchBox"
			v-model="search"
			type="search"
			enterkeyhint="search"
			placeholder="Search documents"
			aria-label="Search documents by title"
			class="min-w-0 flex-1 sm:w-64 sm:flex-none touch:[&_input]:h-10"
		>
			<template #prefix>
				<span class="lucide-search size-4 text-ink-gray-5" aria-hidden="true" />
			</template>
			<template v-if="search" #suffix>
				<Button
					variant="ghost"
					size="sm"
					icon="lucide-x"
					label="Clear search"
					class="-mr-1 touch:size-10"
					@click="clearSearch"
				/>
			</template>
		</TextInput>
		<Select
			v-model="status"
			:options="STATUS_OPTIONS"
			aria-label="Status"
			align="end"
			class="shrink-0 touch:h-10"
		/>
		<p
			class="min-h-4 text-sm tabular-nums text-ink-gray-5 max-sm:w-full sm:ml-auto"
			aria-live="polite"
		>
			{{ count }}
		</p>
	</div>
</template>
