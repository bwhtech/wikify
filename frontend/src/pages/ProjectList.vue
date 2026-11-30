<script setup>
import { computed, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import {
	Badge,
	Button,
	Dialog,
	ErrorMessage,
	FormControl,
	Skeleton,
	useCall,
	useList,
} from "frappe-ui";
import { List, ListCell, ListHeader, ListHeaderCell, ListRow, ListRows } from "frappe-ui/list";
import AppPageHeader from "@/components/AppPageHeader.vue";
import { useIsMobile } from "@/composables/useMediaQuery";
import { actionButtonProps } from "@/utils/actionButton";
import { clear as clearAgentContext } from "@/data/agentContext";

const router = useRouter();
const isMobile = useIsMobile();

// Global landing — the agent opens with no default attachment here.
onMounted(clearAgentContext);

// Default "Uncategorized" is pinned first through the is_default ordering.
const projects = useList({
	doctype: "Wikify Project",
	fields: ["name", "project_name", "description", "status", "is_default", "import_count"],
	orderBy: "is_default desc, project_name asc",
	limit: 100,
});

// Archived projects are hidden by default; toggle reveals them (the seeded "Uncategorized"
// default is never archivable, so it always shows).
const showArchived = ref(false);
const visibleProjects = computed(() =>
	(projects.data || []).filter((p) => showArchived.value || p.status !== "Archived")
);
const archivedCount = computed(
	() => (projects.data || []).filter((p) => p.status === "Archived").length
);

const showNew = ref(false);
const route = useRoute();

watch(
	() => route.query.new,
	(isNew) => {
		if (!isNew) return;
		showNew.value = true;
		const { new: _, ...query } = route.query;
		router.replace({ query });
	},
	{ immediate: true }
);
const newName = ref("");
const newDescription = ref("");

const createProject = useCall({
	url: "/api/v2/method/wikify.api.projects.create_project",
	method: "POST",
	immediate: false,
	onSuccess(name) {
		resetNew();
		showNew.value = false;
		router.push({ name: "ProjectDetail", params: { name } });
	},
});

function create() {
	if (!newName.value.trim()) return;
	createProject.submit({ project_name: newName.value, description: newDescription.value });
}

function resetNew() {
	newName.value = "";
	newDescription.value = "";
	createProject.reset();
}

// A row of identical bars reads as a progress bar; cycling widths gives it a ragged edge.
const SKELETON_WIDTHS = ["w-40", "w-28", "w-48", "w-32", "w-24"];
</script>

<template>
	<div>
		<AppPageHeader>
			<h1 class="text-md text-ink-gray-9">Projects</h1>
			<template #actions>
				<div class="flex shrink-0 items-center gap-2 pl-2">
					<Button
						v-if="archivedCount"
						variant="ghost"
						theme="gray"
						v-bind="
							actionButtonProps(
								isMobile,
								'lucide-archive',
								showArchived ? 'Hide archived' : `Show archived (${archivedCount})`
							)
						"
						@click="showArchived = !showArchived"
					/>
					<Button
						variant="solid"
						theme="gray"
						v-bind="actionButtonProps(isMobile, 'lucide-plus', 'New Project')"
						@click="showNew = true"
					/>
				</div>
			</template>
		</AppPageHeader>

		<div class="body-container pt-5 pb-40">
			<div
				v-if="!projects.loading && visibleProjects.length === 0"
				class="flex flex-col items-center justify-center gap-3 py-16 text-center"
			>
				<div class="rounded-full bg-surface-gray-2 p-3 text-ink-gray-5">
					<span class="lucide-folder size-6" aria-hidden="true" />
				</div>
				<p class="text-base text-ink-gray-7">No projects yet</p>
				<p class="text-sm text-ink-gray-5">Create a project, then upload PDFs into it.</p>
				<Button
					variant="solid"
					theme="gray"
					icon-left="lucide-plus"
					label="New Project"
					class="mt-2"
					@click="showNew = true"
				/>
			</div>

			<List
				v-else
				class="list-row-px-3"
				:row-height="44"
				:columns="['minmax(0,1fr)', '7rem']"
			>
				<ListHeader>
					<ListHeaderCell>Project</ListHeaderCell>
					<ListHeaderCell class="justify-end">Documents</ListHeaderCell>
				</ListHeader>
				<template v-if="projects.loading && !projects.data">
					<ListRow v-for="row in 5" :key="row" aria-hidden="true">
						<ListCell>
							<Skeleton
								class="h-3.5 rounded"
								:class="SKELETON_WIDTHS[row % SKELETON_WIDTHS.length]"
							/>
						</ListCell>
						<ListCell class="justify-end">
							<Skeleton class="h-3.5 w-8 rounded" />
						</ListCell>
					</ListRow>
				</template>
				<ListRows v-else :items="visibleProjects" row-key="name" v-slot="{ item }">
					<ListRow :to="{ name: 'ProjectDetail', params: { name: item.name } }">
						<ListCell>
							<div class="flex min-w-0 items-center gap-2.5">
								<span
									class="lucide-folder size-4 shrink-0 text-ink-gray-5"
									aria-hidden="true"
								/>
								<div class="min-w-0">
									<div class="flex min-w-0 items-center gap-2">
										<p class="truncate text-base text-ink-gray-8">
											{{ item.project_name }}
										</p>
										<Badge
											v-if="item.is_default"
											label="Default"
											theme="gray"
											variant="subtle"
											size="sm"
										/>
										<Badge
											v-else-if="item.status === 'Archived'"
											label="Archived"
											theme="orange"
											variant="subtle"
											size="sm"
										/>
									</div>
									<p class="truncate text-sm text-ink-gray-5">
										{{ item.description || "No description" }}
									</p>
								</div>
							</div>
						</ListCell>
						<ListCell class="justify-end">
							<span class="text-base tabular-nums text-ink-gray-7">
								{{ item.import_count || 0 }}
							</span>
						</ListCell>
					</ListRow>
				</ListRows>
			</List>
		</div>

		<Dialog v-model:open="showNew" title="New Project" @close="resetNew">
			<template #default>
				<div class="space-y-4">
					<FormControl
						v-model="newName"
						label="Project name"
						type="text"
						placeholder="e.g. Nephrology Manuals"
					/>
					<FormControl
						v-model="newDescription"
						label="Description"
						type="textarea"
						placeholder="Short blurb shown in the project list (optional)"
					/>
					<ErrorMessage :message="createProject.error?.message" />
				</div>
			</template>
			<template #actions>
				<Button
					variant="solid"
					theme="gray"
					label="Create"
					:loading="createProject.loading"
					:disabled="!newName.trim()"
					@click="create"
				/>
			</template>
		</Dialog>
	</div>
</template>
