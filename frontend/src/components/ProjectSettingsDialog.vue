<script setup>
import { computed, ref, watch } from "vue";
import { Button, Dialog, ErrorMessage, FormControl, toast, useCall, useDoc } from "frappe-ui";
import CategoryField from "@/components/categories/CategoryField.vue";
import { sameValues, useCategoryFilters } from "@/data/categoryFilters";
import { errorText } from "@/utils/format";

const open = defineModel("open", { type: Boolean, default: false });
const props = defineProps({
	name: { type: String, required: true },
});
const emit = defineEmits(["saved"]);

const project = useDoc({ doctype: "Wikify Project", name: props.name });
const filters = useCategoryFilters();
const projectFilters = computed(() =>
	(filters.data || []).filter((filter) => filter.set_on_project)
);
const savedDefaults = useCall({
	url: "/api/v2/method/wikify.api.categories.get_values",
	method: "GET",
	params: { doctype: "Wikify Project", name: props.name },
});

// Model override picker — blank means "use the site default" (Wikify Settings → built-in).
const agentModels = useCall({
	url: "/api/v2/method/wikify.api.agent.get_agent_models",
	method: "GET",
	immediate: true,
});
const modelOptions = computed(() => [
	{ label: "Site default", value: "" },
	...(agentModels.data || []).map((m) => ({ label: m, value: m })),
]);

// Local editable copy, seeded once the doc arrives (and re-seeded after a save reload).
const form = ref(formValues({}));
const defaults = ref({});

function formValues(doc) {
	return {
		project_name: doc.project_name || "",
		description: doc.description || "",
		context_prompt: doc.context_prompt || "",
		agent_model: doc.agent_model || "",
		archived: doc.status === "Archived",
	};
}

watch(
	[() => project.doc, open],
	([doc, isOpen]) => {
		if (doc && isOpen) form.value = formValues(doc);
	},
	{ immediate: true }
);
watch(
	[() => savedDefaults.data, open],
	([saved, isOpen]) => {
		if (saved && isOpen) defaults.value = { ...saved.values };
	},
	{ immediate: true }
);

const save = useCall({
	url: "/api/v2/method/wikify.api.projects.update_project",
	method: "POST",
	immediate: false,
	onSuccess() {
		project.reload();
		savedDefaults.reload();
		open.value = false;
		emit("saved");
		toast.success("Project settings saved");
	},
});

function changedDefaults() {
	return Object.fromEntries(
		Object.entries(defaults.value).filter(
			([filter, values]) => !sameValues(values, savedDefaults.data.values[filter])
		)
	);
}

function submit() {
	if (!form.value.project_name.trim()) return;
	const changed = changedDefaults();
	const sameForm = JSON.stringify(form.value) === JSON.stringify(formValues(project.doc));
	if (sameForm && !Object.keys(changed).length) {
		open.value = false;
		return;
	}
	save.submit({
		name: props.name,
		project_name: form.value.project_name,
		description: form.value.description,
		context_prompt: form.value.context_prompt,
		agent_model: form.value.agent_model,
		status: form.value.archived ? "Archived" : "Active",
		defaults: changed,
	});
}
</script>

<template>
	<Dialog v-model:open="open" title="Project settings" size="xl" @close="save.reset()">
		<template #default>
			<div class="flex flex-col gap-5">
				<FormControl
					v-model="form.project_name"
					label="Project name"
					type="text"
					required
				/>

				<FormControl v-model="form.description" label="Description" type="textarea" />

				<div>
					<FormControl
						v-model="form.context_prompt"
						label="Context prompt"
						type="textarea"
						:rows="8"
						placeholder="e.g. This is a surgical manual. Prefer British spelling. Always say 'anaesthesia', never 'anesthesia'."
					/>
					<p class="mt-1.5 text-p-sm text-ink-gray-5">
						Passed to every AI step (cleanup, re-parse, page planning) and the
						assistant. Steer terminology, audience, and house style. Blank is fine.
					</p>
				</div>

				<div>
					<FormControl
						v-model="form.agent_model"
						label="Agent model"
						type="select"
						:options="modelOptions"
					/>
					<p class="mt-1.5 text-p-sm text-ink-gray-5">
						Optional per-project override for the assistant model. "Site default" uses
						the model set in Wikify Settings.
					</p>
				</div>

				<section v-if="projectFilters.length" aria-labelledby="project-categories-heading">
					<h3 id="project-categories-heading" class="text-base-semibold text-ink-gray-8">
						Categories
					</h3>
					<p class="mt-1.5 text-p-sm text-ink-gray-5">
						New documents start with these values. Existing documents do not change.
					</p>
					<div
						v-if="savedDefaults.data"
						class="mt-4 grid gap-x-6 gap-y-5 sm:grid-cols-2"
					>
						<CategoryField
							v-for="filter in projectFilters"
							:key="filter.name"
							v-model="defaults[filter.name]"
							:filter="filter"
							:reload-filters="filters.reload"
						/>
					</div>
					<p v-else-if="savedDefaults.error" class="mt-4 text-p-sm text-ink-red-6">
						{{ errorText(savedDefaults.error, "Could not load the categories") }}
					</p>
				</section>

				<FormControl
					v-model="form.archived"
					label="Archive this project"
					type="checkbox"
				/>

				<ErrorMessage
					:message="save.error && errorText(save.error, 'Could not save the settings')"
				/>
			</div>
		</template>

		<template #actions>
			<Button
				variant="solid"
				theme="gray"
				label="Save"
				:loading="save.loading"
				:disabled="!form.project_name.trim()"
				@click="submit"
			/>
		</template>
	</Dialog>
</template>
