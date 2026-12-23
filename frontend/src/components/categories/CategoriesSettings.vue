<script setup>
import { computed, nextTick, ref, watch } from "vue";
import { useScroll } from "@vueuse/core";
import {
	Button,
	Checkbox,
	Dialog,
	Dropdown,
	FormControl,
	Select,
	SettingsBody,
	SettingsHeader,
	TabButtons,
	TextInput,
	call,
	dialog,
	toast,
	useCall,
} from "frappe-ui";
import { List, ListCell, ListHeader, ListHeaderCell, ListRow, ListRows } from "frappe-ui/list";
import { useIsMobile } from "@/composables/useMediaQuery";
import { useAgentChanges } from "@/data/agentChanges";
import { useCategoryFilters } from "@/data/categoryFilters";
import {
	addValueLabel,
	createCategoryValue,
	pluralLabel,
	promptCategoryValue,
	singularLabel,
} from "@/utils/addCategoryValue";
import { serverMessage } from "@/utils/format";

const ICONS = [
	["Building", "lucide-building-2"],
	["Map pin", "lucide-map-pin"],
	["Tag", "lucide-tag"],
	["Tags", "lucide-tags"],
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
const FLAGS = [
	"allow_multiple",
	"show_in_list",
	"show_in_numbers",
	"empty_means_all",
	"set_on_project",
];

const filters = useCall({
	url: "/api/v2/method/wikify.api.categories.get_filters",
	method: "GET",
	params: { with_counts: 1 },
});
const sharedFilters = useCategoryFilters();
useAgentChanges(() => filters.reload());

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
const size = computed(() => (isMobile.value ? "md" : "sm"));

const search = ref("");
const rows = computed(() =>
	[...(active.value?.values || [])].sort(
		(a, b) => b.documents - a.documents || a.label.localeCompare(b.label)
	)
);
const filteredRows = computed(() => {
	const needle = search.value.trim().toLowerCase();
	if (!needle) return rows.value;
	return rows.value.filter((item) => item.label.toLowerCase().includes(needle));
});

const columns = computed(() =>
	isMobile.value
		? ["2.75rem", "minmax(0,1fr)", "5.5rem", "2.5rem"]
		: ["2.25rem", "minmax(0,1fr)", "6rem", "2.5rem"]
);
const isPageFilter = computed(() => active.value?.level === "Page");
const projectNote = (text) => (active.value?.set_on_project ? ` ${text}` : "");
const itemLabel = (count) => {
	const singular = isPageFilter.value ? "page" : "document";
	return `${count} ${count === 1 ? singular : `${singular}s`}`;
};

const changed = ref(null);
const selected = ref([]);
const selectedSet = computed(() => new Set(selected.value));
const selectedItems = computed(() =>
	rows.value.filter((item) => selectedSet.value.has(item.name))
);
const allSelected = computed(
	() =>
		filteredRows.value.length > 0 &&
		filteredRows.value.every((item) => selectedSet.value.has(item.name))
);
const someSelected = computed(
	() => !allSelected.value && filteredRows.value.some((item) => selectedSet.value.has(item.name))
);

const multiMergeOpen = ref(false);
const multiMergeTarget = ref("");
const multiMergeNewLabel = ref("");
const multiMergeBusy = ref(false);

watch(
	() => active.value?.name,
	() => {
		selected.value = [];
		search.value = "";
	}
);

// frappe-ui's Checkbox emits `update:modelValue` twice per change (defineModel + explicit emit),
// so use idempotent setRow / setAllRows instead of toggling.
function setRow(name, checked) {
	if (checked) {
		if (!selectedSet.value.has(name)) selected.value = [...selected.value, name];
	} else if (selectedSet.value.has(name)) {
		selected.value = selected.value.filter((id) => id !== name);
	}
}

function setAllRows(checked) {
	const visibleIds = filteredRows.value.map((item) => item.name);
	if (checked) {
		selected.value = [...new Set([...selected.value, ...visibleIds])];
	} else {
		const drop = new Set(visibleIds);
		selected.value = selected.value.filter((id) => !drop.has(id));
	}
}

function openMultiMerge() {
	if (selectedItems.value.length < 2) return;
	multiMergeTarget.value = selectedItems.value[0].name;
	multiMergeNewLabel.value = "";
	multiMergeOpen.value = true;
	nextTick(() => {
		setTimeout(() => {
			document.getElementById("merge-keep-select")?.focus({ preventScroll: true });
		}, 40);
	});
}

const multiMergeOptions = computed(() => {
	const picked = selectedItems.value;
	const rest = rows.value.filter((v) => !selectedSet.value.has(v.name));
	return [...picked, ...rest].map((v) => ({
		label: `${v.label} (${v.documents})`,
		value: v.name,
	}));
});

const normalizeLabel = (text) => (text || "").replace(/\s+/g, "").toLowerCase();

const resolvedMergeTarget = computed(() => {
	const typed = multiMergeNewLabel.value.trim();
	if (typed) {
		const norm = normalizeLabel(typed);
		const existing = rows.value.find((v) => normalizeLabel(v.label) === norm);
		if (existing) return { name: existing.name, label: existing.label, isNew: false };
		return { name: null, label: typed, isNew: true };
	}
	const picked = rows.value.find((v) => v.name === multiMergeTarget.value);
	return picked ? { name: picked.name, label: picked.label, isNew: false } : null;
});

const mergeTargetLabel = computed(() => resolvedMergeTarget.value?.label || "");

const mergeRemovedItems = computed(() => {
	const targetName = resolvedMergeTarget.value?.name || null;
	return selectedItems.value.filter((v) => v.name !== targetName);
});

const mergeRemovedLabels = computed(() => mergeRemovedItems.value.map((v) => v.label));
const mergeSubjectLower = computed(() => (isPageFilter.value ? "pages" : "documents"));
const mergeRemovedSummary = computed(() => {
	const labels = mergeRemovedLabels.value;
	if (!labels.length) return "";
	if (labels.length === 1) {
		return `${labels[0]} will be removed. Its ${mergeSubjectLower.value} move to`;
	}
	if (labels.length === 2) {
		return `${labels[0]} and ${labels[1]} will be removed. Their ${mergeSubjectLower.value} move to`;
	}
	return `${labels.length} ${mergeUnitPlural.value} will be removed. Their ${mergeSubjectLower.value} move to`;
});

const mergeUnitPlural = computed(() => (active.value ? pluralLabel(active.value) : "values"));
const mergeUnitSingular = computed(() => (active.value ? singularLabel(active.value) : "value"));

async function confirmMultiMerge() {
	if (multiMergeBusy.value || !active.value || !resolvedMergeTarget.value) return;
	multiMergeBusy.value = true;
	try {
		let intoId = resolvedMergeTarget.value.name;
		if (!intoId) {
			intoId = (await createCategoryValue(active.value, resolvedMergeTarget.value.label))
				.name;
		}
		const sources = selected.value.filter((id) => id !== intoId);
		if (!sources.length) {
			toast.info(`Pick another ${mergeUnitSingular.value} to merge into.`);
			return;
		}
		const res = await run("merge_many", { sources, into: intoId });
		multiMergeOpen.value = false;
		selected.value = [];
		flash(intoId);
		toast.success(
			`Merged ${sources.length} ${
				sources.length === 1 ? mergeUnitSingular.value : mergeUnitPlural.value
			} into ${res.target_label}`
		);
	} catch (error) {
		toast.error(error.message || `Could not merge ${mergeUnitPlural.value}.`);
	} finally {
		multiMergeBusy.value = false;
	}
}

function reloadAll() {
	return Promise.all([filters.reload(), sharedFilters.reload()]);
}

async function run(method, args) {
	try {
		const result = await call(`wikify.api.categories.${method}`, args);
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
	const singular = isPageFilter.value ? "page" : "document";
	const plural = isPageFilter.value ? "pages" : "documents";
	dialog.prompt({
		title: `Merge ${value.label}`,
		message:
			(value.documents
				? `${
						value.documents === 1
							? `Its ${singular} moves`
							: `Its ${value.documents} ${plural} move`
				  } to the ${mergeUnitSingular.value} you pick. Then ${value.label} is removed.`
				: `No ${singular} uses ${value.label}, so it is just removed.`) +
			projectNote("Project defaults move too."),
		fields: [
			{
				name: "into",
				label: "Keep",
				type: "combobox",
				required: true,
				placeholder: `Pick a ${mergeUnitSingular.value}`,
				options: targets,
			},
		],
		confirmLabel: "Merge",
		onConfirm: async ({ values }) => {
			await run("merge", { category: value.name, into: values.into });
			selected.value = selected.value.filter((id) => id !== value.name);
			flash(values.into);
		},
	});
}

function remove(value) {
	const singular = isPageFilter.value ? "page" : "document";
	dialog.danger({
		title: `Remove ${value.label}?`,
		message:
			(value.documents
				? `It is taken off ${itemLabel(value.documents)}. No ${singular} is deleted.`
				: `No ${singular} uses it.`) +
			projectNote("Projects that use it as a default lose it."),
		confirmLabel: "Remove",
		onConfirm: async () => {
			await run("remove", { category: value.name });
			selected.value = selected.value.filter((id) => id !== value.name);
		},
	});
}

function addValue() {
	promptCategoryValue({
		filter: active.value,
		onAdded: async (name) => {
			await reloadAll();
			flash(name);
		},
	});
}

function editFilter() {
	const filter = active.value;
	const target = filter.level === "Page" ? "page" : "document";
	const icons = ICONS.some((icon) => icon.value === filter.icon)
		? ICONS
		: [{ label: filter.icon, value: filter.icon, icon: filter.icon }, ...ICONS];
	const fields = [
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
			defaultValue: filter.description || "",
		},
		{
			name: "allow_multiple",
			label: `More than one value per ${target}`,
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
			label: `Label when a ${target} has none`,
			placeholder: "Not set",
			defaultValue: filter.empty_label,
		},
		{
			name: "empty_means_all",
			label: `A ${target} with no value matches every value`,
			type: "checkbox",
			defaultValue: Boolean(filter.empty_means_all),
		},
	];
	if (filter.level !== "Page") {
		fields.push({
			name: "set_on_project",
			label: "Set a default on each project",
			type: "checkbox",
			defaultValue: Boolean(filter.set_on_project),
		});
	}
	dialog.prompt({
		title: `Edit ${filter.label}`,
		size: "lg",
		fields,
		confirmLabel: "Save",
		onConfirm: async ({ values }) => {
			for (const flag of FLAGS) {
				if (flag in values) values[flag] = values[flag] ? 1 : 0;
			}
			activeName.value = await run("save_filter", { name: filter.name, values });
		},
	});
}

function deleteFilter() {
	const filter = active.value;
	if (filter.values.length) {
		toast.info(`Remove or merge its ${pluralLabel(filter)} first.`);
		return;
	}
	dialog.danger({
		title: `Delete ${filter.label}?`,
		message: "This filter has no values, so no page or document changes.",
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
		fields: [{ name: "label", label: "Name", required: true, placeholder: "Audience" }],
		confirmLabel: "Add filter",
		onConfirm: async ({ values }) => {
			activeName.value = await run("save_filter", {
				values: { label: values.label },
			});
		},
	});
}

const filterMenuActions = computed(() => {
	if (!active.value) return [];
	return [
		{ label: `Edit ${active.value.label}`, icon: "lucide-settings-2", onClick: editFilter },
		{
			label: `Delete ${active.value.label}`,
			icon: "lucide-trash-2",
			theme: "red",
			disabled: active.value.values.length > 0,
			onClick: deleteFilter,
		},
	];
});

const actions = (value) => [
	{ label: "Rename", icon: "lucide-pencil", onClick: () => rename(value) },
	{ label: "Merge into", icon: "lucide-merge", onClick: () => merge(value) },
	{ label: "Remove", icon: "lucide-trash-2", theme: "red", onClick: () => remove(value) },
];
</script>

<template>
	<SettingsHeader
		title="Filters"
		class="items-center border-b pb-4 transition-colors duration-200 max-sm:hidden"
		:class="scrollTop > 0 ? 'border-outline-gray-1' : 'border-transparent'"
	>
		<template #actions>
			<Button
				v-if="filters.data?.length"
				size="sm"
				variant="ghost"
				icon-left="lucide-plus"
				label="New filter"
				class="-my-1"
				@click="newFilter"
			/>
		</template>
	</SettingsHeader>
	<SettingsBody ref="body">
		<div v-if="filters.loading && !filters.data" class="pt-4" aria-busy="true">
			<div class="space-y-3">
				<div class="h-8 w-96 max-w-full animate-pulse rounded bg-surface-gray-3" />
				<div
					v-for="n in 4"
					:key="n"
					class="h-10 animate-pulse rounded bg-surface-gray-3"
				/>
			</div>
		</div>

		<div
			v-else-if="filters.error && !filters.data"
			class="flex flex-col items-center py-16 text-center"
			role="alert"
		>
			<span class="lucide-cloud-off size-6 text-ink-gray-4" aria-hidden="true" />
			<h3 class="mt-3 text-base-semibold text-ink-gray-8">Could not load filters</h3>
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
			<span class="lucide-list-filter size-6 text-ink-gray-4" aria-hidden="true" />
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

		<div v-else-if="active" class="pt-3 [contain:inline-size]">
			<section class="space-y-3.5" aria-label="Filters">
				<div v-if="isMobile" class="flex items-center justify-between gap-2">
					<h3 class="text-base-semibold text-ink-gray-9">Filters</h3>
					<Button
						size="md"
						variant="ghost"
						icon-left="lucide-plus"
						label="New filter"
						class="min-h-10"
						@click="newFilter"
					/>
				</div>

				<div class="space-y-3">
					<div v-if="isMobile" class="flex items-center gap-2">
						<Select
							class="settings-mobile-select min-w-0 flex-1"
							size="md"
							:model-value="active.name"
							:options="tabs"
							@update:model-value="activeName = $event"
						/>
						<Dropdown :options="filterMenuActions" align="end">
							<Button
								size="md"
								variant="outline"
								icon="lucide-ellipsis"
								class="min-h-10 min-w-10"
								:label="`Settings for ${active.label}`"
							/>
						</Dropdown>
					</div>
					<div v-else class="overflow-x-auto">
						<TabButtons
							:model-value="active.name"
							:options="tabs"
							@update:model-value="activeName = $event"
						/>
					</div>

					<div class="flex flex-wrap items-center gap-2">
						<p class="min-w-0 flex-1 text-p-sm text-ink-gray-6">
							{{ active.description || "No description yet." }}
						</p>
						<div class="flex shrink-0 items-center gap-1.5">
							<Button
								v-if="rows.length"
								:size="size"
								variant="subtle"
								icon-left="lucide-plus"
								:class="isMobile && 'min-h-10'"
								:label="addValueLabel(active)"
								@click="addValue"
							/>
							<Dropdown v-if="!isMobile" :options="filterMenuActions" align="end">
								<Button
									size="sm"
									variant="ghost"
									icon="lucide-settings-2"
									:label="`Configure ${active.label}`"
								/>
							</Dropdown>
						</div>
					</div>
				</div>

				<TextInput
					v-if="rows.length > 8"
					v-model="search"
					type="search"
					:size="size"
					class="settings-mobile-input"
					:placeholder="`Find ${pluralLabel(active)}`"
					:aria-label="`Find ${pluralLabel(active)}`"
				>
					<template #prefix>
						<span class="lucide-search size-3.5 text-ink-gray-5" aria-hidden="true" />
					</template>
				</TextInput>

				<template v-if="rows.length">
					<div
						v-if="!filteredRows.length"
						class="rounded-lg border border-dashed border-outline-gray-2 py-8 text-center text-sm text-ink-gray-5"
					>
						No {{ pluralLabel(active) }} match “{{ search }}”.
					</div>
					<List v-else :columns="columns" :row-height="isMobile ? 48 : 44">
						<ListHeader :class="isMobile && 'min-h-11'">
							<ListHeaderCell>
								<label
									class="settings-check-hit inline-flex cursor-pointer touch-manipulation items-center justify-center"
									:class="isMobile ? '-ml-2 size-11' : 'size-8'"
								>
									<Checkbox
										:model-value="allSelected"
										:indeterminate="someSelected"
										size="sm"
										class="settings-checkbox"
										:aria-label="`Select all ${pluralLabel(active)}`"
										@update:model-value="setAllRows($event)"
									/>
								</label>
							</ListHeaderCell>
							<ListHeaderCell class="py-0.5 leading-5">Name</ListHeaderCell>
							<ListHeaderCell class="justify-end py-0.5 leading-5">{{
								isPageFilter ? "Pages" : "Documents"
							}}</ListHeaderCell>
							<ListHeaderCell />
						</ListHeader>
						<ListRows :items="filteredRows" row-key="name" v-slot="{ item }">
							<ListRow
								:class="[
									item.name === changed && 'row-changed',
									selectedSet.has(item.name) && 'settings-row-selected',
								]"
							>
								<ListCell>
									<label
										class="settings-check-hit inline-flex cursor-pointer touch-manipulation items-center justify-center"
										:class="isMobile ? '-ml-2 size-11' : 'size-8'"
									>
										<Checkbox
											:model-value="selectedSet.has(item.name)"
											size="sm"
											class="settings-checkbox"
											:aria-label="`Select ${item.label}`"
											@update:model-value="setRow(item.name, $event)"
										/>
									</label>
								</ListCell>
								<ListCell>
									<span
										class="truncate py-0.5 text-base leading-5 text-ink-gray-8"
										>{{ item.label }}</span
									>
								</ListCell>
								<ListCell class="justify-end">
									<span class="text-sm tabular-nums text-ink-gray-7">
										{{ item.documents }}
									</span>
								</ListCell>
								<ListCell class="justify-end">
									<Dropdown :options="actions(item)" align="end">
										<Button
											:size="size"
											variant="ghost"
											icon="lucide-ellipsis"
											:class="isMobile && 'min-h-10 min-w-10'"
											:label="`More actions for ${item.label}`"
										/>
									</Dropdown>
								</ListCell>
							</ListRow>
						</ListRows>
					</List>
				</template>
				<div
					v-else
					class="flex flex-col items-center gap-3 rounded-lg border border-dashed border-outline-gray-2 py-10"
				>
					<p class="text-sm text-ink-gray-5">No {{ pluralLabel(active) }} yet.</p>
					<Button
						:size="size"
						icon-left="lucide-plus"
						:class="isMobile && 'min-h-10'"
						:label="addValueLabel(active)"
						@click="addValue"
					/>
				</div>
			</section>
		</div>
	</SettingsBody>

	<Transition name="bulk-bar">
		<div
			v-if="active && selected.length"
			role="region"
			aria-label="Bulk selection actions"
			class="shrink-0 border-t border-outline-gray-2 bg-surface-gray-1 px-4 py-3 sm:px-[4.4rem]"
		>
			<div class="flex flex-wrap items-center justify-between gap-2">
				<div class="flex min-w-0 items-center gap-2 text-sm leading-5">
					<span class="shrink-0 font-medium text-ink-gray-9">
						{{ selected.length }} selected
					</span>
					<template v-if="selected.length === 1">
						<span aria-hidden="true" class="shrink-0 text-ink-gray-4">·</span>
						<span class="truncate py-0.5 text-ink-gray-5">
							Select another {{ mergeUnitSingular }} to merge
						</span>
					</template>
				</div>
				<div class="flex items-center gap-2">
					<Button
						:size="size"
						variant="ghost"
						label="Clear"
						:class="isMobile && 'min-h-10'"
						@click="selected = []"
					/>
					<Button
						:size="size"
						:variant="selected.length >= 2 ? 'solid' : 'outline'"
						icon-left="lucide-merge"
						:disabled="selected.length < 2"
						:class="isMobile && 'min-h-10'"
						:label="
							selected.length >= 2
								? `Merge ${selected.length} ${mergeUnitPlural}`
								: 'Merge'
						"
						@click="openMultiMerge"
					/>
				</div>
			</div>
		</div>
	</Transition>

	<Dialog
		v-model:open="multiMergeOpen"
		:title="`Merge ${selectedItems.length} ${mergeUnitPlural}`"
		size="md"
	>
		<template #default>
			<form class="space-y-4" @submit.prevent="confirmMultiMerge">
				<FormControl
					id="merge-keep-select"
					v-model="multiMergeTarget"
					label="Keep"
					type="select"
					class="settings-mobile-select"
					:options="multiMergeOptions"
					:disabled="Boolean(multiMergeNewLabel.trim())"
				/>
				<FormControl
					v-model="multiMergeNewLabel"
					:label="`Or name a new ${mergeUnitSingular}`"
					type="text"
					class="settings-mobile-input"
					:placeholder="`Leave blank to keep ${
						mergeTargetLabel || 'the selection above'
					}`"
					@keydown.enter.prevent="confirmMultiMerge"
				/>
				<div v-if="mergeTargetLabel && mergeRemovedLabels.length" class="space-y-1.5">
					<p class="text-p-sm leading-5 text-ink-gray-6">
						{{ mergeRemovedSummary }}
						<strong class="font-medium text-ink-gray-9">{{ mergeTargetLabel }}</strong
						>.{{ projectNote("Project defaults move too.") }}
					</p>
					<p
						v-if="mergeRemovedLabels.length >= 3"
						class="line-clamp-2 text-xs leading-5 text-ink-gray-5"
					>
						Removing: {{ mergeRemovedLabels.join(", ") }}
					</p>
				</div>
			</form>
		</template>
		<template #actions>
			<div class="flex w-full items-center justify-end gap-2">
				<Button
					:size="size"
					variant="outline"
					label="Cancel"
					:class="isMobile && 'min-h-10'"
					@click="multiMergeOpen = false"
				/>
				<Button
					:size="size"
					variant="solid"
					:label="`Merge ${selectedItems.length} ${mergeUnitPlural}`"
					:loading="multiMergeBusy"
					:class="isMobile && 'min-h-10'"
					@click="confirmMultiMerge"
				/>
			</div>
		</template>
	</Dialog>
</template>

<style scoped>
.settings-row-selected {
	background-color: var(--surface-gray-1);
}

.settings-checkbox :deep(input[type="checkbox"]:focus-visible) {
	outline: 2px solid var(--outline-gray-4);
	outline-offset: 2px;
}

.row-changed {
	animation: row-changed 1000ms cubic-bezier(0.23, 1, 0.32, 1);
}
@keyframes row-changed {
	from {
		background-color: var(--surface-gray-3);
	}
}

.bulk-bar-enter-active {
	transition: opacity 150ms cubic-bezier(0.23, 1, 0.32, 1),
		transform 150ms cubic-bezier(0.23, 1, 0.32, 1);
}
.bulk-bar-leave-active {
	transition: opacity 120ms ease-out, transform 120ms ease-out;
}
.bulk-bar-enter-from,
.bulk-bar-leave-to {
	opacity: 0;
	transform: translateY(6px);
}

@media (prefers-reduced-motion: reduce) {
	.row-changed {
		animation: none;
		background-color: var(--surface-gray-2);
	}
	.bulk-bar-enter-active,
	.bulk-bar-leave-active {
		transition: opacity 120ms ease-out;
	}
	.bulk-bar-enter-from,
	.bulk-bar-leave-to {
		transform: none;
	}
}
</style>

<style>
[data-theme="dark"] .settings-row-selected,
.dark .settings-row-selected {
	background-color: var(--surface-gray-2);
}

/* Crisp dark-mode contrast (>= 3:1) for unchecked checkboxes in Settings, matching PageTagsBar. */
[data-theme="dark"] .settings-check-hit input[type="checkbox"]:not(:checked):not(:indeterminate),
.dark .settings-check-hit input[type="checkbox"]:not(:checked):not(:indeterminate) {
	border-color: var(--outline-gray-5);
}

/* Dark-mode indeterminate checkbox: override Tailwind Forms' white dash with a dark dash on
   the inverted white square so partial selection is clearly visible in dark mode. */
[data-theme="dark"] .settings-check-hit input[type="checkbox"]:indeterminate,
.dark .settings-check-hit input[type="checkbox"]:indeterminate {
	appearance: none;
	-webkit-appearance: none;
	background-color: currentColor;
	background-image: url("data:image/svg+xml,%3csvg xmlns='http://www.w3.org/2000/svg' fill='none' viewBox='0 0 16 16'%3e%3cpath stroke='%230F0F0F' stroke-linecap='round' stroke-linejoin='round' stroke-width='2.2' d='M4 8h8'/%3e%3c/svg%3e");
	background-position: 50%;
	background-repeat: no-repeat;
	background-size: 100% 100%;
	border-color: transparent;
}

/* Touch-friendly 40px height and 16px text on mobile inputs/selects (prevents iOS auto-zoom). */
@media (max-width: 639px) {
	.settings-mobile-input input {
		min-height: 2.5rem;
		font-size: 1rem;
	}
	.settings-mobile-select[role="combobox"],
	.settings-mobile-select[data-slot="trigger"],
	.settings-mobile-select button[role="combobox"],
	.settings-mobile-select button[data-slot="trigger"],
	.settings-mobile-select select {
		min-height: 2.5rem;
		height: 2.5rem;
		font-size: 1rem;
	}
}
</style>
