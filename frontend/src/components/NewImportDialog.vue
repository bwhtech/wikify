<script setup>
import { computed, nextTick, onUnmounted, reactive, ref, shallowRef, watch } from "vue";
import { useRouter } from "vue-router";
import { Button, Dialog, FormControl, dialog, toast } from "frappe-ui";
import { useFileDrop } from "@/composables/useFileDrop";
import { useIsTouch } from "@/composables/useMediaQuery";
import { MAX_TITLE, usePdfUpload } from "@/composables/usePdfUpload";
import { useUploadPreview } from "@/composables/useUploadPreview";
import DropOverlay from "@/components/DropOverlay.vue";
import ProjectField from "@/components/ProjectField.vue";
import UploadQueue from "@/components/UploadQueue.vue";
import { plural } from "@/utils/plural";

const open = defineModel("open", { type: Boolean, default: false });
const props = defineProps({
	project: { type: String, default: "" },
});

const pickedProject = ref("");
const pickedOption = ref(null);
const projectState = ref(props.project ? "ready" : "loading");
const targetProject = computed(() => props.project || pickedProject.value);

const router = useRouter();
const isTouch = useIsTouch();
const form = ref(null);
const fileInput = ref(null);

// Each time the dialog opens it gets a new queue, because the last one can still be at work.
const queue = shallowRef(newQueue());
let current = queue.value;
const rows = computed(() => queue.value.rows);
const usable = computed(() => queue.value.usable);
const importable = computed(() => usable.value.filter((row) => row.status !== "error"));
const canOnlyRetry = computed(() => usable.value.length > 0 && !importable.value.length);

// Import was pressed while files still upload. It starts when the last one is there.
const hold = shallowRef(null);
const isLocked = computed(() => !!hold.value || queue.value.starting);
const canPick = computed(() => ["ready", "loading"].includes(projectState.value));
const canStart = computed(
	() => projectState.value === "ready" && !isLocked.value && importable.value.length > 0
);

const preview = reactive(
	useUploadPreview(
		() => (queue.value.uploading ? [] : importable.value.map((row) => row.uploadId)),
		() => targetProject.value
	)
);
const costText = computed(() => {
	if (!queue.value.uploading) return preview.summary;
	return hold.value ? "" : "The AI cost shows here after the upload.";
});
const copyText = computed(() => {
	const count = preview.copies.length;
	if (!count) return "";
	const pdfs = importable.value.length > 1 ? plural(count, "PDF is", "PDFs are") : "This PDF is";
	return `${pdfs} already in this project.`;
});

// A short list shows the copies on their rows. In a long one they can be out of sight.
const showsCopies = computed(() => copyText.value && importable.value.length > 4);

const { dragDepth } = useFileDrop(take, {
	isAllowed: () => open.value && !isLocked.value && canPick.value,
	anywhere: true,
});

// A single PDF has its own title field. In a batch the title is edited in the row.
const single = computed(() => (usable.value.length === 1 ? usable.value[0] : null));

// Said after the first try to import, not while the user still fills the form.
const showsMissing = ref(false);
const projectError = computed(() =>
	showsMissing.value && !targetProject.value ? "Pick a project." : ""
);
const titleError = computed(() =>
	showsMissing.value && single.value && !single.value.title.trim() ? "Add a title." : ""
);

const startLabel = computed(() =>
	rows.value.length > 1 && importable.value.length
		? `Import ${plural(importable.value.length, "PDF")}`
		: "Import"
);

function newQueue() {
	return reactive(usePdfUpload());
}

/** Closing gives up the uploads, unless an import goes on with them. */
function requestClose() {
	if (isLocked.value || !importable.value.length) {
		open.value = false;
		return;
	}
	dialog.danger({
		title: `Discard ${plural(importable.value.length, "PDF")}?`,
		message: "The import has not started. Wikify deletes what you uploaded here.",
		confirmLabel: "Discard",
		cancelLabel: "Keep",
		onConfirm: () => (open.value = false),
	});
}

watch(open, (isOpen) => {
	if (!isOpen) return leave();
	showsMissing.value = false;
	hold.value = null;
	queue.value = current = newQueue();
});
onUnmounted(leave);

/** The rows stay while the dialog closes, so that it does not change shape on the way out. */
function leave() {
	if (!hold.value) queue.value.cancel();
	else if (current && queue.value.uploading) queue.value.sayItGoesOn();
	current = null;
}

/** Queue the picked/dropped files and start uploading right away. */
function take(fileList) {
	if (queue.value.addFiles(fileList)) queue.value.upload();
}

function onPick(e) {
	take(e.target.files);
	// Allow re-picking the same file after a remove.
	e.target.value = "";
}

/** The user changed their mind about a file, so they also decide again about the import. */
function removeRow(id) {
	if (hold.value) hold.value.isReleased = true;
	hold.value = null;
	queue.value.removeRow(id);
}

async function submit(event) {
	// The second click of a double click on Retry lands here, where Import took its place.
	if (!canStart.value || event.detail > 1) return;
	showsMissing.value = true;
	if (projectError.value || titleError.value) {
		await nextTick();
		form.value.querySelector("[aria-invalid=true]")?.focus();
		return;
	}
	const batch = queue.value;
	const project = targetProject.value;
	if ((batch.uploading || preview.loading) && !(await canGoOn(batch, project))) return;
	const names = await batch.start(project);
	if (batch === current) hold.value = null;
	finish(names, batch);
}

/** Wait for the uploads and their preview. False when the import was taken over, taken back or has
 *  to be checked, because a file failed or turned out to be a copy. */
async function canGoOn(batch, project) {
	const expected = importable.value;
	const isCopy = (row) => Boolean(preview.files[row.uploadId]?.copy);
	const known = expected.filter(isCopy);
	const mine = { isReleased: false };
	hold.value = mine;
	// The user can retry a failed file during the wait, and then it starts again.
	while (batch.uploading || preview.loading) {
		for (const wait of [batch.settled, preview.settled]) {
			await wait();
			if (mine.isReleased) return false;
			if (batch !== current) {
				batch.startAway(project);
				return false;
			}
		}
	}
	const hasFailure = expected.some((row) => row.status !== "uploaded");
	const hasNewCopy = importable.value.some((row) => isCopy(row) && !known.includes(row));
	if (!hasFailure && !hasNewCopy) return true;
	hold.value = null;
	return false;
}

function finish(names, batch) {
	const isStillOpen = batch === current;
	if (!names.length) {
		if (isStillOpen) return;
		toast.error(batch.error);
		batch.cancel();
		return;
	}
	if (isStillOpen) open.value = false;
	if (isStillOpen && names.length === 1) {
		router.push({ name: "ImportDetail", params: { name: names[0], tab: "wiki" } });
	} else {
		toast.success(`${plural(names.length, "document")} queued`);
	}
}
</script>

<template>
	<Dialog
		:open="open"
		:title="rows.length > 1 && !single ? 'New Documents' : 'New Document'"
		:dismissible="!rows.length || isLocked"
		padding-top="12dvh"
		@update:open="requestClose"
	>
		<template #default>
			<div ref="form" class="relative flex flex-col gap-4">
				<DropOverlay
					:show="dragDepth > 0"
					label="Drop PDFs to add them"
					class="absolute inset-0"
				/>
				<ProjectField
					v-if="!project"
					v-model="pickedProject"
					v-model:option="pickedOption"
					v-model:state="projectState"
					:error="projectError"
					:disabled="isLocked"
				/>
				<input
					ref="fileInput"
					type="file"
					accept="application/pdf"
					multiple
					class="hidden"
					@change="onPick"
				/>
				<div
					v-if="!rows.length && canPick"
					class="flex flex-col items-center justify-center gap-3 rounded-6 border-2 border-dashed border-outline-gray-2 px-4 py-10 text-center touch:border-0 touch:p-0"
					:class="{ 'opacity-0': dragDepth > 0 }"
				>
					<Button
						variant="solid"
						theme="gray"
						label="Choose PDFs"
						icon-left="lucide-upload"
						class="touch:h-10 touch:w-full"
						autofocus
						@click="fileInput?.click()"
					/>
					<p class="text-sm text-ink-gray-6 touch:hidden">or drop them here</p>
				</div>
				<UploadQueue
					v-if="rows.length"
					:rows="rows"
					:files="preview.files"
					:edits-titles="!single"
					:locks-titles="isLocked"
					:hides-retry="canOnlyRetry"
					@remove="removeRow"
					@rename="(id, title) => queue.renameRow(id, title)"
					@remove-refused="queue.removeRefused()"
					@retry="queue.upload($event)"
				/>

				<FormControl
					v-if="single"
					v-model="single.title"
					label="Title"
					type="text"
					:size="isTouch ? 'lg' : 'sm'"
					placeholder="Document title"
					:maxlength="MAX_TITLE"
					:error="titleError"
					:disabled="isLocked"
					@keydown.enter.prevent="submit"
				/>

				<div
					v-if="importable.length"
					v-show="costText || showsCopies"
					class="space-y-1 text-p-sm"
				>
					<p v-if="costText" class="tabular-nums text-ink-gray-6">{{ costText }}</p>
					<p
						class="text-ink-gray-7"
						:class="showsCopies ? 'flex items-start gap-1.5' : 'sr-only'"
						role="status"
					>
						<span
							v-if="copyText"
							class="lucide-triangle-alert mt-[3px] size-3.5 shrink-0 text-ink-amber-6"
							aria-hidden="true"
						/>
						{{ copyText }}
					</p>
				</div>

				<p
					v-if="queue.error"
					class="flex items-start gap-2 text-p-sm text-ink-red-7"
					role="alert"
				>
					<span class="lucide-circle-alert mt-0.5 size-4 shrink-0" aria-hidden="true" />
					{{ queue.error }}
				</p>
			</div>
		</template>

		<template v-if="rows.length" #actions>
			<div class="flex items-center justify-end gap-2">
				<Button
					v-if="!usable.length"
					variant="solid"
					theme="gray"
					:label="rows.length > 1 ? 'Choose other PDFs' : 'Choose another PDF'"
					icon-left="lucide-upload"
					class="touch:h-10 max-sm:flex-1"
					@click="fileInput?.click()"
				/>
				<template v-else>
					<p
						v-if="hold"
						class="-my-2 flex-1 text-balance text-p-sm text-ink-gray-6 touch:-my-3"
						role="status"
					>
						<template v-if="!queue.starting"
							>The import starts after the upload.</template
						>
						You can close this window.
					</p>
					<Button
						v-else
						label="Add more PDFs"
						icon-left="lucide-plus"
						class="touch:h-10 max-sm:flex-1 sm:mr-auto"
						:disabled="isLocked"
						@click="fileInput?.click()"
					/>
					<Button
						v-if="canOnlyRetry"
						variant="solid"
						theme="gray"
						:label="usable.length > 1 ? 'Retry all' : 'Retry'"
						class="touch:h-10 max-sm:flex-1"
						@click="queue.upload()"
					/>
					<Button
						v-else
						variant="solid"
						theme="gray"
						:label="startLabel"
						class="touch:h-10"
						:class="!hold && 'max-sm:flex-1'"
						:loading="isLocked"
						:loading-text="queue.starting ? 'Starting' : 'Uploading'"
						:disabled="!canStart && !isLocked"
						@click="submit"
					/>
				</template>
			</div>
		</template>
	</Dialog>
</template>
