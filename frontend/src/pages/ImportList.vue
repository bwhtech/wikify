<script setup>
import { computed, onMounted, onUnmounted, ref } from "vue";
import { Badge, Button, Dropdown, Progress, Skeleton, toast, useDoctype } from "frappe-ui";
import { useDocRooms, useSocket } from "@/socket";
import { useDocumentList } from "@/composables/useDocumentList";
import { useFileDrop } from "@/composables/useFileDrop";
import { usePdfUpload } from "@/composables/usePdfUpload";
import DocumentToolbar from "@/components/DocumentToolbar.vue";
import DropOverlay from "@/components/DropOverlay.vue";
import UploadQueue from "@/components/UploadQueue.vue";
import { countText, noMatchCopy } from "@/utils/documentFilters";
import { plural, shortDate } from "@/utils/format";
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
const emit = defineEmits(["create"]);

const list = useDocumentList(props.project);
const deleteDocument = useDoctype("Wikify Import").delete;

const isFiltered = computed(() => Boolean(list.shownFilters.search || list.shownFilters.status));
const noMatch = computed(() => noMatchCopy(list.shownFilters));
const isUnknown = computed(() => list.hasFailed && !list.rows.length);
const count = computed(() => {
	if (!list.isLoaded || isUnknown.value) return "";
	return countText({
		shown: list.total,
		total: list.projectTotal,
		isFiltered: isFiltered.value,
	});
});
const showsToolbar = computed(() => (list.isLoaded ? list.projectTotal > 0 : !list.hasFailed));

const moreFailed = computed(() => list.hasFailed && list.isMoreWanted);

const cards = ref(null);
async function loadMore() {
	const shown = list.rows.length;
	await list.loadMore();
	// The button is disabled or gone, so the keyboard goes on from the first new document.
	if (document.activeElement !== document.body) return;
	cards.value?.children[shown]?.querySelector("a").focus({ preventScroll: true });
}

const socket = useSocket();
function onProgress(payload) {
	const row = list.rows.find((r) => r.name === payload.import);
	// The reload on wikify_project_imports_changed brings the other fields that a job sets.
	if (!row || (payload.status && !isActive(payload.status))) return;
	row.stage_progress = payload.percent;
	if (payload.status) row.status = payload.status;
}
const reload = () => list.refresh();
const running = () => list.rows.filter((row) => isActive(row.status));
useDocRooms("Wikify Project", () => [props.project], reload);
useDocRooms("Wikify Import", () => running().map((row) => row.name));

// --- Drop zone: drop N PDFs anywhere on the page to import them in one go ------------
const {
	rows: uploadRows,
	uploading,
	error: startError,
	addFiles,
	removeRow,
	removeRefused,
	upload,
	start,
	startAway,
	sayItGoesOn,
	clearStarted,
	reset,
} = usePdfUpload();

const { dragDepth, dropHandlers } = useFileDrop((files) => addFiles(files) && importUploads(), {
	isAllowed: () => canUpload,
});

// The uploads go on when the user opens another page, where the queue cannot say what failed.
let isGone = false;
onUnmounted(() => {
	isGone = true;
	if (uploading.value) sayItGoesOn();
});

// The cards slide only when this template renders again, and a new error makes the queue higher.
const queueState = computed(() => uploadRows.value.map((row) => row.status).join(" "));

/** The project comes from the route, so there is nothing to ask. */
async function importUploads(id) {
	await upload(id);
	if (!isGone) return startUploaded();
	// The last upload to end reports for all of them.
	if (!uploading.value) await startAway(props.project);
}

async function startUploaded() {
	const names = await start(props.project);
	if (!names.length) {
		if (isGone && startError.value) toast.error(startError.value);
		return;
	}
	// The queue goes only when its documents are there to take its place.
	if (!isGone && (list.search || list.status)) await list.clearFilters();
	await list.refresh();
	clearStarted();
	toast.success(`${plural(names.length, "document")} queued`);
}

onMounted(() => {
	socket?.on("wikify_import_progress", onProgress);
	socket?.on("wikify_project_imports_changed", reload);
});
onUnmounted(() => {
	socket?.off("wikify_import_progress", onProgress);
	socket?.off("wikify_project_imports_changed", reload);
});

// The 11rem columns are too wide for two of them on a phone.
const GRID = "grid grid-cols-2 gap-3 sm:grid-cols-[repeat(auto-fill,minmax(11rem,1fr))] sm:gap-4";

function subtitle(row) {
	const pages = row.page_count ? plural(row.page_count, "page") : "";
	return [pages, shortDate(row.modified)].filter(Boolean).join(" · ");
}

function actions(row) {
	return [
		{
			label: "Delete",
			icon: "lucide-trash-2",
			onClick: () =>
				confirmDeleteDocument({
					title: row.import_title,
					deleteCall: deleteDocument,
					params: { name: row.name },
					onDeleted: reload,
				}),
		},
	];
}
</script>

<template>
	<!-- The page header is 3rem high, the tab bar of a phone 3.625rem plus the home bar. -->
	<div
		class="relative min-h-[--page-height] [--page-height:calc(100dvh-3rem)] max-sm:[--page-height:calc(100dvh-6.625rem-env(safe-area-inset-bottom,0px))]"
		v-on="dropHandlers"
	>
		<div class="pointer-events-none absolute inset-0 z-10">
			<DropOverlay
				:show="dragDepth > 0"
				label="Drop PDFs to import them"
				class="sticky top-0 h-[--page-height] bg-surface-base p-3"
			/>
		</div>

		<div class="body-container pt-5 pb-40">
			<DocumentToolbar
				v-if="showsToolbar"
				v-model:search="list.search"
				v-model:status="list.status"
				:count="count"
				class="mb-4"
			/>

			<div
				v-if="list.hasFailed && list.rows.length && !list.isMoreWanted"
				role="alert"
				class="mb-4 flex items-center justify-between gap-3 rounded-5 border border-outline-red-2 bg-surface-base px-3.5 py-2.5 text-sm text-ink-gray-8"
			>
				<div class="flex min-w-0 items-center gap-2">
					<span
						class="lucide-cloud-off size-4 shrink-0 text-ink-red-7"
						aria-hidden="true"
					/>
					<span class="min-w-0 break-words"
						>Could not update the list. Showing previous results.</span
					>
				</div>
				<Button
					variant="outline"
					label="Try again"
					icon-left="lucide-rotate-cw"
					class="shrink-0 touch:h-10"
					:loading="list.isLoading"
					@click="reload"
				/>
			</div>

			<!-- In-flight uploads from a drop; imports take over as cards once queued -->
			<TransitionGroup
				tag="div"
				class="relative"
				enter-active-class="transition-opacity duration-150 ease-out-strong"
				enter-from-class="opacity-0"
				leave-active-class="absolute inset-x-0 transition-opacity duration-150 ease-out-strong"
				leave-to-class="opacity-0"
				move-class="transition-transform duration-200 ease-out-strong motion-reduce:transition-none"
			>
				<UploadQueue
					v-if="uploadRows.length"
					key="queue"
					:rows="uploadRows"
					:start-error="startError"
					shows-start
					class="mb-5"
					:data-state="queueState"
					@remove="removeRow"
					@remove-refused="removeRefused"
					@retry="importUploads"
					@start="startUploaded"
					@dismiss="reset"
				/>

				<div
					v-if="!list.isLoaded && !list.hasFailed"
					key="loading"
					:class="GRID"
					aria-busy="true"
				>
					<div
						v-for="i in 8"
						:key="i"
						class="overflow-hidden rounded-6 border border-outline-gray-2"
						aria-hidden="true"
					>
						<Skeleton class="aspect-[4/3] w-full rounded-none" />
						<div class="min-h-[5.78rem] space-y-1.5 p-3">
							<Skeleton class="h-4 rounded-4" :class="i % 2 ? 'w-3/4' : 'w-3/5'" />
							<Skeleton class="h-5 w-16 rounded-full" />
							<Skeleton class="h-4 w-1/2 rounded-4" />
						</div>
					</div>
				</div>

				<div
					v-else-if="isUnknown"
					key="error"
					class="flex flex-col items-center py-24 text-center"
					role="alert"
				>
					<span class="lucide-cloud-off size-6 text-ink-gray-4" aria-hidden="true" />
					<h2 class="mt-3 text-base-semibold text-ink-gray-8">
						Could not load documents
					</h2>
					<Button
						class="mt-4 touch:h-10"
						label="Try again"
						icon-left="lucide-rotate-cw"
						:loading="list.isLoading"
						@click="reload"
					/>
				</div>

				<div
					v-else-if="!list.projectTotal && !uploadRows.length"
					key="empty"
					class="flex flex-col items-center py-24 text-center"
				>
					<span class="lucide-file-text size-6 text-ink-gray-4" aria-hidden="true" />
					<h2 class="mt-3 text-base-semibold text-ink-gray-8">No documents yet</h2>
					<template v-if="canUpload">
						<p class="mt-1 max-w-xs text-balance text-p-sm text-ink-gray-6">
							Add a PDF to turn it into wiki pages<span class="touch:hidden"
								>, or drop one here</span
							>.
						</p>
						<Button
							class="mt-4 touch:h-10"
							label="New Document"
							icon-left="lucide-plus"
							@click="emit('create')"
						/>
					</template>
				</div>

				<div
					v-else-if="list.projectTotal && !list.rows.length"
					key="no-match"
					class="flex flex-col items-center py-24 text-center transition-opacity duration-150"
					:class="{ 'opacity-60 delay-150': list.isStale }"
				>
					<span class="lucide-search-x size-6 text-ink-gray-4" aria-hidden="true" />
					<h2 class="mt-3 max-w-full break-words text-base-semibold text-ink-gray-8">
						{{ noMatch.title }}
					</h2>
					<p class="mt-1 max-w-xs text-balance text-p-sm text-ink-gray-6">
						{{ noMatch.hint }}
					</p>
					<Button
						class="mt-4 touch:h-10"
						:label="noMatch.button"
						@click="list.clearFilters()"
					/>
				</div>

				<div
					v-else
					key="cards"
					ref="cards"
					class="transition-opacity duration-150"
					:class="[GRID, { 'opacity-60 delay-150': list.isStale }]"
					:aria-busy="list.isStale"
				>
					<div
						v-for="row in list.rows"
						:key="row.name"
						class="group relative overflow-hidden rounded-6 border border-outline-gray-2 bg-surface-base transition-colors hover:border-outline-gray-3 has-[a:focus-visible]:ring-2 has-[a:focus-visible]:ring-outline-gray-3"
					>
						<RouterLink
							:to="{ name: 'ImportDetail', params: { name: row.name } }"
							class="block h-full active:bg-surface-gray-1 focus-visible:outline-none"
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
								<p
									class="line-clamp-2 text-pretty break-words text-base-medium text-ink-gray-8"
									:title="row.import_title"
								>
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
								<p class="truncate text-sm tabular-nums text-ink-gray-6">
									{{ subtitle(row) }}
								</p>
							</div>
						</RouterLink>
						<!-- A running job is still writing this document's rows; the server refuses the delete. -->
						<Dropdown
							v-if="canDelete && !isActive(row.status)"
							:options="actions(row)"
							align="end"
						>
							<button
								class="absolute top-2 right-2 rounded-4 border border-outline-gray-2 bg-surface-base p-1 text-ink-gray-6 shadow-sm transition-opacity duration-150 after:absolute after:-inset-2 hover:bg-surface-gray-2 [@media(hover:hover)]:opacity-0 group-hover:opacity-100 focus-visible:opacity-100 aria-expanded:opacity-100"
								:aria-label="`Actions for ${row.import_title}`"
							>
								<span class="lucide-more-horizontal size-4" aria-hidden="true" />
							</button>
						</Dropdown>
					</div>
				</div>
			</TransitionGroup>

			<div v-if="list.hasMore" class="mt-5 flex flex-col items-center gap-2">
				<Button
					class="touch:h-10"
					:label="moreFailed ? 'Try again' : 'Load more'"
					:icon-left="moreFailed ? 'lucide-rotate-cw' : undefined"
					:loading="list.isMoreWanted && list.isLoading"
					:disabled="list.isStale"
					@click="loadMore"
				/>
				<p v-if="moreFailed" role="alert" class="text-sm text-ink-red-7">
					Could not load more documents.
				</p>
				<p v-else class="text-sm tabular-nums text-ink-gray-5">
					{{
						countText({ shown: list.rows.length, total: list.total, isFiltered: true })
					}}
				</p>
			</div>
		</div>
	</div>
</template>
