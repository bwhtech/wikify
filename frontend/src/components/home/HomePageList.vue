<script setup>
import { computed } from "vue";
import { Badge, Skeleton, Tooltip, dayjsLocal } from "frappe-ui";
import { List, ListCell, ListHeader, ListHeaderCell, ListRow, ListRows } from "frappe-ui/list";
import { useIsMobile } from "@/composables/useMediaQuery";
import { ago } from "@/utils/format";

const props = defineProps({
	pages: { type: Array, default: () => [] },
	groups: { type: Array, default: () => [] },
	loading: { type: Boolean, default: false },
});

// A group filtered to one value would repeat it on every row, so it drops out.
// Completely empty document-level columns also drop out so page titles and tags keep room.
const PLACEHOLDER_COLUMNS = [1, 2, 3].map((key) => ({ key, label: "", weight: 1.6 }));
const columns = computed(() => {
	if (props.loading && !props.groups.length) return PLACEHOLDER_COLUMNS;
	const base = props.groups.filter((group) => group.show_in_list && group.selected.length !== 1);
	if (props.loading || !props.pages.length) return base;
	return base.filter(
		(group) =>
			group.level === "Page" || props.pages.some((page) => Boolean(valuesText(page, group)))
	);
});
const widths = computed(() => [
	"minmax(0,2.2fr)",
	...columns.value.map((group) =>
		columns.value.length === 1 ? "minmax(0,16rem)" : `minmax(0,${group.weight || 1}fr)`
	),
	"8rem",
]);

// On phones, only surface document-level metadata that actually varies across visible rows.
const varyingDocColumns = computed(() => {
	if (props.pages.length <= 1) return [];
	return columns.value.filter((group) => {
		if (group.level === "Page") return false;
		const distinct = new Set(
			props.pages.map((page) => valuesText(page, group)).filter(Boolean)
		);
		return distinct.size > 1;
	});
});

function isEmpty(page, group) {
	return !(page.values[group.key] || []).length;
}

function showEmptyLabel(group) {
	return Boolean(group.empty_means_all && group.empty_label);
}

function valuesText(page, group) {
	const labels = (page.values[group.key] || []).map((value) => value.label);
	if (labels.length) return labels.join(", ");
	return showEmptyLabel(group) ? group.empty_label : "";
}

function visibleRowTags(tags) {
	if (!tags?.length) return { shown: [], overflow: 0 };
	if (tags.length >= 2 && tags[0].label.length + tags[1].label.length <= 26) {
		return { shown: tags.slice(0, 2), overflow: tags.length - 2 };
	}
	return { shown: tags.slice(0, 1), overflow: tags.length - 1 };
}

function mobileTags(page) {
	return columns.value
		.filter((group) => group.level === "Page")
		.flatMap((group) =>
			(page.values[group.key] || []).map((value) => ({
				key: `${group.key}:${value.name}`,
				label: value.label,
			}))
		);
}

function mobileVaryingMeta(page) {
	return varyingDocColumns.value
		.map((group) => valuesText(page, group))
		.filter(Boolean)
		.join(" · ");
}

function openPage(event, route) {
	const url = `/${route}`;
	if (event.metaKey || event.ctrlKey || event.shiftKey || event.button === 1) {
		window.open(url, "_blank", "noopener");
		return;
	}
	window.location.assign(url);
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
			<div class="mt-1 flex items-center gap-1.5 text-sm text-ink-gray-6">
				<span class="lucide-file-text size-3.5 shrink-0" aria-hidden="true" />
				<span class="min-w-0 flex-1 truncate" :title="page.import.title">
					{{ page.import.title }}
				</span>
				<span
					class="shrink-0 pl-1.5 tabular-nums"
					:title="dayjsLocal(page.modified).format('D MMM YYYY, HH:mm')"
				>
					{{ ago(page.modified) }}
				</span>
			</div>
			<p
				v-if="mobileVaryingMeta(page)"
				class="mt-1 truncate text-xs text-ink-gray-6"
				:title="mobileVaryingMeta(page)"
			>
				{{ mobileVaryingMeta(page) }}
			</p>
			<div
				v-if="mobileTags(page).length"
				class="mt-1.5 flex min-w-0 flex-nowrap items-center gap-1 overflow-hidden"
			>
				<Badge
					v-for="tag in mobileTags(page).slice(0, 2)"
					:key="tag.key"
					theme="gray"
					variant="subtle"
					size="md"
					class="min-w-0 max-w-full"
				>
					<span class="truncate">{{ tag.label }}</span>
				</Badge>
				<Badge
					v-if="mobileTags(page).length > 2"
					:label="`+${mobileTags(page).length - 2}`"
					theme="gray"
					variant="subtle"
					size="md"
					class="shrink-0 tabular-nums"
				/>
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
				<ListHeaderCell class="leading-5">Page</ListHeaderCell>
				<ListHeaderCell v-for="group in columns" :key="group.key" class="leading-5">
					<Skeleton v-if="!group.label" class="h-3 w-16 rounded" />
					<template v-else>{{ group.label }}</template>
				</ListHeaderCell>
				<ListHeaderCell class="justify-end leading-5">Updated</ListHeaderCell>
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
							<div class="mt-1 flex items-center gap-1.5 text-sm text-ink-gray-6">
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
						<template v-if="group.level === 'Page'">
							<Tooltip
								v-if="(item.values[group.key] || []).length"
								:text="valuesText(item, group)"
							>
								<span
									class="relative z-10 flex min-w-0 max-w-full cursor-pointer flex-nowrap items-center gap-1 overflow-hidden"
									@click="openPage($event, item.route)"
									@auxclick.middle="openPage($event, item.route)"
								>
									<Badge
										v-for="tag in visibleRowTags(item.values[group.key]).shown"
										:key="tag.name"
										theme="gray"
										variant="subtle"
										size="md"
										class="min-w-0 max-w-full"
									>
										<span class="truncate">{{ tag.label }}</span>
									</Badge>
									<Badge
										v-if="visibleRowTags(item.values[group.key]).overflow > 0"
										:label="`+${
											visibleRowTags(item.values[group.key]).overflow
										}`"
										theme="gray"
										variant="subtle"
										size="md"
										class="shrink-0 tabular-nums"
									/>
								</span>
							</Tooltip>
							<span v-else class="sr-only">{{
								group.empty_label || "Untagged"
							}}</span>
						</template>
						<template v-else>
							<span
								v-if="valuesText(item, group)"
								class="truncate text-sm"
								:class="
									isEmpty(item, group) ? 'text-ink-gray-6' : 'text-ink-gray-7'
								"
								:title="valuesText(item, group)"
							>
								{{ valuesText(item, group) }}
							</span>
							<span v-else class="sr-only">{{
								group.empty_label || "Not set"
							}}</span>
						</template>
					</ListCell>
					<ListCell class="justify-end">
						<span
							class="truncate py-0.5 text-sm leading-5 tabular-nums text-ink-gray-6"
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
