<script setup>
import { computed, ref, watch } from "vue";
import { Button, Dialog, ErrorMessage, FormControl, toast, useCall, useDoc } from "frappe-ui";
import CategoryField from "@/components/categories/CategoryField.vue";
import { linksByFilter, sameValues, useCategoryFilters } from "@/data/categoryFilters";

const open = defineModel("open", { type: Boolean, default: false });
const props = defineProps({
	name: { type: String, required: true },
});
const emit = defineEmits(["saved"]);

const project = useDoc({ doctype: "Wikify Project", name: props.name });
const filters = useCategoryFilters();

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
const form = ref({
	project_name: "",
	description: "",
	context_prompt: "",
	agent_model: "",
	archived: false,
	categories: {},
});

watch(
	[() => project.doc, open],
	([doc, isOpen]) => {
		if (!doc || !isOpen) return;
		form.value = {
			project_name: doc.project_name || "",
			description: doc.description || "",
			context_prompt: doc.context_prompt || "",
			agent_model: doc.agent_model || "",
			archived: doc.status === "Archived",
			categories: linksByFilter(doc.categories),
		};
	},
	{ immediate: true }
);

const save = useCall({
	url: "/api/v2/method/wikify.api.projects.update_project",
	method: "POST",
	immediate: false,
	onSuccess() {
		project.reload();
		open.value = false;
		emit("saved");
		toast.success("Project settings saved");
	},
});

const setValues = useCall({
	url: "/api/v2/method/wikify.api.categories.set_values",
	method: "POST",
	immediate: false,
});

async function saveCategories() {
	const saved = linksByFilter(project.doc.categories);
	for (const [filter, values] of Object.entries(form.value.categories)) {
		if (sameValues(values, saved[filter])) continue;
		await setValues.submit({ doctype: "Wikify Project", name: props.name, filter, values });
		if (setValues.error) return false;
	}
	return true;
}

async function submit() {
	if (!form.value.project_name.trim()) return;
	if (!(await saveCategories())) return;
	save.submit({
		name: props.name,
		project_name: form.value.project_name,
		description: form.value.description,
		context_prompt: form.value.context_prompt,
		agent_model: form.value.agent_model,
		status: form.value.archived ? "Archived" : "Active",
	});
}
</script>

<template>
	<Dialog
		v-model:open="open"
		title="Project settings"
		size="xl"
		@close="
			save.reset();
			setValues.reset();
		"
	>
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

				<section v-if="filters.data?.length" class="flex flex-col gap-4">
					<h3 class="text-base font-semibold text-ink-gray-8">Categories</h3>
					<CategoryField
						v-for="filter in filters.data"
						:key="filter.name"
						v-model="form.categories[filter.name]"
						:filter="filter"
						description="Documents in this project get these values unless they set their own."
					/>
				</section>

				<FormControl
					v-model="form.archived"
					label="Archive this project"
					type="checkbox"
				/>

				<ErrorMessage :message="setValues.error?.message || save.error?.message" />
			</div>
		</template>

		<template #actions>
			<Button
				variant="solid"
				theme="gray"
				label="Save"
				:loading="setValues.loading || save.loading"
				:disabled="!form.project_name.trim()"
				@click="submit"
			/>
		</template>
	</Dialog>
</template>
