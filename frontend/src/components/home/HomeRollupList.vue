<script setup>
import { computed } from "vue";
import { useMediaQuery } from "@vueuse/core";
import { Badge, Skeleton, dayjsLocal } from "frappe-ui";
import { List, ListCell, ListHeader, ListHeaderCell, ListRow, ListRows } from "frappe-ui/list";
import HomeTagBadges from "@/components/home/HomeTagBadges.vue";
import { useIsMobile } from "@/composables/useMediaQuery";
import { ago } from "@/utils/format";

const props = defineProps({
	rows: { type: Array, default: () => [] },
	activeBy: { type: String, default: "project" },
	activeFacet: { type: Object, default: null },
	groups: { type: Array, default: () => [] },
	loading: { type: Boolean, default: false },
});

const emit = defineEmits(["select"]);

const isMobile = useIsMobile();
const showSecondDocColumn = useMediaQuery("(min-width: 1260px)");
const showSecondDocColumnWithProjects = useMediaQuery("(min-width: 1340px)");
const showTagsAtWidth = useMediaQuery("(min-width: 1120px)");
const format = (n) => new Intl.NumberFormat().format(n);

const hideSubtitle = computed(() => {
	if (props.activeBy === "project") return false;
	const projectGroup = props.groups.find((g) => g.key === "project");
	if ((projectGroup?.selected || []).length === 1) return true;
	if (props.rows.length < 2) return false;
	if (props.activeBy === "document" && projectGroup?.varies !== undefined) {
		return !projectGroup.varies;
	}
	const subs = props.rows.map((r) => r.subtitle || "");
	return new Set(subs).size <= 1;
});

const showProjectCount = computed(() => {
	if (props.activeBy === "project" || props.activeBy === "document") return false;
	if (
		hideSubtitle.value &&
		props.rows.length >= 2 &&
		props.rows.every((r) => r.project_count === 1)
	) {
		return false;
	}
	return true;
});
const showDocumentCount = computed(() => props.activeBy !== "document");
const showTagsColumn = computed(() => {
	const active = props.groups.find((g) => g.key === props.activeBy);
	if (active?.level === "Page") return false;
	return props.groups.some(
		(g) => g.level === "Page" && g.show_in_list && (props.loading || g.has_values !== false)
	);
});
const showDesktopTagsColumn = computed(
	() => showTagsColumn.value && (showTagsAtWidth.value || docColumns.value.length === 0)
);

const maxDocColumns = computed(() => {
	const wideEnough = showProjectCount.value
		? showSecondDocColumnWithProjects.value
		: showSecondDocColumn.value;
	return wideEnough ? 2 : 1;
});
const docColumns = computed(() => {
	if (props.loading && !props.groups.length) return [];
	const candidates = props.groups.filter(
		(group) =>
			group.kind === "filter" &&
			group.level !== "Page" &&
			group.show_in_list &&
			group.key !== props.activeBy &&
			(group.selected || []).length !== 1
	);
	if (props.loading || !props.rows.length) return candidates.slice(0, maxDocColumns.value);
	return candidates
		.filter((group) => {
			const texts = props.rows.map((row) => valuesFullText(row, group));
			const nonEmpty = texts.filter(Boolean);
			if (!nonEmpty.length) return false;
			if (props.rows.length >= 2 && new Set(texts).size <= 1) return false;
			return true;
		})
		.slice(0, maxDocColumns.value);
});

const widths = computed(() => {
	const cols = ["minmax(15.5rem,2.85fr)"];
	if (showProjectCount.value) cols.push("4.25rem");
	if (showDocumentCount.value) cols.push("3.5rem");
	cols.push("4.25rem");
	for (const group of docColumns.value) {
		cols.push(`minmax(7.75rem,${group.weight || 1.0}fr)`);
	}
	if (showDesktopTagsColumn.value) cols.push("minmax(10.5rem,1.35fr)");
	cols.push("6.5rem");
	return cols;
});

function showEmptyLabel(group) {
	return Boolean(group.empty_means_all && group.empty_label);
}

function valuesText(row, group) {
	const vals = row.values?.[group.key] || [];
	if (vals.length) {
		const labels = vals.slice(0, 2).map((v) => v.label);
		const more = vals.length - labels.length;
		return more > 0 ? `${labels.join(", ")} +${more}` : labels.join(", ");
	}
	return showEmptyLabel(group) ? group.empty_label : "";
}

function valuesFullText(row, group) {
	const vals = row.values?.[group.key] || [];
	if (vals.length) return vals.map((v) => v.label).join(", ");
	return showEmptyLabel(group) ? group.empty_label : "";
}

function mobileCountSummary(row) {
	const parts = [];
	if (showProjectCount.value) {
		parts.push(
			`${format(row.project_count)} ${row.project_count === 1 ? "project" : "projects"}`
		);
	}
	if (showDocumentCount.value) {
		parts.push(`${format(row.document_count)} ${row.document_count === 1 ? "doc" : "docs"}`);
	}
	parts.push(`${format(row.page_count)} ${row.page_count === 1 ? "page" : "pages"}`);
	return parts.join(" · ");
}

const primaryHeader = computed(() => {
	const raw = props.activeFacet?.label || "Project";
	return raw === "Tags" ? "Tag" : raw;
});
const primaryIcon = computed(() => props.activeFacet?.icon || "lucide-folder");
const SKELETON_WIDTHS = ["w-44", "w-36", "w-52", "w-40", "w-32"];
</script>

<template>
	<ul
		v-if="isMobile"
		class="-mx-3 divide-y divide-outline-gray-1 border-y border-outline-gray-1"
	>
		<template v-if="loading">
			<li v-for="row in 6" :key="row" class="space-y-2 px-3 py-3" aria-hidden="true">
				<Skeleton
					class="h-4 rounded-4"
					:class="SKELETON_WIDTHS[row % SKELETON_WIDTHS.length]"
				/>
				<Skeleton class="h-3 w-44 rounded-4" />
			</li>
		</template>
		<li
			v-for="row in rows"
			v-else
			:key="row.name"
			class="relative px-3 py-2.5 transition-colors duration-150 active:bg-surface-gray-2"
		>
			<button
				type="button"
				class="flex w-full items-start gap-2 text-left outline-none after:absolute after:inset-0 after:content-[''] focus-visible:after:ring-2 focus-visible:after:ring-inset focus-visible:after:ring-outline-gray-3"
				@click="emit('select', row)"
			>
				<span
					:class="primaryIcon"
					class="mt-0.5 size-4 shrink-0 text-ink-gray-5"
					aria-hidden="true"
				/>
				<span
					class="min-w-0 flex-1 line-clamp-2 text-base-medium leading-snug text-ink-gray-9"
				>
					{{ row.label }}
				</span>
				<span
					class="lucide-chevron-right mt-0.5 size-4 shrink-0 text-ink-gray-4"
					aria-hidden="true"
				/>
			</button>
			<p class="mt-0.5 truncate pl-6 text-xs text-ink-gray-6">
				<span>{{ mobileCountSummary(row) }}</span
				><span
					v-if="row.modified"
					class="text-ink-gray-5"
					:title="dayjsLocal(row.modified).format('D MMM YYYY, HH:mm')"
				>
					· {{ ago(row.modified) }}</span
				>
			</p>
			<p
				v-if="row.subtitle && !hideSubtitle"
				class="mt-0.5 truncate pl-6 text-xs text-ink-gray-5"
				:title="row.subtitle"
			>
				{{ row.subtitle }}
			</p>
			<div
				v-if="showTagsColumn && (row.tags || []).length"
				class="mt-1 flex min-w-0 flex-nowrap items-center gap-1 overflow-hidden pl-6"
			>
				<Badge
					v-for="tag in row.tags.slice(0, 2)"
					:key="tag.name"
					theme="gray"
					variant="subtle"
					size="sm"
					class="min-w-0 max-w-full"
				>
					<span class="truncate">{{ tag.label }}</span>
				</Badge>
				<Badge
					v-if="row.tags.length > 2"
					:label="`+${row.tags.length - 2}`"
					theme="gray"
					variant="subtle"
					size="sm"
					class="shrink-0"
				/>
			</div>
		</li>
	</ul>

	<div v-else class="-mx-3 overflow-x-auto">
		<List
			class="list-row-px-3 min-w-0 [--list-gap:1rem]"
			:columns="widths"
			:row-height="hideSubtitle ? 48 : 56"
		>
			<ListHeader>
				<ListHeaderCell class="leading-5">{{ primaryHeader }}</ListHeaderCell>
				<ListHeaderCell v-if="showProjectCount" class="justify-end leading-5">
					Projects
				</ListHeaderCell>
				<ListHeaderCell v-if="showDocumentCount" class="justify-end leading-5">
					Docs
				</ListHeaderCell>
				<ListHeaderCell class="justify-end pr-2 leading-5">Pages</ListHeaderCell>
				<ListHeaderCell v-for="group in docColumns" :key="group.key" class="leading-5">
					{{ group.label }}
				</ListHeaderCell>
				<ListHeaderCell v-if="showDesktopTagsColumn" class="leading-5"
					>Tags</ListHeaderCell
				>
				<ListHeaderCell class="justify-end leading-5">Updated</ListHeaderCell>
			</ListHeader>

			<template v-if="loading">
				<ListRow v-for="row in 6" :key="row" class="px-3" aria-hidden="true">
					<ListCell>
						<div class="space-y-2">
							<Skeleton
								class="h-3.5 rounded-4"
								:class="SKELETON_WIDTHS[row % SKELETON_WIDTHS.length]"
							/>
							<Skeleton v-if="!hideSubtitle" class="h-3 w-28 rounded-4" />
						</div>
					</ListCell>
					<ListCell v-if="showProjectCount" class="justify-end">
						<Skeleton class="h-3.5 w-7 rounded-4" />
					</ListCell>
					<ListCell v-if="showDocumentCount" class="justify-end">
						<Skeleton class="h-3.5 w-7 rounded-4" />
					</ListCell>
					<ListCell class="justify-end pr-2">
						<Skeleton class="h-3.5 w-8 rounded-4" />
					</ListCell>
					<ListCell v-for="group in docColumns" :key="group.key">
						<Skeleton class="h-3 w-20 rounded-4" />
					</ListCell>
					<ListCell v-if="showDesktopTagsColumn">
						<Skeleton class="h-5 w-24 rounded-full" />
					</ListCell>
					<ListCell class="justify-end">
						<Skeleton class="h-3 w-14 rounded-4" />
					</ListCell>
				</ListRow>
			</template>

			<ListRows v-else :items="rows" row-key="name" v-slot="{ item }">
				<ListRow
					data-interactive
					class="group relative px-3 transition-colors duration-150 focus-within:bg-surface-gray-1 active:bg-surface-gray-2 sm:rounded-5 sm:hover:bg-surface-gray-1"
				>
					<ListCell>
						<div class="min-w-0">
							<button
								type="button"
								class="flex w-full min-w-0 items-center gap-2 text-left outline-none after:absolute after:inset-0 after:rounded-5 after:content-[''] focus-visible:after:ring-2 focus-visible:after:ring-inset focus-visible:after:ring-outline-gray-3"
								@click="emit('select', item)"
							>
								<span
									:class="primaryIcon"
									class="size-4 shrink-0 text-ink-gray-5"
									aria-hidden="true"
								/>
								<span
									class="truncate text-base-medium text-ink-gray-9"
									:title="item.label"
								>
									{{ item.label }}
								</span>
								<span
									class="lucide-chevron-right size-3.5 shrink-0 text-ink-gray-4 opacity-0 transition-[opacity,transform] duration-150 ease-out-strong group-hover:translate-x-0.5 group-hover:opacity-100 motion-reduce:transform-none"
									aria-hidden="true"
								/>
							</button>
							<p
								v-if="item.subtitle && !hideSubtitle"
								class="mt-0.5 truncate pl-6 text-xs text-ink-gray-5"
								:title="item.subtitle"
							>
								{{ item.subtitle }}
							</p>
						</div>
					</ListCell>

					<ListCell v-if="showProjectCount" class="justify-end">
						<span class="text-sm font-medium tabular-nums text-ink-gray-7">
							{{ format(item.project_count) }}
						</span>
					</ListCell>

					<ListCell v-if="showDocumentCount" class="justify-end">
						<span class="text-sm font-medium tabular-nums text-ink-gray-7">
							{{ format(item.document_count) }}
						</span>
					</ListCell>

					<ListCell class="justify-end pr-2">
						<span class="text-sm font-semibold tabular-nums text-ink-gray-9">
							{{ format(item.page_count) }}
						</span>
					</ListCell>

					<ListCell v-for="group in docColumns" :key="group.key">
						<span
							v-if="valuesText(item, group)"
							class="truncate text-sm"
							:class="
								(item.values?.[group.key] || []).length
									? 'text-ink-gray-7'
									: 'text-ink-gray-5'
							"
							:title="valuesFullText(item, group)"
						>
							{{ valuesText(item, group) }}
						</span>
						<span v-else class="sr-only">{{ group.empty_label || "Not set" }}</span>
					</ListCell>

					<ListCell v-if="showDesktopTagsColumn">
						<HomeTagBadges
							v-if="(item.tags || []).length"
							:tags="item.tags"
							:max-two-chars="28"
							interactive
							@select="emit('select', item)"
						/>
						<span v-else class="sr-only">Untagged</span>
					</ListCell>

					<ListCell class="justify-end">
						<span
							v-if="item.modified"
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
