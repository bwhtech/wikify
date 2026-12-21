<script setup>
import { computed } from "vue";
import { Badge, Skeleton, dayjsLocal } from "frappe-ui";
import { List, ListCell, ListHeader, ListHeaderCell, ListRow, ListRows } from "frappe-ui/list";
import HomeTagBadges from "@/components/home/HomeTagBadges.vue";
import { useIsMobile } from "@/composables/useMediaQuery";
import { ago } from "@/utils/format";

const props = defineProps({
	pages: { type: Array, default: () => [] },
	groups: { type: Array, default: () => [] },
	loading: { type: Boolean, default: false },
});

const singleDocument = computed(() => {
	const docGroup = props.groups.find((g) => g.key === "document");
	if ((docGroup?.selected || []).length === 1) return true;
	if (props.pages.length <= 1) return false;
	return new Set(props.pages.map((p) => p.import?.name).filter(Boolean)).size <= 1;
});

const PLACEHOLDER_COLUMNS = [1, 2].map((key) => ({ key, label: "", weight: 1.2 }));
const columns = computed(() => {
	if (props.loading && !props.groups.length) return PLACEHOLDER_COLUMNS;
	const base = props.groups.filter((group) => group.show_in_list && group.selected.length !== 1);
	if (props.loading || !props.pages.length) return base;
	return base.filter((group) => {
		if (group.level === "Page") return true;
		const texts = props.pages.map((page) => valuesText(page, group));
		if (!texts.some(Boolean)) return false;
		if (props.pages.length >= 2 && new Set(texts).size <= 1) return false;
		return true;
	});
});
const widths = computed(() => [
	"minmax(16rem,3.5fr)",
	...columns.value.map((group) => {
		if (group.level === "Page") return "minmax(12rem,1.75fr)";
		return columns.value.length === 1
			? "minmax(8rem,14rem)"
			: `minmax(7rem,${group.weight || 1.05}fr)`;
	}),
	"7rem",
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
			class="relative px-3 py-3 transition-colors duration-150 active:bg-surface-gray-2"
		>
			<div class="flex items-start justify-between gap-2">
				<a
					:href="`/${page.route}`"
					class="min-w-0 flex-1 line-clamp-2 text-base-medium text-ink-gray-9 outline-none after:absolute after:inset-0 after:content-[''] focus-visible:after:ring-2 focus-visible:after:ring-inset focus-visible:after:ring-outline-gray-3"
				>
					{{ page.title }}
				</a>
				<span
					v-if="singleDocument"
					class="shrink-0 pt-0.5 text-xs text-ink-gray-5"
					:title="dayjsLocal(page.modified).format('D MMM YYYY, HH:mm')"
				>
					{{ ago(page.modified) }}
				</span>
			</div>
			<div
				v-if="!singleDocument"
				class="mt-1 flex items-center gap-1.5 text-xs text-ink-gray-5"
			>
				<span class="lucide-file-text size-3.5 shrink-0" aria-hidden="true" />
				<span class="min-w-0 flex-1 truncate" :title="page.import.title">
					{{ page.import.title }}
				</span>
				<span
					class="shrink-0 pl-1.5"
					:title="dayjsLocal(page.modified).format('D MMM YYYY, HH:mm')"
				>
					{{ ago(page.modified) }}
				</span>
			</div>
			<p
				v-if="mobileVaryingMeta(page)"
				class="mt-1 truncate text-xs text-ink-gray-5"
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
					class="shrink-0"
				/>
			</div>
		</li>
	</ul>

	<div v-else class="-mx-3 overflow-x-auto">
		<List
			class="list-row-px-3 min-w-[680px] [--list-gap:1.25rem]"
			:columns="widths"
			:row-height="singleDocument ? 48 : 56"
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
							<Skeleton v-if="!singleDocument" class="h-3 w-24 rounded" />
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
					class="group relative px-3 transition-colors duration-150 focus-within:bg-surface-gray-1 active:bg-surface-gray-2 sm:rounded-5 sm:hover:bg-surface-gray-1"
				>
					<ListCell>
						<div class="min-w-0">
							<a
								:href="`/${item.route}`"
								class="flex items-center gap-1.5 text-base-medium text-ink-gray-9 outline-none after:absolute after:inset-0 after:rounded-5 after:content-[''] focus-visible:after:ring-2 focus-visible:after:ring-inset focus-visible:after:ring-outline-gray-3"
								:title="item.title"
							>
								<span class="truncate">{{ item.title }}</span>
								<span
									class="lucide-arrow-up-right size-3.5 shrink-0 text-ink-gray-4 opacity-0 transition-[opacity,transform] duration-150 ease-out-strong group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:opacity-100 motion-reduce:transform-none"
									aria-hidden="true"
								/>
							</a>
							<div
								v-if="!singleDocument"
								class="mt-0.5 flex items-center gap-1.5 text-xs text-ink-gray-5"
							>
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
							<HomeTagBadges
								v-if="(item.values[group.key] || []).length"
								:tags="item.values[group.key]"
								:max-two-chars="32"
								interactive
								@select="openPage($event, item.route)"
								@auxselect="openPage($event, item.route)"
							/>
							<span v-else class="sr-only">{{
								group.empty_label || "Untagged"
							}}</span>
						</template>
						<template v-else>
							<span
								v-if="valuesText(item, group)"
								class="truncate text-sm"
								:class="
									isEmpty(item, group) ? 'text-ink-gray-5' : 'text-ink-gray-7'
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
							class="truncate py-0.5 text-sm leading-5 text-ink-gray-5"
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
