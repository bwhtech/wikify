<script setup>
import { computed } from "vue";
import { Skeleton, dayjs } from "frappe-ui";
import { List, ListCell, ListHeader, ListHeaderCell, ListRow, ListRows } from "frappe-ui/list";

const props = defineProps({
	pages: { type: Array, default: () => [] },
	groups: { type: Array, default: () => [] },
	loading: { type: Boolean, default: false },
});

const columns = computed(() => props.groups.filter((group) => group.show_in_list));
const widths = computed(() => [
	"minmax(0,2.2fr)",
	...columns.value.map(() => "minmax(0,1fr)"),
	"6.5rem",
]);

function valuesText(page, group) {
	const labels = (page.values[group.key] || []).map((value) => value.label);
	return labels.length ? labels.join(", ") : group.empty_label || "Not set";
}

const SKELETON_WIDTHS = ["w-48", "w-32", "w-56", "w-40", "w-28"];
</script>

<template>
	<div class="overflow-x-auto">
		<List class="list-row-px-3 min-w-[760px]" :columns="widths" :row-height="56">
			<ListHeader>
				<ListHeaderCell>Page</ListHeaderCell>
				<ListHeaderCell v-for="group in columns" :key="group.key">
					{{ group.label }}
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
					class="relative px-3 focus-within:bg-surface-gray-1 sm:rounded-[10px] sm:hover:bg-surface-gray-1"
				>
					<ListCell>
						<div class="min-w-0">
							<a
								:href="`/${item.route}`"
								class="block truncate text-base text-ink-gray-8 outline-none after:absolute after:inset-0 after:content-['']"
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
							class="truncate text-sm text-ink-gray-7"
							:title="valuesText(item, group)"
						>
							{{ valuesText(item, group) }}
						</span>
					</ListCell>
					<ListCell class="justify-end">
						<span
							class="truncate text-sm text-ink-gray-5"
							:title="dayjs(item.modified).format('D MMM YYYY, HH:mm')"
						>
							{{ dayjs(item.modified).fromNow() }}
						</span>
					</ListCell>
				</ListRow>
			</ListRows>
		</List>
	</div>
</template>
