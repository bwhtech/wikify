<script setup>
import { computed, ref, watch } from "vue";
import { Button, Spinner, TextInput } from "frappe-ui";
import { useIsTouch } from "@/composables/useMediaQuery";
import { useRowsBelow } from "@/composables/useRowsBelow";
import { MAX_TITLE, titleFor } from "@/composables/usePdfUpload";
import { formatBytes } from "@/utils/fileSize";
import { plural } from "@/utils/plural";
import { uploadSummary } from "@/utils/uploadSummary";

// Shared by the New Document dialog and the drop zone of the document list. The state
// lives in `usePdfUpload`.
const props = defineProps({
	rows: { type: Array, required: true },
	// Why the import did not start, when the page has no other place to say it.
	startError: { type: String, default: "" },
	// The page has no button that shows the start of the import.
	showsStart: { type: Boolean, default: false },
	// The dialog has its own Retry when nothing else can be done.
	hidesRetry: { type: Boolean, default: false },
	// By upload: `pages`, and `copy`, the document of the project that has the same PDF.
	// With it, a row has a second line for its size, state and pages.
	files: { type: Object, default: null },
	editsTitles: { type: Boolean, default: false },
	locksTitles: { type: Boolean, default: false },
});
const emit = defineEmits(["remove", "remove-refused", "rename", "retry", "start", "dismiss"]);
const isTouch = useIsTouch();

const summary = computed(() => uploadSummary(props.rows, props.startError));
const isTitled = computed(() => props.rows.length > 1 || !!props.startError);
// The dialog has a close button for this.
const canDismiss = computed(() => {
	const { hasOnlyFailures, canRemoveRefused } = summary.value;
	return props.showsStart && props.rows.length > 1 && hasOnlyFailures && !canRemoveRefused;
});
const message = computed(() => props.startError || summary.value.sharedError);

const list = ref(null);
const rowsBelow = useRowsBelow(computed(() => list.value?.$el));

// The failure can be far down in a long queue where every row in sight is fine.
watch(
	() => summary.value.isUploading,
	(isUploading) => {
		const box = list.value.$el;
		const failed = !isUploading && box.querySelector("[data-state=error]");
		if (!failed) return;
		const isAbove = failed.offsetTop < box.scrollTop;
		const isBelow = failed.offsetTop + failed.offsetHeight > box.scrollTop + box.clientHeight;
		if (isAbove || isBelow) box.scrollTop = failed.offsetTop;
	},
	{ flush: "post" }
);

/** Go on by less than what is in sight, so that a row stays for orientation. */
function showMore() {
	const box = list.value.$el;
	box.scrollTop += box.clientHeight * 0.75;
}

/** The server still checks the file after the last byte. */
function isChecking(row) {
	return row.status === "uploading" && row.progress >= 100;
}

function stateText(row) {
	if (row.status === "pending") return "Waiting";
	if (row.status === "uploaded") return "";
	return isChecking(row) ? "Checking" : `${Math.floor(row.progress)}%`;
}

function canRetry(row) {
	if (row.status !== "error" || row.isBadFile) return false;
	return !summary.value.canRetryAll && !props.hidesRetry;
}

function canRename(row) {
	return props.editsTitles && row.status !== "error";
}

function details(row) {
	const pages = props.files[row.uploadId]?.pages;
	const state = stateText(row) || (pages && plural(pages, "page"));
	const isRenamed = canRename(row) && row.title.trim() !== titleFor(row.file);
	return [formatBytes(row.file.size), state, isRenamed && row.name].filter(Boolean).join(" · ");
}

function copyOf(row) {
	return props.files?.[row.uploadId]?.copy;
}
</script>

<template>
	<div class="overflow-hidden rounded-6 border border-outline-gray-2">
		<div
			:class="
				isTitled
					? [
							'flex min-h-11 gap-x-3 gap-y-2 border-b border-outline-gray-2 pr-2 pl-3 touch:min-h-14',
							message
								? 'items-start py-3 max-sm:flex-col max-sm:pr-3'
								: 'items-center',
					  ]
					: 'sr-only'
			"
		>
			<div class="min-w-0 flex-1">
				<p class="text-base-medium text-ink-gray-8" role="status">{{ summary.title }}</p>
				<p v-if="message" class="mt-1 text-p-sm text-ink-red-7" role="alert">
					{{ message }}
				</p>
			</div>
			<div
				class="flex shrink-0 items-center gap-2"
				:class="message && 'sm:-mt-1.5 touch:sm:-mt-3'"
			>
				<template v-if="startError">
					<Button label="Retry" class="touch:h-10" @click="emit('start')" />
					<Button
						variant="ghost"
						label="Dismiss"
						class="touch:h-10"
						@click="emit('dismiss')"
					/>
				</template>
				<Button
					v-else-if="summary.canRetryAll && !hidesRetry"
					label="Retry all"
					class="touch:h-10"
					@click="emit('retry')"
				/>
				<Button
					v-else-if="summary.canRemoveRefused"
					label="Remove failed"
					class="touch:h-10"
					@click="emit('remove-refused')"
				/>
				<Button
					v-if="canDismiss"
					variant="ghost"
					label="Dismiss"
					class="touch:h-10"
					@click="emit('dismiss')"
				/>
			</div>
		</div>

		<div class="relative">
			<TransitionGroup
				ref="list"
				tag="ul"
				class="relative scroll-smooth motion-reduce:scroll-auto max-h-[min(40dvh,19rem)] divide-y divide-outline-gray-2 overflow-y-auto overscroll-contain touch:max-h-[min(40dvh,20.5rem)]"
				:class="
					rowsBelow &&
					'[mask-image:linear-gradient(to_bottom,black_calc(100%-2.75rem),transparent_calc(100%-0.75rem))]'
				"
				enter-active-class="transition-opacity duration-150 ease-out-strong"
				enter-from-class="opacity-0"
				leave-active-class="absolute inset-x-0 transition-opacity duration-100 ease-out-strong"
				leave-to-class="opacity-0"
				move-class="transition-transform duration-150 ease-out-strong motion-reduce:transition-none"
			>
				<li
					v-for="row in rows"
					:key="row.id"
					:data-state="row.status"
					class="relative grid grid-cols-[1.5rem_minmax(0,1fr)_auto_auto] items-start py-2 pr-2 pl-3 touch:py-1"
				>
					<div class="flex h-7 items-center touch:h-10">
						<span
							v-if="row.status === 'error'"
							class="lucide-circle-alert size-4 text-ink-red-7"
							aria-hidden="true"
						/>
						<Spinner
							v-else-if="(row.isSent && showsStart) || isChecking(row)"
							class="text-ink-gray-6"
							aria-hidden="true"
						/>
						<span
							v-else-if="row.status === 'uploaded'"
							class="lucide-check size-4 text-ink-green-7"
							aria-hidden="true"
						/>
						<span
							v-else
							class="lucide-file-text size-4 text-ink-gray-5"
							aria-hidden="true"
						/>
					</div>
					<div class="pr-2">
						<TextInput
							v-if="canRename(row) && !locksTitles"
							:model-value="row.title"
							variant="ghost"
							:size="isTouch ? 'lg' : 'sm'"
							:aria-label="`Title of ${row.name}`"
							:placeholder="titleFor(row.file) || 'Untitled'"
							:maxlength="MAX_TITLE"
							class="group/title -ml-2 touch:-ml-3 [&_input]:text-ellipsis"
							@update:model-value="emit('rename', row.id, $event)"
						>
							<template #suffix>
								<span
									class="lucide-pencil size-3.5 text-ink-gray-4 group-focus-within/title:hidden"
									aria-hidden="true"
								/>
							</template>
						</TextInput>
						<p
							v-else
							:class="editsTitles ? 'text-base touch:text-lg' : 'text-sm'"
							class="truncate leading-7 text-ink-gray-8 touch:my-2.5 touch:line-clamp-2 touch:whitespace-normal touch:break-words touch:leading-5"
							:title="row.name"
						>
							{{ (editsTitles && row.title.trim()) || row.name }}
							<span v-if="row.status === 'uploaded'" class="sr-only"
								>, uploaded</span
							>
						</p>
						<p
							v-if="row.status === 'error' && !summary.sharedError"
							class="-mt-0.5 break-words pb-1 text-p-sm text-ink-red-7 touch:-mt-2 touch:pb-2"
							role="alert"
						>
							{{ row.error }}
						</p>
						<p
							v-else-if="files && row.status !== 'error'"
							class="-mt-0.5 truncate pb-1 text-p-sm tabular-nums text-ink-gray-6 touch:pb-2"
							:class="(!canRename(row) || locksTitles) && 'touch:-mt-2'"
						>
							{{ details(row) }}
						</p>
						<p
							v-if="copyOf(row)"
							class="-mt-1 flex items-start gap-1.5 pb-1 text-p-sm text-ink-gray-7 touch:pb-2"
						>
							<span
								class="lucide-triangle-alert mt-[3px] size-3.5 shrink-0 text-ink-amber-6"
								aria-hidden="true"
							/>
							<span class="min-w-0 break-words">
								Same PDF as
								<a
									:href="`/wikify/import/${copyOf(row).name}`"
									target="_blank"
									class="underline underline-offset-2"
									:title="copyOf(row).title"
									>{{ copyOf(row).title }}</a
								>
							</span>
						</p>
					</div>

					<p
						v-if="row.status !== 'error' && !files"
						class="mr-1 w-14 text-right text-sm leading-7 tabular-nums text-ink-gray-6 touch:leading-10"
					>
						{{ stateText(row) }}
					</p>
					<Button
						v-else-if="canRetry(row)"
						label="Retry"
						class="mr-1 touch:h-10 max-sm:col-start-2 max-sm:row-start-2 max-sm:mb-2 max-sm:justify-self-start"
						@click="emit('retry', row.id)"
					/>
					<Button
						variant="ghost"
						:label="`Remove ${row.name}`"
						class="col-start-4 row-start-1 touch:size-10"
						:disabled="row.isSent"
						@click="emit('remove', row.id)"
					>
						<template #icon>
							<span
								class="lucide-x size-4"
								:class="{ 'text-ink-gray-6': !row.isSent }"
								aria-hidden="true"
							/>
						</template>
					</Button>

					<div
						v-if="row.status === 'uploading' && !isChecking(row)"
						class="absolute right-10 bottom-1 left-9 h-0.5 overflow-hidden rounded-full bg-surface-gray-3 touch:right-[3.25rem]"
						role="progressbar"
						:aria-label="`Upload of ${row.name}`"
						aria-valuemin="0"
						aria-valuemax="100"
						:aria-valuenow="Math.floor(row.progress)"
					>
						<div
							class="h-full origin-left rounded-full bg-surface-gray-8 transition-transform duration-150 ease-linear motion-reduce:transition-none"
							:style="{ transform: `scaleX(${row.progress / 100})` }"
						/>
					</div>
				</li>
			</TransitionGroup>
			<!-- Not in the tab order: focus on a row below scrolls to it anyway. -->
			<button
				v-if="rowsBelow"
				type="button"
				tabindex="-1"
				aria-hidden="true"
				class="absolute bottom-1.5 left-1/2 flex -translate-x-1/2 items-center gap-1 rounded-full bg-surface-gray-2 py-1 pr-2 pl-1.5 text-xs text-ink-gray-7 transition-colors after:absolute after:-inset-2 hover:bg-surface-gray-3"
				@click="showMore"
			>
				<span class="lucide-arrow-down size-3" />
				{{ rowsBelow }} more
			</button>
		</div>
	</div>
</template>
