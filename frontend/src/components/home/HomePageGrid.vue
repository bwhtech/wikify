<script setup>
import { computed } from "vue";
import { Badge, Skeleton, dayjsLocal } from "frappe-ui";

const props = defineProps({
	pages: { type: Array, default: () => [] },
	groups: { type: Array, default: () => [] },
	loading: { type: Boolean, default: false },
});

const columns = computed(() =>
	props.groups.filter((group) => group.show_in_list && group.selected.length !== 1)
);

function metaText(page) {
	return columns.value
		.filter((group) => group.level !== "Page")
		.map((group) => (page.values[group.key] || []).map((value) => value.label).join(", "))
		.filter(Boolean)
		.join(" · ");
}

function pageTags(page) {
	return columns.value
		.filter((group) => group.level === "Page")
		.flatMap((group) =>
			(page.values[group.key] || []).map((value) => ({
				key: `${group.key}:${value.name}`,
				label: value.label,
			}))
		);
}

function tagsTitle(page) {
	return pageTags(page)
		.map((tag) => tag.label)
		.join(", ");
}
</script>

<template>
	<div class="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4">
		<template v-if="loading">
			<div
				v-for="card in 6"
				:key="card"
				class="flex h-36 flex-col rounded-5 border border-outline-gray-1 bg-surface-base p-4"
				aria-hidden="true"
			>
				<Skeleton class="h-3.5 w-2/3 rounded" />
				<Skeleton class="mt-2.5 h-3 w-1/3 rounded" />
				<Skeleton class="mt-3.5 h-3 w-full rounded" />
				<Skeleton class="mt-2 h-3 w-4/5 rounded" />
				<div class="mt-auto flex gap-1.5">
					<Skeleton class="h-5 w-20 rounded-full" />
					<Skeleton class="h-5 w-24 rounded-full" />
				</div>
			</div>
		</template>
		<a
			v-for="page in pages"
			v-else
			:key="page.name"
			:href="`/${page.route}`"
			class="flex h-full min-w-0 flex-col gap-3 rounded-5 border border-outline-gray-1 bg-surface-base p-4 transition-[border-color,box-shadow,background-color] outline-none hover:border-outline-gray-2 hover:shadow-sm active:bg-surface-gray-1 active:shadow-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
		>
			<div class="min-w-0">
				<p class="line-clamp-2 text-base-medium text-ink-gray-9" :title="page.title">
					{{ page.title }}
				</p>
				<div class="mt-1 flex items-center gap-1.5 text-xs text-ink-gray-6">
					<span class="lucide-file-text size-3.5 shrink-0" aria-hidden="true" />
					<span class="truncate" :title="page.import.title">{{
						page.import.title
					}}</span>
					<span
						class="shrink-0 tabular-nums"
						:title="dayjsLocal(page.modified).format('D MMM YYYY, HH:mm')"
					>
						· {{ dayjsLocal(page.modified).fromNow() }}
					</span>
				</div>
				<p v-if="page.excerpt" class="mt-2 line-clamp-2 text-p-sm text-ink-gray-7">
					{{ page.excerpt }}
				</p>
			</div>
			<div v-if="metaText(page) || pageTags(page).length" class="mt-auto space-y-1.5">
				<p
					v-if="metaText(page)"
					class="truncate text-xs text-ink-gray-6"
					:title="metaText(page)"
				>
					{{ metaText(page) }}
				</p>
				<div
					v-if="pageTags(page).length"
					class="flex min-w-0 flex-nowrap items-center gap-1.5 overflow-hidden"
					:title="tagsTitle(page)"
				>
					<Badge
						v-for="tag in pageTags(page).slice(0, 2)"
						:key="tag.key"
						theme="gray"
						variant="subtle"
						size="md"
						class="min-w-0 max-w-full"
					>
						<span class="truncate">{{ tag.label }}</span>
					</Badge>
					<Badge
						v-if="pageTags(page).length > 2"
						:label="`+${pageTags(page).length - 2}`"
						theme="gray"
						variant="subtle"
						size="md"
						class="shrink-0 tabular-nums"
					/>
				</div>
			</div>
		</a>
	</div>
</template>
