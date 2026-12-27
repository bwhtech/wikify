<script setup>
import { ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { Button, useDoc } from "frappe-ui";
import AppPageHeader from "@/components/AppPageHeader.vue";
import ImportList from "@/pages/ImportList.vue";
import NewImportDialog from "@/components/NewImportDialog.vue";
import ProjectSettingsDialog from "@/components/ProjectSettingsDialog.vue";
import { useIsMobile } from "@/composables/useMediaQuery";
import { HEADER_ICON_CLASS, actionButtonProps } from "@/utils/actionButton";
import { recordRecent } from "@/data/commandPalette";
import { useCurrentProject } from "@/data/currentProject";
import { useCurrentView } from "@/data/currentView";
import { canCreateImport, canWriteProject } from "@/data/permissions";

const props = defineProps({
	name: { type: String, required: true },
});

const isMobile = useIsMobile();

const project = useDoc({ doctype: "Wikify Project", name: props.name });

useCurrentView(() => ({ project: props.name }));
useCurrentProject(() => ({ name: props.name, label: project.doc?.project_name || props.name }));

watch(
	() => project.doc?.project_name,
	(label) => label && recordRecent({ kind: "project", name: props.name, label })
);

const route = useRoute();
const router = useRouter();
const canUpload = canCreateImport();
const canEditProject = canWriteProject();
const showNewImport = ref(false);
const showSettings = ref(false);

// The palette and old links open these dialogs through ?upload=1 / ?settings=1.
watch(
	() => [route.query.upload, route.query.settings],
	([upload, settings]) => {
		if (!upload && !settings) return;
		if (upload && canUpload) showNewImport.value = true;
		if (settings && canEditProject) showSettings.value = true;
		const { upload: _upload, settings: _settings, ...query } = route.query;
		router.replace({ query });
	},
	{ immediate: true }
);
</script>

<template>
	<div>
		<AppPageHeader>
			<div class="flex min-w-0 items-center gap-2">
				<Button
					variant="ghost"
					icon="lucide-arrow-left"
					label="Back to projects"
					tooltip="Back to projects"
					:class="HEADER_ICON_CLASS"
					:route="{ name: 'Projects' }"
				/>
				<nav class="flex min-w-0 items-center gap-1.5 text-base">
					<RouterLink
						:to="{ name: 'Projects' }"
						class="hidden text-ink-gray-5 hover:text-ink-gray-7 sm:block"
						>Projects</RouterLink
					>
					<span class="hidden text-ink-gray-4 sm:block" aria-hidden="true">/</span>
					<h1 class="truncate text-md text-ink-gray-9">
						{{ project.doc?.project_name || name }}
					</h1>
				</nav>
			</div>
			<template #actions>
				<div
					v-if="canUpload || canEditProject"
					class="flex shrink-0 items-center gap-2 pl-2"
				>
					<Button
						v-if="canUpload"
						variant="solid"
						theme="gray"
						v-bind="actionButtonProps(isMobile, 'lucide-plus', 'New Document')"
						@click="showNewImport = true"
					/>
					<Button
						v-if="canEditProject"
						variant="ghost"
						icon="lucide-settings"
						label="Project settings"
						tooltip="Project settings"
						:class="HEADER_ICON_CLASS"
						@click="showSettings = true"
					/>
				</div>
			</template>
		</AppPageHeader>

		<ImportList :project="name" @create="showNewImport = true" />

		<NewImportDialog v-if="canUpload" v-model:open="showNewImport" :project="name" />
		<ProjectSettingsDialog
			v-if="canEditProject"
			v-model:open="showSettings"
			:name="name"
			@saved="project.reload()"
			@deleted="router.replace({ name: 'Projects' })"
		/>
	</div>
</template>
