<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from "vue";
import { onBeforeRouteLeave, onBeforeRouteUpdate } from "vue-router";
import { useEventListener } from "@vueuse/core";
import { Alert, Button, LoadingIndicator, Textarea, dialog, toast, useCall } from "frappe-ui";
import { keepDraft, takeDraft } from "@/data/pageDraft";
import { SETTINGS_ROUTE_NAME } from "@/data/settingsRoute";
import { errorText } from "@/utils/format";
import { send } from "@/utils/send";

const props = defineProps({
	// The Wiki Document to edit.
	page: { type: String, required: true },
	title: { type: String, default: "" },
	showPdfButton: { type: Boolean, default: false },
	// Height of the tray that can cover the end of the text, in pixels.
	bottomSpace: { type: Number, default: 0 },
	// Resolves once the pane shows the saved text.
	onSaved: { type: Function, required: true },
});
const emit = defineEmits(["close", "show-pdf"]);

const sourceCall = useCall({
	url: "/api/v2/method/wikify.api.page_edits.get_source",
	method: "GET",
	immediate: false,
});
const saveCall = useCall({
	url: "/api/v2/method/wikify.api.page_edits.save",
	method: "POST",
	immediate: false,
});

const text = ref("");
// The page as it was when the text was loaded: { content, fingerprint }.
const opened = ref(null);
// The page as someone else left it while the user was typing.
const newer = ref(null);
const saving = ref(false);
const box = ref(null);
const dirty = computed(() => Boolean(opened.value) && text.value !== opened.value.content);
const canSave = computed(
	() => dirty.value && !newer.value && !saving.value && Boolean(text.value.trim())
);

function show(source) {
	opened.value = source;
	text.value = source.content;
	newer.value = null;
}

async function open() {
	const draft = takeDraft(props.page);
	if (draft) {
		opened.value = draft.opened;
		text.value = draft.text;
		return check();
	}
	const source = await send(sourceCall, { wiki_document: props.page });
	if (!source) return;
	show(source);
	await nextTick();
	const field = box.value?.inputElement;
	field?.focus({ preventScroll: true });
	field?.setSelectionRange(0, 0);
}
onMounted(open);
onBeforeUnmount(() => {
	if (dirty.value) keepDraft({ page: props.page, text: text.value, opened: opened.value });
});

// Any change to the wiki calls this. Text nobody touched here just follows the page.
async function check() {
	if (!opened.value || saving.value) return;
	const source = await send(sourceCall, { wiki_document: props.page });
	if (!source || saving.value) return;
	if (source.fingerprint === opened.value.fingerprint) newer.value = null;
	else if (dirty.value && source.content !== text.value) newer.value = source;
	else show(source);
}

let request = null;
async function save() {
	if (!canSave.value) return;
	saving.value = true;
	request = send(saveCall, {
		wiki_document: props.page,
		content: text.value,
		fingerprint: opened.value.fingerprint,
	});
	await request;
	const { error } = saveCall;
	if (error) {
		saving.value = false;
		if (error.type === "TimestampMismatchError") await check();
		if (!newer.value) toast.error(errorText(error, "Could not save the page. Try again."));
		return;
	}
	opened.value = { content: text.value };
	await props.onSaved();
	// Does nothing if the user left this editor during a slow save.
	emit("close");
	toast.success("Page saved");
}

function keepMine() {
	opened.value = newer.value;
	newer.value = null;
	box.value?.focus();
}

let asking = null;
// Resolves to whether the text may go. One question at a time, also when Back is pressed twice.
async function mayLeave() {
	if (saving.value) await request;
	if (!dirty.value) return true;
	asking ??= new Promise((resolve) =>
		dialog.confirm({
			title: "Discard your changes?",
			message: `Your changes to “${props.title}” are not saved.`,
			theme: "red",
			confirmLabel: "Discard",
			cancelLabel: "Keep editing",
			onConfirm: () => {
				text.value = opened.value.content;
				resolve(true);
			},
			onCancel: () => {
				resolve(false);
				requestAnimationFrame(() => box.value?.focus());
			},
		})
	).finally(() => (asking = null));
	return asking;
}

async function close() {
	if (saving.value || !(await mayLeave())) return;
	emit("close");
}

// Settings opens over this page, which stays as it is.
onBeforeRouteLeave((to) => to.name === SETTINGS_ROUTE_NAME || mayLeave());
onBeforeRouteUpdate(
	(to, from) => (to.path === from.path && to.query.page === props.page) || mayLeave()
);
useEventListener(window, "beforeunload", (event) => dirty.value && event.preventDefault());

function onKeydown(event) {
	const mod = event.metaKey || event.ctrlKey;
	if (mod && event.key.toLowerCase() === "s") {
		event.preventDefault();
		save();
	} else if (mod && event.key === "Enter") {
		// The tray applies its fix on this key.
		event.stopPropagation();
	} else if (event.key === "Escape" && !event.isComposing) {
		event.stopPropagation();
		close();
	}
}

defineExpose({ check, mayLeave });
</script>

<template>
	<section class="flex h-full flex-col" :aria-label="`Edit ${title}`" @keydown="onKeydown">
		<div
			class="flex min-h-10 shrink-0 items-center gap-1 border-b border-outline-gray-1 py-1 pr-3 pl-4 sm:pl-6"
		>
			<h1 class="min-w-0 flex-1 truncate text-base-semibold text-ink-gray-9" :title="title">
				{{ title }}
			</h1>
			<Button
				v-if="showPdfButton"
				variant="ghost"
				size="sm"
				class="touch:size-10"
				icon="lucide-file-text"
				label="Show PDF"
				tooltip="Show PDF"
				@click="emit('show-pdf')"
			/>
			<Button
				variant="ghost"
				size="sm"
				class="touch:h-10"
				label="Cancel"
				:disabled="saving"
				@click="close"
			/>
			<Button
				variant="solid"
				size="sm"
				class="touch:h-10"
				label="Save"
				:disabled="!canSave && !saving"
				:loading="saving"
				@click="save"
			/>
		</div>
		<div v-if="newer" class="shrink-0 px-4 pt-3 sm:px-6" role="alert">
			<Alert
				theme="amber"
				title="This page changed while you were editing"
				description="Keep your text to replace the new version when you save, or load the new version and lose your changes."
				:primary-action="{ label: 'Keep my text', onClick: keepMine }"
				:secondary-action="{ label: 'Load new version', onClick: () => show(newer) }"
			/>
		</div>
		<Textarea
			v-if="opened"
			ref="box"
			v-model="text"
			variant="ghost"
			class="min-h-0 flex-1 resize-none !rounded-none !px-4 !pt-4 font-mono touch:!text-[16px] sm:!px-6"
			:style="{ paddingBottom: `${Math.max(bottomSpace, 24)}px` }"
			:aria-label="`Markdown of ${title}`"
			:readonly="saving"
		/>
		<div
			v-else-if="sourceCall.error && !sourceCall.loading"
			class="flex flex-col items-center gap-3 py-12 text-center"
		>
			<p class="text-sm text-ink-gray-6">Could not load the text of this page.</p>
			<Button
				size="sm"
				class="touch:h-10"
				label="Try again"
				icon-left="lucide-rotate-cw"
				@click="open"
			/>
		</div>
		<div v-else class="flex justify-center py-10">
			<LoadingIndicator class="size-5 text-ink-gray-5" />
		</div>
	</section>
</template>
