<script setup>
import { computed, ref } from "vue";
import { useScroll } from "@vueuse/core";
import {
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
import { useIsMobile } from "@/composables/useMediaQuery";
import { useCategoryFilters } from "@/data/categoryFilters";
import { addValueLabel, promptCategoryValue } from "@/utils/addCategoryValue";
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
const rows = computed(() =>
	[...(active.value?.values || [])].sort(
		(a, b) => b.documents - a.documents || a.label.localeCompare(b.label)
	)
);
const columns = computed(() =>
	isMobile.value ? ["minmax(0,1fr)", "5rem", "2.5rem"] : ["minmax(0,1fr)", "6rem", "2.5rem"]
);
const lower = (text) => text.toLowerCase();
const isPageFilter = computed(() => active.value?.level === "Page");
const projectNote = (text) => (active.value.set_on_project ? ` ${text}` : "");
const itemLabel = (count) => {
	const singular = isPageFilter.value ? "page" : "document";
	return `${count} ${count === 1 ? singular : `${singular}s`}`;
};

const changed = ref(null);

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
				  } to the value you pick. Then ${value.label} is removed.`
				: `No ${singular} uses ${value.label}, so it is just removed.`) +
			projectNote("Project defaults move too."),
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
	const singular = isPageFilter.value ? "page" : "document";
	dialog.danger({
		title: `Remove ${value.label}?`,
		message:
			(value.documents
				? `It is taken off ${itemLabel(value.documents)}. No ${singular} is deleted.`
				: `No ${singular} uses it.`) +
			projectNote("Projects that use it as a default lose it."),
		confirmLabel: "Remove",
		onConfirm: () => run("remove", { category: value.name }),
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
		fields: [{ name: "label", label: "Name", required: true, placeholder: "Audience" }],
		confirmLabel: "Add filter",
		onConfirm: async ({ values }) => {
			activeName.value = await run("save_filter", {
				values: { label: values.label },
			});
		},
	});
}

const actions = (value) => [
	{ label: "Rename", icon: "lucide-pencil", onClick: () => rename(value) },
	{ label: "Merge into", icon: "lucide-merge", onClick: () => merge(value) },
	{ label: "Remove", icon: "lucide-trash-2", theme: "red", onClick: () => remove(value) },
];
</script>

<template>
	<SettingsHeader
		title="Filters"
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

		<div v-else-if="active" class="pt-4 [contain:inline-size]">
			<section class="space-y-4" aria-labelledby="filters-heading">
				<div class="flex min-h-7 items-center gap-2">
					<h3 id="filters-heading" class="text-base-semibold text-ink-gray-8">
						All filters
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
							<ListHeaderCell class="justify-end">{{
								isPageFilter ? "Pages" : "Documents"
							}}</ListHeaderCell>
							<ListHeaderCell />
						</ListHeader>
						<ListRows :items="rows" row-key="name" v-slot="{ item }">
							<ListRow :class="item.name === changed && 'row-changed'">
								<ListCell>
									<span class="truncate text-base text-ink-gray-8">{{
										item.label
									}}</span>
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
						:label="addValueLabel(active)"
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
						:label="addValueLabel(active)"
						@click="addValue"
					/>
				</div>
			</section>
		</div>
	</SettingsBody>
</template>

<style scoped>
.row-changed {
	animation: row-changed 1200ms cubic-bezier(0.23, 1, 0.32, 1);
}
@keyframes row-changed {
	from {
		background-color: rgb(var(--surface-gray-3));
	}
}
</style>
