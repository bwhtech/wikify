<script setup>
import { computed, ref } from "vue";
import { useRouter } from "vue-router";
import { Dialog, FormControl, Button, ErrorMessage, toast, useList } from "frappe-ui";
import { usePdfUpload } from "@/composables/usePdfUpload";
import UploadQueue from "@/components/UploadQueue.vue";

const open = defineModel("open", { type: Boolean, default: false });
const props = defineProps({
	project: { type: String, default: "" },
});

const pickedProject = ref("");
const projects = useList({
	doctype: "Wikify Project",
	fields: ["name", "project_name"],
	filters: { status: ["!=", "Archived"] },
	orderBy: "project_name asc",
	limit: 500,
	immediate: !props.project,
});
const projectOptions = computed(() =>
	(projects.data || []).map((project) => ({ label: project.project_name, value: project.name }))
);
const targetProject = computed(() => props.project || pickedProject.value);

const router = useRouter();
const fileInput = ref(null);
const dragging = ref(false);

// One upload path shared with the document list's drop zone.
const {
	rows,
	uploaded,
	busy,
	starting,
	error: startError,
	addFiles,
	removeRow,
	upload,
	start,
	reset: resetQueue,
} = usePdfUpload();

// A single PDF keeps the old flow — editable title, route to the detail page. A batch
// takes filenames as titles and stays put.
const single = computed(() => rows.value.length === 1);
const canStart = computed(
	() =>
		!busy.value &&
		!!targetProject.value &&
		uploaded.value.length > 0 &&
		(!single.value || !!rows.value[0].title)
);

/** Queue the picked/dropped files and start uploading right away. */
function take(fileList) {
	if (!addFiles(fileList)) return;
	upload();
}

function onPick(e) {
	take(e.target.files);
	// Allow re-picking the same file after a remove.
	e.target.value = "";
}

function onDrop(e) {
	dragging.value = false;
	take(e.dataTransfer?.files);
}

async function submit() {
	const wasSingle = single.value;
	const names = await start(targetProject.value);
	if (!names.length) return;
	open.value = false;
	resetQueue();
	if (wasSingle) {
		router.push({ name: "ImportDetail", params: { name: names[0] } });
	} else {
		toast.success(`${names.length} documents queued`);
	}
}
</script>

<template>
	<Dialog
		v-model:open="open"
		:title="rows.length > 1 ? 'New Documents' : 'New Document'"
		@close="resetQueue"
	>
		<template #default>
			<div class="space-y-4">
				<FormControl
					v-if="!project"
					v-model="pickedProject"
					label="Project"
					type="select"
					placeholder="Pick a project"
					:options="projectOptions"
				/>
				<div>
					<span class="mb-1.5 block text-xs text-ink-gray-5">PDFs</span>
					<input
						ref="fileInput"
						type="file"
						accept="application/pdf"
						multiple
						class="hidden"
						@change="onPick"
					/>
					<div
						class="flex flex-col items-center justify-center gap-2 rounded-md border border-dashed px-4 py-6 text-center"
						:class="
							dragging
								? 'border-outline-gray-3 bg-surface-gray-2'
								: 'border-outline-gray-2'
						"
						@dragenter.prevent="dragging = true"
						@dragover.prevent="dragging = true"
						@dragleave="dragging = false"
						@drop.prevent="onDrop"
					>
						<Button
							label="Choose PDFs"
							icon-left="lucide-upload"
							:disabled="busy"
							@click="fileInput?.click()"
						/>
						<p class="text-xs text-ink-gray-5">or drop the files here</p>
					</div>
				</div>

				<UploadQueue
					v-if="rows.length"
					:rows="rows"
					:removable="!busy"
					@remove="removeRow"
					@retry="upload()"
				/>

				<FormControl
					v-if="single"
					v-model="rows[0].title"
					label="Title"
					type="text"
					placeholder="Document title"
				/>

				<ErrorMessage :message="startError" />
			</div>
		</template>

		<template #actions>
			<Button
				variant="solid"
				theme="gray"
				:label="rows.length > 1 ? `Upload (${uploaded.length})` : 'Upload'"
				:loading="starting"
				:disabled="!canStart"
				@click="submit"
			/>
		</template>
	</Dialog>
</template>
