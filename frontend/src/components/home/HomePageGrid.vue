<script setup>
import { computed } from "vue";
import { Badge, Skeleton, dayjs } from "frappe-ui";

const props = defineProps({
	pages: { type: Array, default: () => [] },
	groups: { type: Array, default: () => [] },
	loading: { type: Boolean, default: false },
});

const columns = computed(() => props.groups.filter((group) => group.show_in_list));

function badges(page) {
	return columns.value.flatMap((group) => {
		const labels = (page.values[group.key] || []).map((value) => value.label);
		if (labels.length > 1) {
			const rest = labels.slice(2);
			return [
				...labels.slice(0, 2).map((label) => ({ key: `${group.key}:${label}`, label })),
				...(rest.length
					? [{ key: `${group.key}:+`, label: `+${rest.length}`, title: rest.join(", ") }]
					: []),
			];
		}
		const label = labels[0] || group.empty_label;
		return label ? [{ key: group.key, label, icon: group.icon, outline: true }] : [];
	});
}
</script>

<template>
	<div class="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4">
		<template v-if="loading">
			<Skeleton v-for="card in 6" :key="card" class="h-52 rounded-5" aria-hidden="true" />
		</template>
		<a
			v-for="page in pages"
			v-else
			:key="page.name"
			:href="`/${page.route}`"
			class="flex h-full min-w-0 flex-col gap-3 rounded-5 border border-outline-gray-1 bg-surface-base p-4 transition-shadow outline-none hover:border-outline-gray-2 hover:shadow-sm focus-visible:ring-2 focus-visible:ring-outline-gray-3"
		>
			<div class="flex items-center gap-1.5 text-xs text-ink-gray-5">
				<span class="lucide-file-text size-3.5 shrink-0" aria-hidden="true" />
				<span class="truncate" :title="page.import.title">{{ page.import.title }}</span>
			</div>
			<div class="min-w-0">
				<p class="line-clamp-2 text-base-semibold text-ink-gray-8" :title="page.title">
					{{ page.title }}
				</p>
				<p v-if="page.excerpt" class="mt-1.5 line-clamp-2 text-p-sm text-ink-gray-7">
					{{ page.excerpt }}
				</p>
			</div>
			<div v-if="columns.length" class="mt-auto flex flex-wrap gap-1.5">
				<Badge
					v-for="badge in badges(page)"
					:key="badge.key"
					theme="gray"
					:variant="badge.outline ? 'outline' : 'subtle'"
					:label="badge.label"
					:title="badge.title"
				>
					<template v-if="badge.icon" #prefix>
						<span :class="badge.icon" class="size-3" aria-hidden="true" />
					</template>
				</Badge>
			</div>
			<div
				class="flex items-center border-t border-outline-gray-1 pt-3 text-xs text-ink-gray-5"
				:class="{ 'mt-auto': !columns.length }"
			>
				<span :title="dayjs(page.modified).format('D MMM YYYY, HH:mm')">
					Updated {{ dayjs(page.modified).fromNow() }}
				</span>
			</div>
		</a>
	</div>
</template>
