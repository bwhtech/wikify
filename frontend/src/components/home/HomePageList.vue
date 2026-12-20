<script setup>
import { computed } from "vue";
import { Skeleton, dayjsLocal } from "frappe-ui";
import { List, ListCell, ListHeader, ListHeaderCell, ListRow, ListRows } from "frappe-ui/list";
import { useIsMobile } from "@/composables/useMediaQuery";
import { ago } from "@/utils/format";

const props = defineProps({
	pages: { type: Array, default: () => [] },
	groups: { type: Array, default: () => [] },
	loading: { type: Boolean, default: false },
});

// A group filtered to one value would repeat it on every row, so it drops out.
const PLACEHOLDER_COLUMNS = [1, 2, 3].map((key) => ({ key, label: "", weight: 1.6 }));
const columns = computed(() => {
	if (props.loading && !props.groups.length) return PLACEHOLDER_COLUMNS;
	return props.groups.filter((group) => group.show_in_list && group.selected.length !== 1);
});
const widths = computed(() => [
	"minmax(0,2.2fr)",
	...columns.value.map((group) =>
		columns.value.length === 1 ? "minmax(0,16rem)" : `minmax(0,${group.weight || 1}fr)`
	),
	"8rem",
]);

// The Documents tile already names a lone document, so phone rows give its room to the values.
const oneDocument = computed(
	() => new Set(props.pages.map((page) => page.import.name)).size === 1
);

function showDocument(page) {
	return !oneDocument.value || !metaText(page);
}

function isEmpty(page, group) {
	return !(page.values[group.key] || []).length;
}

function valuesText(page, group) {
	const labels = (page.values[group.key] || []).map((value) => value.label);
	return labels.length ? labels.join(", ") : group.empty_label || "";
}

function metaText(page) {
	return columns.value
		.map((group) => (page.values[group.key] || []).map((value) => value.label).join(", "))
		.filter(Boolean)
		.join(" · ");
}

const isMobile = useIsMobile();
const SKELETON_WIDTHS = ["w-48", "w-32", "w-56", "w-40", "w-28"];
</script>

<template>
	<ul
		v-if="isMobile"
		class="-mx-3 divide-y divide-outline-gray-1 border-y border-outline-gray-1"
	>
		<template v-if="loading">
			<li v-for="row in 8" :key="row" class="space-y-2 px-3 py-3" aria-hidden="true">
				<Skeleton
					class="h-4 rounded"
					:class="SKELETON_WIDTHS[row % SKELETON_WIDTHS.length]"
				/>
				<Skeleton class="h-3 w-40 rounded" />
			</li>
		</template>
		<li
			v-for="page in pages"
			v-else
			:key="page.name"
			class="relative px-3 py-3 transition-colors active:bg-surface-gray-2"
		>
			<a
				:href="`/${page.route}`"
				class="line-clamp-2 text-base-medium text-ink-gray-9 outline-none after:absolute after:inset-0 after:content-[''] focus-visible:after:ring-2 focus-visible:after:ring-inset focus-visible:after:ring-outline-gray-3"
			>
				{{ page.title }}
			</a>
			<div class="mt-1 flex items-start gap-1.5 text-sm text-ink-gray-5">
				<template v-if="showDocument(page)">
					<span class="lucide-file-text mt-px size-3.5 shrink-0" aria-hidden="true" />
					<span class="max-w-[60%] shrink-0 truncate" :title="page.import.title">
						{{ page.import.title }}
					</span>
				</template>
				<template v-if="metaText(page)">
					<span
						v-if="showDocument(page)"
						class="shrink-0 text-ink-gray-4"
						aria-hidden="true"
					>
						/
					</span>
					<span class="line-clamp-2 min-w-0 text-ink-gray-4" :title="metaText(page)">
						{{ metaText(page) }}
					</span>
				</template>
				<span
					class="ml-auto shrink-0 pl-1.5 tabular-nums"
					:title="dayjsLocal(page.modified).format('D MMM YYYY, HH:mm')"
				>
					{{ ago(page.modified) }}
				</span>
			</div>
		</li>
	</ul>
	<div v-else class="overflow-x-auto">
		<List
			class="list-row-px-3 min-w-[760px] [--list-gap:1rem]"
			:columns="widths"
			:row-height="56"
		>
			<ListHeader>
				<ListHeaderCell>Page</ListHeaderCell>
				<ListHeaderCell v-for="group in columns" :key="group.key">
					<Skeleton v-if="!group.label" class="h-3 w-16 rounded" />
					<template v-else>{{ group.label }}</template>
				</ListHeaderCell>
				<ListHeaderCell class="justify-end">Updated</ListHeaderCell>
			</ListHeader>
			<template v-if="loading">
				<ListRow v-for="row in 8" :key="row" class="px-3" aria-hidden="true">
					<ListCell>
						<div class="space-y-2">
							<Skeleton
								class="h-3.5 rounded"
								:class="SKELETON_WIDTHS[row % SKELETON_WIDTHS.length]"
							/>
							<Skeleton class="h-3 w-24 rounded" />
						</div>
					</ListCell>
					<ListCell v-for="group in columns" :key="group.key">
						<Skeleton class="h-3 w-20 rounded" />
					</ListCell>
					<ListCell class="justify-end">
						<Skeleton class="h-3 w-14 rounded" />
					</ListCell>
				</ListRow>
			</template>
			<ListRows v-else :items="pages" row-key="name" v-slot="{ item }">
				<!-- The wiki lives outside this app, so the row holds a real link that covers it. -->
				<ListRow
					data-interactive
					class="relative px-3 focus-within:bg-surface-gray-1 active:bg-surface-gray-2 sm:rounded-5 sm:hover:bg-surface-gray-1"
				>
					<ListCell>
						<div class="min-w-0">
							<a
								:href="`/${item.route}`"
								class="block truncate text-base-medium text-ink-gray-9 outline-none after:absolute after:inset-0 after:rounded-5 after:content-[''] focus-visible:after:ring-2 focus-visible:after:ring-inset focus-visible:after:ring-outline-gray-3"
								:title="item.title"
							>
								{{ item.title }}
							</a>
							<div class="mt-1 flex items-center gap-1.5 text-sm text-ink-gray-5">
								<span
									class="lucide-file-text size-3.5 shrink-0"
									aria-hidden="true"
								/>
								<span class="truncate" :title="item.import.title">
									{{ item.import.title }}
								</span>
							</div>
						</div>
					</ListCell>
					<ListCell v-for="group in columns" :key="group.key">
						<span
							class="truncate text-sm"
							:class="isEmpty(item, group) ? 'text-ink-gray-5' : 'text-ink-gray-7'"
							:title="valuesText(item, group)"
						>
							{{ valuesText(item, group) }}
						</span>
					</ListCell>
					<ListCell class="justify-end">
						<span
							class="truncate text-sm tabular-nums text-ink-gray-5"
							:title="dayjsLocal(item.modified).format('D MMM YYYY, HH:mm')"
						>
							{{ dayjsLocal(item.modified).fromNow() }}
						</span>
					</ListCell>
				</ListRow>
			</ListRows>
		</List>
	</div>
</template>
