<script setup>
import { computed, onMounted, ref } from "vue";
import {
	Badge,
	Button,
	Dropdown,
	SettingsBody,
	SettingsHeader,
	Switch,
	TabButtons,
	call,
	dialog,
	toast,
} from "frappe-ui";
import { List, ListCell, ListHeader, ListHeaderCell, ListRow, ListRows } from "frappe-ui/list";
import SettingRow from "@/components/settings/SettingRow.vue";
import { useIsMobile } from "@/composables/useMediaQuery";
import { useAdminFilters, useCategoryFilters } from "@/data/categoryFilters";

const filters = useAdminFilters();
const sharedFilters = useCategoryFilters();
onMounted(() => filters.reload());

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
const toReview = computed(() =>
	(filters.data || []).flatMap((filter) => filter.values.filter((value) => value.needs_review))
);
const rows = computed(() =>
	[...(active.value?.values || [])].sort(
		(a, b) => b.documents - a.documents || a.label.localeCompare(b.label)
	)
);
const isMobile = useIsMobile();
const columns = computed(() =>
	isMobile.value
		? ["minmax(0,1fr)", "6rem", "2.5rem"]
		: ["minmax(0,1fr)", "6.5rem", "6rem", "2.5rem"]
);
const lower = (text) => text.toLowerCase();
const documents = (count) => `${count} ${count === 1 ? "document" : "documents"}`;

async function run(method, args) {
	const path = method.startsWith("/") ? method : `wikify.api.categories.${method}`;
	try {
		const result = await call(path, args);
		await Promise.all([filters.reload(), sharedFilters.reload()]);
		return result;
	} catch (error) {
		const message = (error.messages || []).join(" ").replace(/<[^>]+>/g, "");
		throw new Error(message || "Something went wrong. Try again.");
	}
}

async function runWithToast(method, args, success) {
	try {
		await run(method, args);
		toast.success(success);
	} catch (error) {
		toast.error(error.message);
	}
}

function keep(value) {
	runWithToast("keep", { category: value.name }, `Kept ${value.label}`);
}

function rename(value) {
	dialog.prompt({
		title: `Rename ${value.label}`,
		fields: [{ name: "label", label: "Name", required: true, defaultValue: value.label }],
		confirmLabel: "Rename",
		onConfirm: ({ values }) => run("rename", { category: value.name, label: values.label }),
	});
}

function merge(value) {
	const targets = filters.data
		.find((filter) => filter.name === value.filter)
		.values.filter((other) => other.name !== value.name)
		.map((other) => ({ label: other.label, value: other.name }));
	if (!targets.length) {
		toast.info(`${value.filter} has no other value to merge into.`);
		return;
	}
	dialog.prompt({
		title: `Merge ${value.label}`,
		message: `Its ${documents(value.documents)} move to the value you pick, then ${
			value.label
		} is removed.`,
		fields: [
			{
				name: "into",
				label: "Merge into",
				type: "select",
				required: true,
				options: targets,
			},
		],
		confirmLabel: "Merge",
		onConfirm: async ({ values }) => {
			await run("merge", { category: value.name, into: values.into });
			const into = targets.find((target) => target.value === values.into);
			toast.success(`Merged ${value.label} into ${into.label}`);
		},
	});
}

function remove(value) {
	dialog.danger({
		title: `Remove ${value.label}?`,
		message: `It is taken off ${documents(value.documents)}. The documents stay.`,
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
		onConfirm: ({ values }) =>
			run("/api/v2/document/Wikify Category", {
				filter: filter.name,
				label: values.label,
				added_by: "User",
			}),
	});
}

function saveFilter(values) {
	return run("save_filter", { name: active.value.name, values });
}

async function toggle(field, on) {
	try {
		await saveFilter({ [field]: on ? 1 : 0 });
	} catch (error) {
		toast.error(error.message);
	}
}

function editFilter() {
	const filter = active.value;
	dialog.prompt({
		title: `Edit ${filter.label}`,
		fields: [
			{ name: "label", label: "Name", required: true, defaultValue: filter.label },
			{
				name: "plural_label",
				label: "Plural name",
				description: "Used in the Home numbers.",
				defaultValue: filter.plural_label,
			},
			{
				name: "icon",
				label: "Icon",
				description: "A lucide icon class, such as lucide-building-2.",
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
				name: "empty_label",
				label: "When empty, show",
				defaultValue: filter.empty_label,
			},
			{
				name: "allow_multiple",
				label: "More than one value per document",
				type: "checkbox",
				defaultValue: Boolean(filter.allow_multiple),
			},
		],
		confirmLabel: "Save",
		onConfirm: async ({ values }) => {
			activeName.value = await saveFilter({
				...values,
				allow_multiple: values.allow_multiple ? 1 : 0,
			});
		},
	});
}

function deleteFilter() {
	const filter = active.value;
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
		message: "A filter groups documents, like Department or Campus. It shows on Home.",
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
	try {
		const count = await run("sort_existing", {});
		if (count)
			toast.success(`Sorting ${documents(count)}. Each one shows the step on its Overview.`);
		else toast.info("Wikify has sorted every document already.");
	} catch (error) {
		toast.error(error.message);
	}
}

const actions = (value) => [
	{ label: "Rename", icon: "lucide-pencil", onClick: () => rename(value) },
	{ label: "Merge into", icon: "lucide-merge", onClick: () => merge(value) },
	{ label: "Remove", icon: "lucide-trash-2", theme: "red", onClick: () => remove(value) },
];

const SWITCHES = [
	{
		field: "ai_can_add",
		title: "Wikify can add new values",
		info: "New values wait for review at the top of this tab. Off: Wikify only picks from the list.",
	},
	{ field: "show_in_list", title: "Show in the Home list", info: "A column in the Home list." },
	{
		field: "show_in_numbers",
		title: "Show in the Home numbers",
		info: "A count in the strip at the top of Home.",
	},
];
</script>

<template>
	<SettingsHeader title="Categories">
		<template #actions>
			<Button icon-left="lucide-plus" label="New filter" @click="newFilter" />
		</template>
	</SettingsHeader>
	<SettingsBody>
		<div v-if="active" class="space-y-8">
			<section v-if="toReview.length" class="space-y-3">
				<div>
					<h3 class="flex items-center gap-2 text-base-semibold text-ink-gray-8">
						<span
							class="lucide-sparkles size-4 text-ink-violet-8"
							aria-hidden="true"
						/>
						Created by Wikify
					</h3>
					<p class="mt-1 text-p-sm text-ink-gray-5">
						Wikify made these while reading PDFs. Keep them, merge them into a value
						you already have, or remove them.
					</p>
				</div>
				<div
					class="divide-y divide-outline-gray-1 rounded-lg border border-outline-gray-1"
				>
					<div
						v-for="value in toReview"
						:key="value.name"
						class="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3"
					>
						<div class="min-w-0 flex-1 basis-52">
							<div class="flex items-center gap-2">
								<span class="truncate text-base text-ink-gray-8">{{
									value.label
								}}</span>
								<Badge :label="value.filter" theme="gray" variant="subtle" />
							</div>
							<p class="mt-1 truncate text-sm text-ink-gray-5">
								<template v-if="value.created_from_title">
									From {{ value.created_from_title }} ·
								</template>
								{{ documents(value.documents) }}
							</p>
						</div>
						<div class="flex gap-2">
							<Button label="Keep" icon-left="lucide-check" @click="keep(value)" />
							<Button variant="ghost" label="Merge" @click="merge(value)" />
							<Button
								variant="ghost"
								theme="red"
								label="Remove"
								@click="remove(value)"
							/>
						</div>
					</div>
				</div>
			</section>

			<section class="space-y-4">
				<div class="overflow-x-auto">
					<TabButtons
						:model-value="active.name"
						:options="tabs"
						@update:model-value="activeName = $event"
					/>
				</div>
				<div class="flex items-start gap-3">
					<p class="min-w-0 flex-1 text-p-sm text-ink-gray-6">
						{{ active.description || "No description yet." }}
					</p>
					<Button
						v-if="!active.values.length"
						variant="ghost"
						theme="red"
						label="Delete filter"
						@click="deleteFilter"
					/>
					<Button label="Edit filter" icon-left="lucide-pencil" @click="editFilter" />
				</div>
				<div class="divide-y divide-outline-gray-1">
					<SettingRow
						v-for="item in SWITCHES"
						:key="item.field"
						:title="item.title"
						:info="item.info"
						:label-for="`filter-${item.field}`"
					>
						<Switch
							:id="`filter-${item.field}`"
							:model-value="Boolean(active[item.field])"
							@update:model-value="toggle(item.field, $event)"
						/>
					</SettingRow>
				</div>

				<List v-if="rows.length" :columns="columns" :row-height="44">
					<ListHeader>
						<ListHeaderCell>Name</ListHeaderCell>
						<ListHeaderCell v-if="!isMobile">Added by</ListHeaderCell>
						<ListHeaderCell class="justify-end">Documents</ListHeaderCell>
						<ListHeaderCell />
					</ListHeader>
					<ListRows :items="rows" row-key="name" v-slot="{ item }">
						<ListRow>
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
								<span class="flex items-center gap-1.5 text-sm text-ink-gray-7">
									<span
										:class="
											item.added_by === 'Wikify'
												? 'lucide-sparkles text-ink-violet-8'
												: 'lucide-user'
										"
										class="size-3.5 shrink-0"
										aria-hidden="true"
									/>
									{{ item.added_by === "Wikify" ? "Wikify" : "You" }}
								</span>
							</ListCell>
							<ListCell class="justify-end">
								<span class="text-sm tabular-nums text-ink-gray-7">
									{{ item.documents }}
								</span>
							</ListCell>
							<ListCell class="justify-end">
								<Dropdown :options="actions(item)">
									<Button
										variant="ghost"
										icon="lucide-ellipsis"
										:aria-label="`Actions for ${item.label}`"
									/>
								</Dropdown>
							</ListCell>
						</ListRow>
					</ListRows>
				</List>
				<p v-else class="py-8 text-center text-sm text-ink-gray-5">
					No {{ lower(active.label) }} values yet.
				</p>
				<Button
					variant="subtle"
					icon-left="lucide-plus"
					:label="`Add ${lower(active.label)}`"
					@click="addValue"
				/>
			</section>

			<section class="divide-y divide-outline-gray-1 border-t border-outline-gray-1 pt-2">
				<SettingRow
					title="Sort existing documents"
					info="Wikify picks values for each document it has not sorted yet, one at a time. Values you set stay."
				>
					<Button label="Sort" icon-left="lucide-sparkles" @click="sortExisting" />
				</SettingRow>
			</section>
		</div>
	</SettingsBody>
</template>
