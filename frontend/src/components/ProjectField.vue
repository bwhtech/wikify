<script setup>
import { computed, ref, watch, watchEffect } from "vue";
import { refDebounced } from "@vueuse/core";
import { Button, Combobox, useCall, useList } from "frappe-ui";
import { useIsTouch } from "@/composables/useMediaQuery";
import { canCreateProject } from "@/data/permissions";
import { errorText } from "@/utils/format";

const MAX_SHOWN = 50;
// The length of a Data field in Frappe.
const MAX_NAME = 140;

const project = defineModel({ type: String, default: "" });
// The option of `project`. The parent keeps it, because a search or the first page of the list can
// leave it out.
const picked = defineModel("option", { type: Object, default: null });
// loading | failed | empty | ready
const state = defineModel("state", { type: String, default: "loading" });
const props = defineProps({
	error: { type: String, default: "" },
	disabled: { type: Boolean, default: false },
});
const isTouch = useIsTouch();
const field = ref(null);
const canCreate = canCreateProject();

const query = ref("");
const typed = computed(() => query.value.trim());
const searched = refDebounced(typed, 200);
const projects = useList({
	doctype: "Wikify Project",
	fields: ["name", "project_name"],
	filters: () => ({
		status: ["!=", "Archived"],
		...(searched.value && { project_name: ["like", `%${searched.value}%`] }),
	}),
	orderBy: "project_name asc",
	limit: MAX_SHOWN,
});

const isSearching = computed(() => searched.value !== typed.value || projects.loading);

const found = computed(() =>
	(projects.data || []).map(({ name, project_name }) => ({ label: project_name, value: name }))
);
const isFound = computed(() => found.value.some(({ value }) => value === project.value));
// The results of a search show the picked project only if it matches.
const isListed = computed(() => isFound.value || !typed.value || isSearching.value);
const options = computed(() => {
	const isMissing = picked.value && isListed.value && !isFound.value;
	const all = isMissing ? [picked.value, ...found.value] : found.value;
	return canCreate ? [...all, createOption.value] : all;
});

const createOption = computed(() => ({
	type: "custom",
	key: "create",
	label: `Create “${typed.value}”`,
	icon: "lucide-plus",
	condition: () => canCreateTyped.value,
	onClick: () => create(typed.value),
}));
// Only after the search, or Enter could create a project that is there already.
const canCreateTyped = computed(() => {
	const isSame = ({ label }) => label.toLowerCase() === typed.value.toLowerCase();
	return (
		!!typed.value &&
		typed.value.length <= MAX_NAME &&
		!isSearching.value &&
		!found.value.some(isSame)
	);
});
const emptyText = computed(() => {
	if (projects.error) return "Could not load projects";
	if (isSearching.value) return "Searching";
	return typed.value ? "No projects found" : "No projects yet. Type a name to create one.";
});

const creation = useCall({
	url: "/api/v2/method/wikify.api.projects.create_project",
	method: "POST",
	immediate: false,
});
const createError = ref("");
const placeholder = computed(() => {
	if (creation.loading) return "Creating the project";
	if (!isListed.value && picked.value) return picked.value.label;
	return state.value === "loading" ? "Loading projects" : "Pick a project";
});

async function create(name) {
	createError.value = "";
	try {
		pick({ label: name, value: await creation.submit({ project_name: name }) });
		projects.reload();
	} catch (failure) {
		// The name of an archived project is taken too, and the list does not show that one.
		createError.value =
			failure.type === "UniqueValidationError"
				? `There is already a project named “${name}”. It can be archived.`
				: errorText(failure, "Could not create the project. Try again.");
	}
	keepFocus();
}

function pick(option) {
	picked.value = { label: option.label, value: option.value };
	project.value = option.value;
	createError.value = "";
}

/** null: the Combobox toggles the picked value off when it is picked again. */
function onPick(value) {
	const option = value && options.value.find((one) => one.value === value);
	if (option) pick(option);
}

function onOpenChange(isOpen) {
	query.value = "";
	if (isOpen) createError.value = "";
	else keepFocus();
}

/** The Combobox drops the focus when its menu closes, or when it is disabled for a moment. */
function keepFocus() {
	// The search box of the menu is removed only after the next render.
	setTimeout(() => {
		if (document.activeElement === document.body) field.value?.focus();
	});
}

watch(found, (all) => {
	if (all.length === 1 && !searched.value && !project.value) pick(all[0]);
});

// A search or a retry clears the data, and the form must not come and go with it.
const isLoaded = ref(false);
const hasFailed = ref(false);
watchEffect(() => {
	if (projects.data) isLoaded.value = true;
	if (projects.error) hasFailed.value = true;
	if (state.value === "ready") return;
	if (isLoaded.value) state.value = projects.data?.length || canCreate ? "ready" : "empty";
	else state.value = hasFailed.value ? "failed" : "loading";
});
</script>

<template>
	<p v-if="state === 'empty'" class="text-p-base text-ink-gray-7">
		There are no projects yet. Ask a Wikify Admin to make one.
	</p>
	<div
		v-else-if="state === 'failed'"
		class="flex items-center justify-between gap-3"
		role="alert"
	>
		<p class="flex items-start gap-2 text-p-sm text-ink-red-7">
			<span class="lucide-circle-alert mt-0.5 size-4 shrink-0" aria-hidden="true" />
			Could not load projects.
		</p>
		<Button
			label="Try again"
			icon-left="lucide-rotate-cw"
			class="touch:h-10"
			:loading="projects.loading"
			@click="projects.reload()"
		/>
	</div>
	<Combobox
		v-else
		ref="field"
		v-model:query="query"
		:model-value="(isListed && project) || null"
		:filterable="isSearching"
		trigger="button"
		label="Project"
		:placeholder="placeholder"
		:options="options"
		:empty-text="emptyText"
		:size="isTouch ? 'lg' : 'sm'"
		:disabled="disabled || creation.loading || state === 'loading'"
		:error="createError || props.error"
		@update:model-value="onPick"
		@update:open="onOpenChange"
	>
		<template #footer>
			<div class="w-[--reka-combobox-trigger-width]">
				<p
					v-if="found.length === MAX_SHOWN"
					class="border-t border-outline-gray-1 px-3 py-2 text-sm text-ink-gray-6"
				>
					Only {{ MAX_SHOWN }} projects are shown. Type to find others.
				</p>
			</div>
		</template>
	</Combobox>
</template>
