<script setup>
import { computed } from "vue";
import { Skeleton, dayjsLocal } from "frappe-ui";
import HomeTagBadges from "@/components/home/HomeTagBadges.vue";

const props = defineProps({
	rows: { type: Array, default: () => [] },
	activeBy: { type: String, default: "project" },
	activeFacet: { type: Object, default: null },
	groups: { type: Array, default: () => [] },
	loading: { type: Boolean, default: false },
});

const emit = defineEmits(["select"]);

const format = (n) => new Intl.NumberFormat().format(n);
const hideSubtitle = computed(() => {
	if (props.activeBy === "project") return false;
	const projectGroup = props.groups.find((g) => g.key === "project");
	if ((projectGroup?.selected || []).length === 1) return true;
	if (props.rows.length < 2) return false;
	if (props.activeBy === "document" && projectGroup?.varies !== undefined) {
		return !projectGroup.varies;
	}
	return new Set(props.rows.map((r) => r.subtitle || "")).size <= 1;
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
const showTags = computed(() => {
	const active = props.groups.find((g) => g.key === props.activeBy);
	if (active?.level === "Page") return false;
	return props.groups.some(
		(g) => g.level === "Page" && g.show_in_list && (props.loading || g.has_values !== false)
	);
});

function groupText(row, group) {
	const vals = row.values?.[group.key] || [];
	if (vals.length) {
		const labels = vals.slice(0, 2).map((v) => v.label);
		const more = vals.length - labels.length;
		return more > 0 ? `${labels.join(", ")} +${more}` : labels.join(", ");
	}
	return group.empty_means_all && group.empty_label ? group.empty_label : "";
}

const docColumns = computed(() => {
	const base = props.groups.filter(
		(group) =>
			group.kind === "filter" &&
			group.level !== "Page" &&
			group.show_in_list &&
			group.key !== props.activeBy &&
			(group.selected || []).length !== 1
	);
	if (props.rows.length <= 1) return base;
	return base.filter(
		(group) => new Set(props.rows.map((row) => groupText(row, group))).size > 1
	);
});

function metaText(row) {
	return docColumns.value
		.map((group) => groupText(row, group))
		.filter(Boolean)
		.join(" · ");
}

const primaryIcon = computed(() => props.activeFacet?.icon || "lucide-folder");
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
				<Skeleton class="mt-2 h-3 w-1/2 rounded-4" />
				<Skeleton class="mt-4 h-3 w-3/4 rounded-4" />
				<div class="mt-auto flex gap-1.5">
					<Skeleton class="h-5 w-20 rounded-full" />
					<Skeleton class="h-5 w-16 rounded-full" />
				</div>
			</div>
		</template>

		<button
			v-for="row in rows"
			v-else
			:key="row.name"
			type="button"
			class="group flex h-full min-w-0 flex-col gap-3 rounded-5 border border-outline-gray-1 bg-surface-base p-4 text-left outline-none transition-[transform,border-color,box-shadow,background-color] duration-150 ease-out-strong hover:border-outline-gray-2 hover:shadow-sm active:scale-[0.985] active:bg-surface-gray-1 active:shadow-none motion-reduce:transform-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
			@click="emit('select', row)"
		>
			<div class="min-w-0">
				<div class="flex items-start gap-2">
					<span
						:class="primaryIcon"
						class="mt-0.5 size-4 shrink-0 text-ink-gray-5"
						aria-hidden="true"
					/>
					<p
						class="min-w-0 flex-1 line-clamp-2 text-base-medium text-ink-gray-9"
						:title="row.label"
					>
						{{ row.label }}
					</p>
					<span
						class="lucide-chevron-right mt-0.5 size-4 shrink-0 text-ink-gray-4 opacity-0 transition-[opacity,transform] duration-150 ease-out-strong group-hover:translate-x-0.5 group-hover:opacity-100 motion-reduce:transform-none"
						aria-hidden="true"
					/>
				</div>
				<p
					v-if="row.subtitle && !hideSubtitle"
					class="mt-1 line-clamp-2 pl-6 text-xs text-ink-gray-5"
					:title="row.subtitle"
				>
					{{ row.subtitle }}
				</p>
			</div>

			<div class="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-ink-gray-6">
				<span v-if="showProjectCount">
					<strong class="font-semibold text-ink-gray-9">{{
						format(row.project_count)
					}}</strong>
					{{ row.project_count === 1 ? "project" : "projects" }}
				</span>
				<span v-if="showDocumentCount">
					<strong class="font-semibold text-ink-gray-9">{{
						format(row.document_count)
					}}</strong>
					{{ row.document_count === 1 ? "doc" : "docs" }}
				</span>
				<span>
					<strong class="font-semibold text-ink-gray-9">{{
						format(row.page_count)
					}}</strong>
					{{ row.page_count === 1 ? "page" : "pages" }}
				</span>
				<span
					v-if="row.modified"
					class="ml-auto text-ink-gray-5"
					:title="dayjsLocal(row.modified).format('D MMM YYYY, HH:mm')"
				>
					{{ dayjsLocal(row.modified).fromNow() }}
				</span>
			</div>

			<div
				v-if="metaText(row) || (showTags && (row.tags || []).length)"
				class="mt-auto space-y-1.5"
			>
				<p
					v-if="metaText(row)"
					class="truncate text-xs text-ink-gray-5"
					:title="metaText(row)"
				>
					{{ metaText(row) }}
				</p>
				<HomeTagBadges
					v-if="showTags && (row.tags || []).length"
					:tags="row.tags"
					:max-visible="2"
				/>
			</div>
		</button>
	</div>
</template>
