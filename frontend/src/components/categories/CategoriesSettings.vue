<script setup>
import { computed, onMounted, ref } from "vue";
import { useScroll } from "@vueuse/core";
import {
	Badge,
	Button,
	Dropdown,
	Select,
	SettingsBody,
	SettingsHeader,
	TabButtons,
	Tooltip,
	call,
	dialog,
	toast,
	useCall,
} from "frappe-ui";
import { List, ListCell, ListHeader, ListHeaderCell, ListRow, ListRows } from "frappe-ui/list";
import SettingRow from "@/components/settings/SettingRow.vue";
import { useIsMobile } from "@/composables/useMediaQuery";
import { useAdminFilters, useCategoryFilters } from "@/data/categoryFilters";

const REVIEW_PREVIEW = 3;
const ICONS = [
	["Building", "lucide-building-2"],
	["Map pin", "lucide-map-pin"],
	["Tag", "lucide-tag"],
	["File", "lucide-file-text"],
	["Book", "lucide-book-open"],
	["Users", "lucide-users"],
	["Graduation cap", "lucide-graduation-cap"],
	["Briefcase", "lucide-briefcase"],
	["Calendar", "lucide-calendar"],
	["Globe", "lucide-globe"],
	["Shield", "lucide-shield"],
	["Layers", "lucide-layers"],
].map(([label, value]) => ({ label, value, icon: value }));
const FLAGS = ["allow_multiple", "ai_can_add", "show_in_list", "show_in_numbers"];

const filters = useAdminFilters();
const sharedFilters = useCategoryFilters();
onMounted(() => filters.reload());
const unsorted = useCall({
	url: "/api/v2/method/wikify.api.categories.unsorted_count",
	method: "GET",
});

const body = ref(null);
const { y: scrollTop } = useScroll(computed(() => body.value?.viewportElement));

const isMobile = useIsMobile();
const activeName = ref(null);
const active = computed(
	() => filters.data?.find((filter) => filter.name === activeName.value) || filters.data?.[0]
);
const tabs = computed(() =>
	(filters.data || []).map((filter) => ({
		label: filter.label,
		value: filter.name,
		iconLeft: filter.icon,
	}))
);
const filterLabel = (name) => filters.data?.find((filter) => filter.name === name)?.label || name;
const toReview = computed(() =>
	(filters.data || []).flatMap((filter) => filter.values.filter((value) => value.needs_review))
);
const showAllReview = ref(false);
const reviewOpen = ref(true);
const size = computed(() => (isMobile.value ? "md" : "sm"));
const reviewEnabled = computed(() => (filters.data || []).some((filter) => filter.ai_can_add));
const visibleReview = computed(() =>
	showAllReview.value ? toReview.value : toReview.value.slice(0, REVIEW_PREVIEW)
);
const hiddenReviewCount = computed(() => toReview.value.length - visibleReview.value.length);
const reviewItems = computed(() =>
	visibleReview.value.flatMap((value, index, list) =>
		index && list[index - 1].filter === value.filter
			? [{ key: value.name, value }]
			: [
					{ key: `group:${value.filter}`, group: filterLabel(value.filter) },
					{ key: value.name, value },
			  ]
	)
);
const sourceOf = (value) =>
	value.created_from_title?.toLowerCase() === value.label.toLowerCase()
		? null
		: value.created_from_title;
const rows = computed(() =>
	[...(active.value?.values || [])].sort(
		(a, b) => b.documents - a.documents || a.label.localeCompare(b.label)
	)
);
const columns = computed(() =>
	isMobile.value
		? ["minmax(0,1fr)", "5rem", "2.5rem"]
		: ["minmax(0,1fr)", "6.5rem", "6rem", "2.5rem"]
);
const lower = (text) => text.toLowerCase();
const documents = (count) => `${count} ${count === 1 ? "document" : "documents"}`;
const usage = (count) => (count ? documents(count) : "Not used yet");

const pending = ref(new Set());
const keepingAll = ref(false);
const sorting = ref(false);
const changed = ref(null);

function serverMessage(error) {
	const html = (error.messages || []).join(" ");
	return new DOMParser().parseFromString(html, "text/html").body.textContent.trim();
}

function reloadAll() {
	return Promise.all([filters.reload(), sharedFilters.reload(), unsorted.reload()]);
}

async function run(method, args) {
	const path = method.startsWith("/") ? method : `wikify.api.categories.${method}`;
	try {
		const result = await call(path, args);
		await reloadAll();
		return result;
	} catch (error) {
		throw new Error(serverMessage(error) || "Something went wrong. Try again.");
	}
}

function flash(name) {
	changed.value = null;
	requestAnimationFrame(() => (changed.value = name));
}

async function keep(value) {
	pending.value.add(value.name);
	try {
		await run("keep", { category: value.name });
	} catch (error) {
		toast.error(error.message);
	} finally {
		pending.value.delete(value.name);
	}
}

function keepAll() {
	dialog.confirm({
		title: `Keep all ${toReview.value.length} values?`,
		message: "Each one joins its filter. You can still rename, merge or remove it later.",
		confirmLabel: "Keep all",
		onConfirm: async () => {
			keepingAll.value = true;
			try {
				const count = await run("keep_all", {});
				toast.success(`Kept ${count} ${count === 1 ? "value" : "values"}`);
			} finally {
				keepingAll.value = false;
			}
		},
	});
}

function rename(value) {
	dialog.prompt({
		title: `Rename ${value.label}`,
		fields: [{ name: "label", label: "Name", required: true, defaultValue: value.label }],
		confirmLabel: "Rename",
		onConfirm: async ({ values }) => {
			await run("rename", { category: value.name, label: values.label });
			flash(value.name);
		},
	});
}

function merge(value) {
	const targets = filters.data
		.find((filter) => filter.name === value.filter)
		.values.filter((other) => other.name !== value.name)
		.map((other) => ({ label: other.label, value: other.name }));
	if (!targets.length) {
		toast.info(`${filterLabel(value.filter)} has no other value to merge into.`);
		return;
	}
	dialog.prompt({
		title: `Merge ${value.label}`,
		message: value.documents
			? `${
					value.documents === 1
						? "Its document moves"
						: `Its ${value.documents} documents move`
			  } to the value you pick. Then ${value.label} is removed.`
			: `No document uses ${value.label}, so it is just removed.`,
		fields: [
			{
				name: "into",
				label: "Merge into",
				type: "combobox",
				required: true,
				placeholder: "Pick a value",
				options: targets,
			},
		],
		confirmLabel: "Merge",
		onConfirm: async ({ values }) => {
			await run("merge", { category: value.name, into: values.into });
			flash(values.into);
		},
	});
}

function remove(value) {
	dialog.danger({
		title: `Remove ${value.label}?`,
		message: value.documents
			? `It is taken off ${documents(value.documents)}. No document is deleted.`
			: "No document uses it.",
		confirmLabel: "Remove",
		onConfirm: () => run("remove", { category: value.name }),
	});
}

function addValue() {
	const filter = active.value;
	dialog.prompt({
		title: `New ${lower(filter.label)}`,
		fields: [{ name: "label", label: "Name", required: true }],
		confirmLabel: "Add",
		onConfirm: async ({ values }) => {
			const created = await run("/api/v2/document/Wikify Category", {
				filter: filter.name,
				label: values.label,
				added_by: "User",
			});
			flash(created?.name);
		},
	});
}

function editFilter() {
	const filter = active.value;
	const icons = ICONS.some((icon) => icon.value === filter.icon)
		? ICONS
		: [{ label: filter.icon, value: filter.icon, icon: filter.icon }, ...ICONS];
	dialog.prompt({
		title: `Edit ${filter.label}`,
		size: "lg",
		fields: [
			{ name: "label", label: "Name", required: true, defaultValue: filter.label },
			{
				name: "icon",
				label: "Icon",
				type: "combobox",
				options: icons,
				defaultValue: filter.icon,
			},
			{
				name: "description",
				label: "Description",
				type: "textarea",
				description: "Wikify reads this when it picks values.",
				defaultValue: filter.description || "",
			},
			{
				name: "ai_can_add",
				label: "Wikify can add new values",
				type: "checkbox",
				description:
					"New values wait for review. When off, Wikify only picks from this list.",
				defaultValue: Boolean(filter.ai_can_add),
			},
			{
				name: "allow_multiple",
				label: "More than one value per document",
				type: "checkbox",
				defaultValue: Boolean(filter.allow_multiple),
			},
			{
				name: "show_in_list",
				label: "Show as a column in the Home list",
				type: "checkbox",
				defaultValue: Boolean(filter.show_in_list),
			},
			{
				name: "show_in_numbers",
				label: "Show a count at the top of Home",
				type: "checkbox",
				defaultValue: Boolean(filter.show_in_numbers),
			},
			{
				name: "plural_label",
				label: "Plural name",
				description: "Used in the counts at the top of Home.",
				defaultValue: filter.plural_label,
			},
			{
				name: "empty_label",
				label: "Label when a document has none",
				placeholder: "Not set",
				defaultValue: filter.empty_label,
			},
		],
		confirmLabel: "Save",
		onConfirm: async ({ values }) => {
			for (const flag of FLAGS) values[flag] = values[flag] ? 1 : 0;
			activeName.value = await run("save_filter", { name: filter.name, values });
		},
	});
}

function deleteFilter() {
	const filter = active.value;
	if (filter.values.length) {
		toast.info("Remove or merge its values first.");
		return;
	}
	dialog.danger({
		title: `Delete ${filter.label}?`,
		message: "The filter has no values, so no document changes.",
		confirmLabel: "Delete",
		onConfirm: async () => {
			await run("delete_filter", { name: filter.name });
			activeName.value = null;
		},
	});
}

function newFilter() {
	dialog.prompt({
		title: "New filter",
		message: "Groups documents on Home, like Department or Campus.",
		fields: [
			{ name: "label", label: "Name", required: true, placeholder: "Audience" },
			{
				name: "ai_can_add",
				label: "Wikify can add new values",
				type: "checkbox",
				defaultValue: true,
			},
		],
		confirmLabel: "Add filter",
		onConfirm: async ({ values }) => {
			activeName.value = await run("save_filter", {
				values: { label: values.label, ai_can_add: values.ai_can_add ? 1 : 0 },
			});
		},
	});
}

async function sortExisting() {
	sorting.value = true;
	try {
		const count = await run("sort_existing", {});
		if (count) toast.success(`Sorting ${documents(count)}. Progress shows on each Overview.`);
	} catch (error) {
		toast.error(error.message);
	} finally {
		await unsorted.reload();
		sorting.value = false;
	}
}

const actions = (value, { inTray = false } = {}) => {
	const options = [
		...(value.needs_review && !inTray
			? [{ label: "Keep", icon: "lucide-check", onClick: () => keep(value) }]
			: []),
		{ label: "Rename", icon: "lucide-pencil", onClick: () => rename(value) },
		{ label: "Merge into", icon: "lucide-merge", onClick: () => merge(value) },
		{ label: "Remove", icon: "lucide-trash-2", theme: "red", onClick: () => remove(value) },
	];
	const source = sourceOf(value);
	return source ? [{ group: `From ${source}`, options }] : options;
};
</script>

<template>
	<SettingsHeader
		title="Categories"
		class="border-b pb-4 transition-colors duration-200 max-sm:hidden"
		:class="scrollTop > 0 ? 'border-outline-gray-1' : 'border-transparent'"
	/>
	<SettingsBody ref="body">
		<div v-if="filters.loading && !filters.data" class="pt-4" aria-busy="true">
			<div class="space-y-3">
				<div class="h-5 w-24 animate-pulse rounded bg-surface-gray-3" />
				<div class="h-8 w-96 max-w-full animate-pulse rounded bg-surface-gray-3" />
				<div v-for="n in 3" :key="n" class="h-9 animate-pulse rounded bg-surface-gray-3" />
			</div>
		</div>

		<div
			v-else-if="filters.error && !filters.data"
			class="flex flex-col items-center py-16 text-center"
			role="alert"
		>
			<span class="lucide-cloud-off size-6 text-ink-gray-4" aria-hidden="true" />
			<h3 class="mt-3 text-base-semibold text-ink-gray-8">Could not load categories</h3>
			<p class="mt-1 max-w-xs text-balance text-p-sm text-ink-gray-5">
				{{ serverMessage(filters.error) || "Check your connection, then try again." }}
			</p>
			<Button
				:size="size"
				class="mt-4"
				label="Try again"
				icon-left="lucide-rotate-cw"
				:loading="filters.loading"
				@click="filters.reload()"
			/>
		</div>

		<div
			v-else-if="filters.data && !filters.data.length"
			class="flex flex-col items-center py-16 text-center"
		>
			<span class="lucide-tags size-6 text-ink-gray-4" aria-hidden="true" />
			<h3 class="mt-3 text-base-semibold text-ink-gray-8">No filters yet</h3>
			<p class="mt-1 max-w-xs text-balance text-p-sm text-ink-gray-5">
				A filter groups documents, like Department or Campus.
			</p>
			<Button
				:size="size"
				class="mt-4"
				variant="solid"
				icon-left="lucide-plus"
				label="New filter"
				@click="newFilter"
			/>
		</div>

		<div v-else-if="active" class="pt-4 [contain:inline-size]">
			<Transition name="review-section" mode="out-in" appear>
				<section
					v-if="toReview.length"
					class="grid grid-cols-[minmax(0,1fr)] grid-rows-[1fr]"
					aria-labelledby="review-heading"
				>
					<div
						class="min-h-0 min-w-0 transition-[padding] duration-200 motion-reduce:transition-none"
						:class="isMobile && !reviewOpen ? 'pb-6' : 'pb-10'"
					>
						<div class="flex items-center gap-2 max-sm:min-h-11 sm:h-7">
							<h3
								id="review-heading"
								class="flex min-w-0 flex-1 self-stretch text-base-semibold text-ink-gray-8"
							>
								<component
									:is="isMobile ? 'button' : 'span'"
									class="flex items-center gap-2 text-left"
									v-bind="
										isMobile
											? {
													type: 'button',
													'aria-expanded': reviewOpen,
													'aria-controls': 'review-body',
											  }
											: {}
									"
									@click="isMobile && (reviewOpen = !reviewOpen)"
								>
									<span
										class="lucide-sparkles size-4 text-ink-violet-8"
										aria-hidden="true"
									/>
									To review
									<span class="inline-grid [&>*]:col-start-1 [&>*]:row-start-1">
										<Transition name="count">
											<Badge
												:key="toReview.length"
												class="tabular-nums"
												:label="String(toReview.length)"
												theme="violet"
												variant="subtle"
											/>
										</Transition>
									</span>
									<span
										v-if="isMobile"
										class="lucide-chevron-down size-4 text-ink-gray-5 transition-transform duration-200 motion-reduce:transition-none"
										:class="reviewOpen && 'rotate-180'"
										aria-hidden="true"
									/>
								</component>
							</h3>
							<Button
								:size="size"
								v-if="toReview.length > 1 && (!isMobile || reviewOpen)"
								variant="ghost"
								label="Keep all"
								:disabled="pending.size > 0"
								:loading="keepingAll"
								@click="keepAll"
							/>
						</div>
						<div
							id="review-body"
							class="grid grid-cols-[minmax(0,1fr)] transition-[grid-template-rows] duration-200 ease-[cubic-bezier(0.77,0,0.175,1)] motion-reduce:transition-none"
							:class="
								!isMobile || reviewOpen ? 'grid-rows-[1fr]' : 'grid-rows-[0fr]'
							"
							:inert="isMobile && !reviewOpen"
						>
							<div class="min-h-0 overflow-hidden">
								<p class="mt-1 text-p-sm text-ink-gray-5">
									Wikify added these while reading PDFs.
								</p>
								<TransitionGroup
									tag="ul"
									name="review-row"
									class="relative mt-3 overflow-hidden rounded-lg bg-surface-gray-1 p-1 dark:ring-1 dark:ring-inset dark:ring-outline-gray-2"
								>
									<template
										v-for="{ key, group, value } in reviewItems"
										:key="key"
									>
										<li
											v-if="group"
											role="presentation"
											class="px-3 pb-1 pt-4 text-sm-medium text-ink-gray-6 first:pt-2"
										>
											{{ group }}
										</li>
										<li
											v-else
											class="flex w-full items-center gap-2 rounded-md py-2 pl-3 pr-1"
											:class="value.name === changed && 'row-changed'"
										>
											<div class="min-w-0 flex-1">
												<p
													class="text-base-medium [overflow-wrap:anywhere] max-sm:line-clamp-2 sm:truncate text-ink-gray-8"
												>
													{{ value.label }}
												</p>
												<p
													class="mt-0.5 truncate text-sm tabular-nums text-ink-gray-5"
												>
													{{ usage(value.documents) }}
												</p>
											</div>
											<Button
												:size="size"
												label="Keep"
												icon-left="lucide-check"
												:loading="pending.has(value.name)"
												:disabled="keepingAll"
												@click="keep(value)"
											/>
											<Dropdown
												:options="actions(value, { inTray: true })"
												align="end"
											>
												<template #group-label="{ group }">
													<span
														class="max-w-56 truncate sm:max-w-72"
														:title="group.group"
														>{{ group.group }}</span
													>
												</template>
												<Button
													:size="size"
													variant="ghost"
													icon="lucide-ellipsis"
													:label="`More actions for ${value.label}`"
													:disabled="
														keepingAll || pending.has(value.name)
													"
												/>
											</Dropdown>
										</li>
									</template>
								</TransitionGroup>
								<div
									v-if="hiddenReviewCount > 0 || showAllReview"
									class="mt-2 flex items-center"
								>
									<Button
										:size="size"
										variant="ghost"
										:icon-left="
											showAllReview
												? 'lucide-chevron-up'
												: 'lucide-chevron-down'
										"
										:label="
											showAllReview
												? 'Show less'
												: `Show ${hiddenReviewCount} more`
										"
										@click="showAllReview = !showAllReview"
									/>
								</div>
							</div>
						</div>
					</div>
				</section>
				<div
					v-else-if="reviewEnabled"
					class="grid grid-cols-[minmax(0,1fr)] grid-rows-[1fr]"
				>
					<div class="min-h-0 min-w-0 pb-10">
						<p class="flex items-center gap-2 text-p-sm text-ink-gray-5">
							<span class="lucide-circle-check size-4" aria-hidden="true" />
							All caught up. New values from Wikify show up here.
						</p>
					</div>
				</div>
			</Transition>

			<section class="space-y-4" aria-labelledby="filters-heading">
				<div class="flex min-h-7 items-center gap-2">
					<h3 id="filters-heading" class="text-base-semibold text-ink-gray-8">
						Filters
					</h3>
					<Button
						:size="size"
						class="ml-auto"
						variant="ghost"
						icon-left="lucide-plus"
						label="New filter"
						@click="newFilter"
					/>
				</div>
				<div class="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-1 gap-y-4">
					<Select
						v-if="isMobile"
						class="w-full"
						:size="size"
						:model-value="active.name"
						:options="tabs"
						@update:model-value="activeName = $event"
					/>
					<div v-else class="col-span-2 overflow-x-auto">
						<TabButtons
							:model-value="active.name"
							:options="tabs"
							@update:model-value="activeName = $event"
						/>
					</div>
					<p class="pr-2 text-p-sm text-ink-gray-6 max-sm:order-last max-sm:col-span-2">
						{{ active.description || "No description yet." }}
					</p>
					<div class="flex items-center justify-end gap-1">
						<Button
							:size="size"
							variant="ghost"
							label="Edit"
							icon-left="lucide-settings-2"
							@click="editFilter"
						/>
						<Tooltip
							:text="
								active.values.length
									? 'Remove or merge its values first'
									: undefined
							"
						>
							<span class="inline-flex">
								<Button
									:size="size"
									variant="ghost"
									icon="lucide-trash-2"
									:label="`Delete ${active.label} filter`"
									:disabled="!isMobile && active.values.length > 0"
									:aria-disabled="
										isMobile && active.values.length > 0 ? 'true' : undefined
									"
									:class="isMobile && active.values.length > 0 && 'opacity-50'"
									@click="deleteFilter"
								/>
							</span>
						</Tooltip>
					</div>
				</div>

				<template v-if="rows.length">
					<List :columns="columns" :row-height="44">
						<ListHeader>
							<ListHeaderCell>Name</ListHeaderCell>
							<ListHeaderCell v-if="!isMobile">Added by</ListHeaderCell>
							<ListHeaderCell class="justify-end">Documents</ListHeaderCell>
							<ListHeaderCell />
						</ListHeader>
						<ListRows :items="rows" row-key="name" v-slot="{ item }">
							<ListRow :class="item.name === changed && 'row-changed'">
								<ListCell>
									<span class="truncate text-base text-ink-gray-8">{{
										item.label
									}}</span>
									<Badge
										v-if="item.needs_review"
										label="New"
										theme="violet"
										variant="subtle"
										class="ml-2"
									/>
								</ListCell>
								<ListCell v-if="!isMobile">
									<span
										class="flex min-w-0 items-center gap-1.5 text-sm text-ink-gray-7"
									>
										<span
											:class="
												item.added_by === 'Wikify'
													? 'lucide-sparkles text-ink-violet-8'
													: 'lucide-user'
											"
											class="size-3.5 shrink-0"
											aria-hidden="true"
										/>
										<span class="truncate">{{
											item.added_by === "Wikify"
												? "Wikify"
												: item.added_by_name
										}}</span>
									</span>
								</ListCell>
								<ListCell class="justify-end">
									<span class="text-sm tabular-nums text-ink-gray-7">
										{{ item.documents }}
									</span>
								</ListCell>
								<ListCell class="justify-end">
									<Dropdown :options="actions(item)" align="end">
										<template #group-label="{ group }">
											<span
												class="max-w-56 truncate sm:max-w-72"
												:title="group.group"
												>{{ group.group }}</span
											>
										</template>
										<Button
											:size="size"
											variant="ghost"
											icon="lucide-ellipsis"
											:label="`More actions for ${item.label}`"
										/>
									</Dropdown>
								</ListCell>
							</ListRow>
						</ListRows>
					</List>
					<Button
						:size="size"
						variant="subtle"
						icon-left="lucide-plus"
						:label="`Add ${lower(active.label)}`"
						@click="addValue"
					/>
				</template>
				<div
					v-else
					class="flex flex-col items-center gap-3 rounded-lg border border-dashed border-outline-gray-2 py-10"
				>
					<p class="text-sm text-ink-gray-5">No {{ lower(active.label) }} values yet.</p>
					<Button
						:size="size"
						icon-left="lucide-plus"
						:label="`Add ${lower(active.label)}`"
						@click="addValue"
					/>
				</div>
			</section>

			<section
				v-if="unsorted.data || unsorted.error"
				class="mt-10 border-t border-outline-gray-1 pt-6"
			>
				<SettingRow
					:title="
						unsorted.error
							? 'Could not count unsorted documents'
							: 'Unsorted documents'
					"
					info="Wikify picks values for each document it has not sorted yet, one at a time. Values you set stay."
				>
					<Button
						:size="size"
						v-if="unsorted.error"
						variant="ghost"
						icon-left="lucide-rotate-cw"
						label="Try again"
						:loading="unsorted.loading"
						@click="unsorted.reload()"
					/>
					<Button
						:size="size"
						v-else
						:label="`Sort ${documents(unsorted.data)}`"
						icon-left="lucide-sparkles"
						:loading="sorting"
						@click="sortExisting"
					/>
				</SettingRow>
			</section>
		</div>
	</SettingsBody>
</template>

<style scoped>
.review-row-enter-active,
.review-row-leave-active,
.review-row-move {
	transition: opacity 200ms cubic-bezier(0.23, 1, 0.32, 1),
		transform 200ms cubic-bezier(0.23, 1, 0.32, 1);
}
.review-row-leave-active {
	position: absolute;
	inset-inline: 0.25rem;
	transition-duration: 150ms;
}
.review-row-enter-from {
	opacity: 0;
	transform: translateY(4px);
}
.review-row-leave-to {
	opacity: 0;
	transform: translateX(8px);
}
.review-section-enter-active,
.review-section-leave-active {
	overflow: hidden;
	transition: grid-template-rows 250ms cubic-bezier(0.77, 0, 0.175, 1),
		opacity 200ms cubic-bezier(0.23, 1, 0.32, 1);
}
.review-section-enter-from,
.review-section-leave-to {
	grid-template-rows: 0fr;
	opacity: 0;
}
.count-enter-active,
.count-leave-active {
	transition: opacity 150ms cubic-bezier(0.23, 1, 0.32, 1);
}
.count-enter-from,
.count-leave-to {
	opacity: 0;
}
.row-changed {
	animation: row-changed 1200ms cubic-bezier(0.23, 1, 0.32, 1);
}
@keyframes row-changed {
	from {
		background-color: rgb(var(--surface-gray-3));
	}
}
@media (prefers-reduced-motion: reduce) {
	.review-row-enter-from,
	.review-row-leave-to {
		transform: none;
	}
	.review-row-move {
		transition: none;
	}
	.review-section-enter-active,
	.review-section-leave-active {
		transition: opacity 200ms ease;
	}
}
</style>
