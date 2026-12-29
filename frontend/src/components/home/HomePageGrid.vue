<script setup>
import { computed } from "vue";
import { Skeleton, dayjsLocal } from "frappe-ui";
import HomeTagBadges from "@/components/home/HomeTagBadges.vue";

const props = defineProps({
	pages: { type: Array, default: () => [] },
	groups: { type: Array, default: () => [] },
	loading: { type: Boolean, default: false },
});

function groupText(page, group) {
	const labels = (page.values[group.key] || []).map((value) => value.label);
	if (labels.length) return labels.join(", ");
	return group.empty_means_all && group.empty_label ? group.empty_label : "";
}

const columns = computed(() => {
	const base = props.groups.filter((group) => group.show_in_list && group.selected.length !== 1);
	if (props.loading || !props.pages.length) return base;
	return base.filter((group) => {
		if (group.level === "Page") {
			if (group.has_values !== undefined) return group.has_values;
			return props.pages.some((page) => (page.values[group.key] || []).length > 0);
		}
		if (group.has_values !== undefined) {
			if (!group.has_values) return false;
			if (props.pages.length >= 2 && !group.varies) return false;
			return true;
		}
		const texts = props.pages.map((page) => groupText(page, group));
		if (!texts.some(Boolean)) return false;
		if (props.pages.length >= 2 && new Set(texts).size <= 1) return false;
		return true;
	});
});

function metaText(page) {
	return columns.value
		.filter((group) => group.level !== "Page")
		.map((group) => groupText(page, group))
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
				<Skeleton class="h-3.5 w-2/3 rounded-4" />
				<Skeleton class="mt-2.5 h-3 w-1/3 rounded-4" />
				<Skeleton class="mt-3.5 h-3 w-full rounded-4" />
				<Skeleton class="mt-2 h-3 w-4/5 rounded-4" />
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
			class="group flex h-full min-w-0 flex-col gap-3 rounded-5 border border-outline-gray-1 bg-surface-base p-4 outline-none transition-[transform,border-color,box-shadow,background-color] duration-150 ease-out-strong hover:border-outline-gray-2 hover:shadow-sm active:scale-[0.985] active:bg-surface-gray-1 active:shadow-none motion-reduce:transform-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
		>
			<div class="min-w-0">
				<div class="flex items-start gap-2">
					<p
						class="min-w-0 flex-1 line-clamp-2 text-base-medium text-ink-gray-9"
						:title="page.title"
					>
						{{ page.title }}
					</p>
					<span
						class="lucide-arrow-up-right mt-0.5 size-3.5 shrink-0 text-ink-gray-4 opacity-0 transition-[opacity,transform] duration-150 ease-out-strong group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:opacity-100 motion-reduce:transform-none"
						aria-hidden="true"
					/>
				</div>
				<div class="mt-1 flex items-center gap-1.5 text-xs text-ink-gray-5">
					<template v-if="page.import?.title">
						<span class="lucide-file-text size-3.5 shrink-0" aria-hidden="true" />
						<span class="truncate" :title="page.import.title">{{
							page.import.title
						}}</span>
						<span aria-hidden="true">·</span>
					</template>
					<span
						class="shrink-0"
						:title="dayjsLocal(page.modified).format('D MMM YYYY, HH:mm')"
					>
						{{ dayjsLocal(page.modified).fromNow() }}
					</span>
				</div>
				<p v-if="page.excerpt" class="mt-2 line-clamp-2 text-p-sm text-ink-gray-6">
					{{ page.excerpt }}
				</p>
			</div>
			<div v-if="metaText(page) || pageTags(page).length" class="mt-auto space-y-1.5">
				<p
					v-if="metaText(page)"
					class="truncate text-xs text-ink-gray-5"
					:title="metaText(page)"
				>
					{{ metaText(page) }}
				</p>
				<HomeTagBadges
					v-if="pageTags(page).length"
					:tags="pageTags(page)"
					:max-visible="2"
				/>
			</div>
		</a>
	</div>
</template>
