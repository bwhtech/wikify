<script setup>
import { onMounted, onUnmounted, ref } from "vue";
import { Badge, Dropdown, Progress, Skeleton, toast, useList } from "frappe-ui";
import { useDocRooms, useSocket } from "@/socket";
import { usePdfUpload } from "@/composables/usePdfUpload";
import UploadQueue from "@/components/UploadQueue.vue";
import { displayStatus, isActive, statusTheme } from "@/utils/status";
import { confirmDeleteDocument } from "@/utils/deleteDocument";
import { canCreateImport, canDeleteImport } from "@/data/permissions";

const canUpload = canCreateImport();
const canDelete = canDeleteImport();

// Project-scoped document cards, embedded in ProjectDetail. The header + New Document
// button live in the parent; this owns the list body, its empty state, and realtime.
const props = defineProps({
	project: { type: String, required: true },
});

const imports = useList({
	doctype: "Wikify Import",
	fields: [
		"name",
		"import_title",
		"thumbnail",
		"status",
		"stage_progress",
		"started_at",
		"page_count",
		"modified",
	],
	filters: { project: props.project },
	orderBy: "modified desc",
	limit: 50,
});

const socket = useSocket();
function onProgress(payload) {
	const row = imports.data?.find((r) => r.name === payload.import);
	// The reload on wikify_project_imports_changed brings the fields that a finished job set.
	if (!row || (payload.status && !isActive(payload.status))) return;
	row.stage_progress = payload.percent;
	// The job stamps started_at before it sends progress, so the card stops saying Queued.
	row.started_at ||= new Date().toISOString();
	if (payload.status) row.status = payload.status;
}
const reload = () => imports.reload();
const running = () => (imports.data || []).filter((row) => isActive(row.status));
useDocRooms(
	"Wikify Project",
	() => [props.project],
	() => running().length && reload()
);
useDocRooms("Wikify Import", () => running().map((row) => row.name));

// --- Drop zone: drop N PDFs anywhere on the list to import them in one go ------------
const {
	rows: uploadRows,
	busy: uploadBusy,
	error: uploadError,
	addFiles,
	removeRow,
	upload,
	uploadAndStart,
} = usePdfUpload();
// dragenter/dragleave fire per child element, so count them instead of toggling.
const dragDepth = ref(0);

function hasFiles(e) {
	return Array.from(e.dataTransfer?.types || []).includes("Files");
}

function onDragEnter(e) {
	if (!canUpload || !hasFiles(e)) return;
	dragDepth.value += 1;
}

function onDragLeave() {
	if (!canUpload) return;
	dragDepth.value = Math.max(0, dragDepth.value - 1);
}

async function onDrop(e) {
	dragDepth.value = 0;
	if (!canUpload || !hasFiles(e)) return;
	if (!addFiles(e.dataTransfer.files)) return;
	// The project comes from the route, so there's nothing to ask — upload and go.
	const names = await uploadAndStart(props.project);
	if (!names.length) {
		if (uploadError.value) toast.error(uploadError.value);
		return;
	}
	await imports.reload();
	toast.success(names.length === 1 ? "1 document queued" : `${names.length} documents queued`);
}

// A near-miss drop would otherwise make the browser navigate away from the SPA.
function swallowDrop(e) {
	e.preventDefault();
}

onMounted(() => {
	socket?.on("wikify_import_progress", onProgress);
	socket?.on("wikify_project_imports_changed", reload);
	window.addEventListener("dragover", swallowDrop);
	window.addEventListener("drop", swallowDrop);
});
onUnmounted(() => {
	socket?.off("wikify_import_progress", onProgress);
	socket?.off("wikify_project_imports_changed", reload);
	window.removeEventListener("dragover", swallowDrop);
	window.removeEventListener("drop", swallowDrop);
});

const GRID = "grid grid-cols-[repeat(auto-fill,minmax(11rem,1fr))] gap-4";

function fmtDate(d) {
	if (!d) return "";
	return new Date(d.replace(" ", "T")).toLocaleDateString();
}

function pageLabel(row) {
	if (!row.page_count) return "";
	return row.page_count === 1 ? "1 page" : `${row.page_count} pages`;
}

function actions(row) {
	return [
		{
			label: "Delete",
			icon: "lucide-trash-2",
			onClick: () =>
				confirmDeleteDocument({
					title: row.import_title,
					deleteCall: imports.delete,
					params: { name: row.name },
				}),
		},
	];
}
</script>

<template>
	<div
		class="body-container relative pt-5 pb-40"
		@dragenter="onDragEnter"
		@dragover.prevent
		@dragleave="onDragLeave"
		@drop.prevent="onDrop"
	>
		<!-- Drag overlay — pointer-events-none so dragleave still fires underneath -->
		<div
			v-if="dragDepth > 0"
			class="pointer-events-none absolute inset-x-0 top-3 bottom-36 z-10 flex flex-col items-center justify-center gap-2 rounded-md border-2 border-dashed border-outline-gray-3 bg-surface-gray-1"
		>
			<span class="lucide-upload size-6 text-ink-gray-5" aria-hidden="true" />
			<p class="text-base text-ink-gray-7">Drop PDFs to import</p>
			<p class="text-sm text-ink-gray-5">Each becomes its own document</p>
		</div>

		<!-- In-flight uploads from a drop; imports take over as rows once queued -->
		<UploadQueue
			v-if="uploadRows.length"
			:rows="uploadRows"
			:removable="!uploadBusy"
			class="mb-3"
			@remove="removeRow"
			@retry="upload()"
		/>

		<div v-if="imports.loading && !imports.data" :class="GRID">
			<div
				v-for="i in 8"
				:key="i"
				class="overflow-hidden rounded-lg border border-outline-gray-1"
			>
				<Skeleton class="aspect-[4/3] w-full rounded-none" />
				<div class="space-y-2 p-3">
					<Skeleton class="h-4 w-3/4 rounded" />
					<Skeleton class="h-3 w-1/2 rounded" />
				</div>
			</div>
		</div>

		<div
			v-else-if="!imports.loading && (imports.data?.length ?? 0) === 0"
			class="flex flex-col items-center justify-center gap-3 py-16 text-center"
		>
			<div class="rounded-full bg-surface-gray-2 p-3 text-ink-gray-5">
				<span class="lucide-inbox size-6" aria-hidden="true" />
			</div>
			<p class="text-base text-ink-gray-7">No documents yet</p>
		</div>

		<div v-else :class="GRID">
			<div
				v-for="row in imports.data"
				:key="row.name"
				class="group relative overflow-hidden rounded-lg border border-outline-gray-1 bg-surface-white transition-colors hover:border-outline-gray-3"
			>
				<RouterLink
					:to="{ name: 'ImportDetail', params: { name: row.name } }"
					class="block focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
				>
					<div
						class="aspect-[4/3] overflow-hidden border-b border-outline-gray-1 bg-surface-gray-1"
					>
						<img
							v-if="row.thumbnail"
							:src="row.thumbnail"
							alt=""
							loading="lazy"
							class="size-full object-cover object-top"
						/>
						<div
							v-else
							class="flex size-full items-center justify-center text-ink-gray-4"
						>
							<span class="lucide-file-text size-8" aria-hidden="true" />
						</div>
					</div>
					<div class="space-y-1.5 p-3">
						<p class="truncate text-base font-medium text-ink-gray-8">
							{{ row.import_title }}
						</p>
						<div class="flex items-center gap-2">
							<Badge
								:label="displayStatus(row)"
								:theme="statusTheme(displayStatus(row))"
								variant="subtle"
							/>
							<Progress
								v-if="displayStatus(row) === 'Processing'"
								:value="row.stage_progress || 0"
								size="sm"
								class="flex-1"
							/>
						</div>
						<p class="truncate text-sm text-ink-gray-5">
							{{
								[pageLabel(row), fmtDate(row.modified)].filter(Boolean).join(" · ")
							}}
						</p>
					</div>
				</RouterLink>
				<!-- A running job is still writing this document's rows; the server refuses the delete. -->
				<Dropdown
					v-if="canDelete && !isActive(row.status)"
					:options="actions(row)"
					placement="right"
				>
					<button
						class="absolute top-2 right-2 rounded bg-surface-white p-1 text-ink-gray-6 shadow-sm hover:bg-surface-gray-2 [@media(hover:hover)]:opacity-0 group-hover:opacity-100 focus-visible:opacity-100 aria-expanded:opacity-100"
						aria-label="Document actions"
					>
						<span class="lucide-more-horizontal size-4" aria-hidden="true" />
					</button>
				</Dropdown>
			</div>
		</div>
	</div>
</template>
