<script setup>
import { computed, ref, watch, watchEffect } from "vue";
import { Button, FormControl, useList } from "frappe-ui";
import { useIsTouch } from "@/composables/useMediaQuery";
import { canCreateProject } from "@/data/permissions";

const project = defineModel({ type: String, default: "" });
// loading | failed | empty | ready
const state = defineModel("state", { type: String, default: "loading" });
defineProps({
	error: { type: String, default: "" },
	disabled: { type: Boolean, default: false },
});
const isTouch = useIsTouch();

const projects = useList({
	doctype: "Wikify Project",
	fields: ["name", "project_name"],
	filters: { status: ["!=", "Archived"] },
	orderBy: "project_name asc",
	limit: 500,
});
const options = computed(() =>
	(projects.data || []).map(({ name, project_name }) => ({ label: project_name, value: name }))
);

watch(
	() => projects.data,
	(rows) => {
		if (rows?.length === 1) project.value = rows[0].name;
	},
	{ immediate: true }
);

// A retry clears the error, and the form must not come and go with it.
const hasFailed = ref(false);
watchEffect(() => {
	if (projects.error) hasFailed.value = true;
	if (projects.data) state.value = projects.data.length ? "ready" : "empty";
	else state.value = hasFailed.value ? "failed" : "loading";
});
</script>

<template>
	<p v-if="state === 'empty'" class="text-p-base text-ink-gray-7">
		There are no projects yet.
		{{ canCreateProject() ? "Create one first." : "Ask a Wikify Admin to make one." }}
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
			class="touch:h-10"
			:loading="projects.loading"
			@click="projects.reload()"
		/>
	</div>
	<FormControl
		v-else
		v-model="project"
		label="Project"
		type="select"
		:placeholder="state === 'loading' ? 'Loading projects' : 'Pick a project'"
		:options="options"
		:size="isTouch ? 'lg' : 'sm'"
		:disabled="disabled || state === 'loading'"
		:error="error"
	/>
</template>
