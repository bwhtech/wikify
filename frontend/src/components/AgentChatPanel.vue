<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import { Button, dialog, Dropdown, Spinner, Textarea } from "frappe-ui";
import MarkdownPreview from "@/components/MarkdownPreview.vue";
import { useAgentChat } from "@/composables/useAgentChat";
import { agentPanel } from "@/data/agentPanel";
import { canWriteImport } from "@/data/permissions";

const props = defineProps({
	open: { type: Boolean, default: false },
	docked: { type: Boolean, default: false },
});
const emit = defineEmits(["update:open"]);

const WIDTH_KEY = "wikify:agentPaneWidth";
const MIN_WIDTH = 280;
const MAX_WIDTH = 560;
const DEFAULT_WIDTH = 360;

const clampWidth = (w) => Math.min(Math.max(Math.round(w) || DEFAULT_WIDTH, MIN_WIDTH), MAX_WIDTH);
const width = ref(clampWidth(Number(localStorage.getItem(WIDTH_KEY))));

let resizeFrom = null;
function startResize(e) {
	resizeFrom = { x: e.clientX, width: width.value };
	window.addEventListener("pointermove", onResize);
	window.addEventListener("pointerup", endResize);
}
function onResize(e) {
	if (resizeFrom) width.value = clampWidth(resizeFrom.width - e.clientX + resizeFrom.x);
}
function endResize() {
	if (resizeFrom) localStorage.setItem(WIDTH_KEY, String(width.value));
	resizeFrom = null;
	window.removeEventListener("pointermove", onResize);
	window.removeEventListener("pointerup", endResize);
}
onBeforeUnmount(endResize);

const chat = useAgentChat();
const { messages, prompt, isRunning, errorText, attachments, sessionId, model, models } = chat;

const composer = ref(null);
const COMPOSER_MAX_HEIGHT = 192;

// Grow with wrapped lines too, so a long draft reads from the top without scrolling.
function fitComposer() {
	const el = composer.value?.el;
	if (!el) return;
	el.style.height = "auto";
	const border = el.offsetHeight - el.clientHeight;
	el.style.height = `${Math.min(el.scrollHeight + border, COMPOSER_MAX_HEIGHT)}px`;
}
watch(prompt, () => nextTick(fitComposer));

// A draft starts a new chat scoped to the current chips, unless a turn is still running.
watch(
	() => agentPanel.draft,
	async (draft) => {
		if (draft == null) return;
		if (!isRunning.value) chat.newSession();
		if (agentPanel.attachment) chat.attach(agentPanel.attachment);
		prompt.value = draft;
		agentPanel.draft = null;
		agentPanel.attachment = null;
		await nextTick();
		composer.value?.el?.focus({ preventScroll: true });
		fitComposer();
	},
	{ immediate: true }
);

const TOOL_STATUS_LABEL = {
	running: "running…",
	needs_confirmation: "needs confirmation",
	done: "done",
};

const CHIP_ICON = {
	project: "lucide-folder",
	document: "lucide-file-text",
	page: "lucide-file",
	wiki_page: "lucide-book-open",
	spot: "lucide-scan-search",
};

const shortModel = (m) => (m || "").split("/").pop() || "Default";

// Session-history dropdown — fetched lazily when opened. Titles are often whole
// first prompts; clamp them so the menu stays a sane width next to the window.
const clamp = (s, n = 48) => (s.length > n ? s.slice(0, n - 1).trimEnd() + "…" : s);
const sessionOptions = computed(() => {
	const list = (chat.sessions.value || []).map((s) => ({
		label: clamp(s.title || "Untitled chat"),
		onClick: () => chat.loadSession(s.name),
	}));
	return list.length
		? list
		: [{ label: "No saved chats yet", onClick: () => {}, disabled: true }];
});
async function refreshSessions() {
	await chat.listSessions();
}

// Model picker — populated from get_agent_models when the panel first opens.
const modelOptions = computed(() =>
	(models.value || []).map((m) => ({ label: shortModel(m), onClick: () => (model.value = m) }))
);
watch(
	() => props.open,
	(open) => {
		if (open) chat.loadModels();
	},
	{ immediate: true }
);

// Rename dialog.
function openRename() {
	const s = (chat.sessions.value || []).find((x) => x.name === sessionId.value);
	dialog.prompt({
		title: "Rename chat",
		confirmLabel: "Save",
		fields: [
			{
				name: "title",
				label: "Chat title",
				placeholder: "e.g. Nephrology tree cleanup",
				defaultValue: s?.title || "",
				required: true,
			},
		],
		async onConfirm({ values }) {
			await chat.renameSession(values.title);
		},
	});
}

// Show a Retry affordance when the last message is an agent error.
const showRetry = computed(() => messages.value.at(-1)?.status === "error");

const listEl = ref(null);
async function scrollToBottom() {
	await nextTick();
	if (listEl.value) listEl.value.scrollTop = listEl.value.scrollHeight;
}
watch(() => messages.value.length, scrollToBottom);
watch(() => messages.value.map((m) => m.content).join("").length, scrollToBottom);

function onSubmit() {
	chat.submitPrompt();
}

function onKeydown(e) {
	if (e.key === "Enter" && !e.shiftKey) {
		e.preventDefault();
		onSubmit();
	}
}
</script>

<template>
	<aside
		v-if="props.open"
		class="flex flex-col bg-surface-base"
		:class="
			props.docked
				? 'relative h-full shrink-0 border-l border-outline-gray-1'
				: 'fixed inset-0 z-40'
		"
		:style="props.docked ? { width: `${width}px` } : {}"
	>
		<div
			v-if="props.docked"
			class="absolute inset-y-0 -left-1 z-10 w-2 cursor-col-resize"
			role="separator"
			aria-orientation="vertical"
			aria-label="Resize assistant"
			@pointerdown.prevent="startResize"
		/>
		<header
			class="flex min-h-12 items-center justify-between gap-2 border-b border-outline-gray-1 px-3"
		>
			<div class="flex items-center gap-2">
				<span class="lucide-sparkles size-4 text-ink-gray-7" aria-hidden="true" />
				<span class="text-base font-medium text-ink-gray-9">Assistant</span>
			</div>
			<div class="flex items-center gap-1">
				<Dropdown :options="sessionOptions" placement="right">
					<Button
						variant="ghost"
						icon="lucide-history"
						tooltip="Chat history"
						@click="refreshSessions"
					/>
				</Dropdown>
				<Button
					v-if="sessionId"
					variant="ghost"
					icon="lucide-pencil"
					tooltip="Rename chat"
					@click="openRename"
				/>
				<Button
					v-if="sessionId"
					variant="ghost"
					icon="lucide-archive"
					tooltip="Archive chat"
					@click="chat.archiveSession()"
				/>
				<Button
					variant="ghost"
					icon="lucide-plus"
					tooltip="New chat"
					@click="chat.newSession()"
				/>
				<Button
					variant="ghost"
					icon="lucide-x"
					tooltip="Close"
					@click="emit('update:open', false)"
				/>
			</div>
		</header>

		<div ref="listEl" class="flex-1 space-y-3 overflow-y-auto px-3 py-4">
			<div
				v-if="!messages.length"
				class="flex h-full flex-col items-center justify-center gap-2 px-6 text-center text-ink-gray-5"
			>
				<span class="lucide-sparkles size-7" aria-hidden="true" />
				<p class="text-base text-ink-gray-7">
					{{
						canWriteImport()
							? "Ask about pages, tags, or bulk edits"
							: "Ask about pages and tags"
					}}
				</p>
				<p v-if="canWriteImport()" class="text-sm">
					Try: “Merge Hostel Rules and Dorm Policy into Hostel” or “Add the Fees tag to
					these pages”.
				</p>
				<p v-else class="text-sm">
					Try: “Which pages mention hostel fees?” or “Summarise this page”.
				</p>
			</div>

			<template v-for="m in messages" :key="m.id">
				<!-- User bubble -->
				<div v-if="m.role === 'user'" class="flex justify-end">
					<div
						class="max-w-[85%] whitespace-pre-wrap rounded-lg bg-surface-gray-3 px-3 py-2 text-base text-ink-gray-9"
					>
						{{ m.content }}
					</div>
				</div>

				<!-- Tool-call card -->
				<div
					v-else-if="m.role === 'tool'"
					class="rounded-lg border border-outline-gray-1 bg-surface-gray-1 px-3 py-2"
				>
					<div class="flex items-center gap-2 text-sm text-ink-gray-7">
						<Spinner v-if="m.status === 'running'" class="size-3.5" />
						<span
							v-else
							class="lucide-check size-3.5 text-ink-green-6"
							aria-hidden="true"
						/>
						<span class="font-medium text-ink-gray-8">{{ m.toolName }}</span>
						<span class="text-ink-gray-5">{{
							TOOL_STATUS_LABEL[m.status] || m.status
						}}</span>
					</div>
				</div>

				<!-- Confirmation card — expensive/destructive tool held for approval -->
				<div
					v-else-if="m.role === 'confirm'"
					class="rounded-lg border border-outline-amber-1 bg-surface-amber-1 px-3 py-2.5"
				>
					<div class="flex items-center gap-2 text-sm font-medium text-ink-gray-8">
						<span
							class="lucide-shield-alert size-4 text-ink-amber-6"
							aria-hidden="true"
						/>
						Confirm {{ m.toolName }}
					</div>
					<p class="mt-1 text-sm text-ink-gray-7">{{ m.summary }}</p>
					<div v-if="m.status === 'pending'" class="mt-2.5 flex gap-2">
						<Button
							variant="solid"
							theme="red"
							label="Run it"
							:disabled="isRunning"
							@click="chat.approveTool(m)"
						/>
						<Button variant="outline" label="Cancel" @click="chat.dismissConfirm(m)" />
					</div>
					<p v-else class="mt-2 text-xs text-ink-gray-5">
						{{ m.status === "approved" ? "Approved — running." : "Cancelled." }}
					</p>
				</div>

				<!-- Applied-changes card — the turn's mutation batch landed (slice 25) -->
				<div
					v-else-if="m.role === 'applied'"
					class="rounded-lg border border-outline-green-1 bg-surface-green-1 px-3 py-2"
				>
					<div class="flex items-center gap-2 text-sm text-ink-green-6">
						<span class="lucide-check-check size-4" aria-hidden="true" />
						<span class="font-medium"
							>Applied {{ m.count }} change{{ m.count === 1 ? "" : "s" }}</span
						>
					</div>
					<p v-if="m.tools?.length" class="mt-1 text-xs text-ink-gray-6">
						{{ m.tools.join(", ") }}
					</p>
				</div>

				<!-- Clarification card — the agent asked a question -->
				<div
					v-else-if="m.role === 'clarify'"
					class="rounded-lg border border-outline-gray-2 bg-surface-gray-1 px-3 py-2.5"
				>
					<div class="flex items-start gap-2 text-base text-ink-gray-9">
						<span
							class="lucide-help-circle mt-0.5 size-4 shrink-0 text-ink-gray-6"
							aria-hidden="true"
						/>
						<span>{{ m.content }}</span>
					</div>
					<div v-if="m.options?.length" class="mt-2.5 flex flex-col gap-1.5">
						<button
							v-for="opt in m.options"
							:key="opt"
							type="button"
							class="rounded border border-outline-gray-2 bg-surface-base px-2 py-1.5 text-left text-base text-ink-gray-8 transition-colors hover:border-outline-gray-3 active:bg-surface-gray-4"
							@click="chat.selectClarifyOption(opt)"
						>
							{{ opt }}
						</button>
					</div>
				</div>

				<!-- Assistant bubble -->
				<div v-else class="flex justify-start">
					<div
						class="max-w-[90%] rounded-lg px-3 py-2 text-base"
						:class="
							m.status === 'error'
								? 'bg-surface-red-1 text-ink-red-6'
								: 'bg-surface-gray-2 text-ink-gray-9'
						"
					>
						<MarkdownPreview v-if="m.content" :content="m.content" />
						<span v-else class="flex items-center gap-2 text-ink-gray-5">
							<Spinner class="size-3.5" /> Thinking…
						</span>
					</div>
				</div>
			</template>
		</div>

		<div class="border-t border-outline-gray-1 p-3">
			<!-- Context chips (the removable attachments the agent knows about). -->
			<div v-if="attachments.length" class="mb-2 flex flex-wrap gap-1.5">
				<span
					v-for="att in attachments"
					:key="`${att.type}-${att.name}`"
					class="flex max-w-[14rem] items-center gap-1 rounded-md border border-outline-gray-2 bg-surface-gray-2 py-0.5 pl-1.5 pr-1 text-xs text-ink-gray-7"
				>
					<span :class="[CHIP_ICON[att.type], 'size-3 shrink-0']" aria-hidden="true" />
					<span class="truncate">{{ att.label || att.name }}</span>
					<button
						class="flex shrink-0 rounded p-0.5 hover:bg-surface-gray-3"
						:aria-label="`Remove ${att.label || att.name}`"
						@click="chat.removeAttachment(att)"
					>
						<span class="lucide-x size-3" aria-hidden="true" />
					</button>
				</span>
			</div>
			<div v-if="errorText" class="mb-2 flex items-center justify-between gap-2">
				<p class="text-sm text-ink-red-6">{{ errorText }}</p>
				<Button
					v-if="showRetry"
					variant="subtle"
					theme="gray"
					size="sm"
					icon-left="lucide-rotate-ccw"
					label="Retry"
					@click="chat.retry()"
				/>
			</div>
			<div class="flex items-end gap-2">
				<Textarea
					ref="composer"
					v-model="prompt"
					:rows="1"
					placeholder="Ask the assistant…"
					class="flex-1 resize-none"
					@keydown="onKeydown"
				/>
				<Button
					v-if="isRunning"
					variant="ghost"
					icon="lucide-square"
					tooltip="Stop"
					@click="chat.cancel()"
				/>
				<Button
					v-else
					variant="solid"
					icon="lucide-arrow-up"
					:disabled="!prompt.trim()"
					@click="onSubmit"
				/>
			</div>

			<!-- Model picker — the agent model for this session. -->
			<div class="mt-1.5 flex items-center justify-end">
				<Dropdown :options="modelOptions" placement="left">
					<button
						class="flex items-center gap-1 rounded px-1.5 py-0.5 text-xs text-ink-gray-5 hover:bg-surface-gray-2 hover:text-ink-gray-7"
					>
						<span class="lucide-cpu size-3" aria-hidden="true" />
						<span class="max-w-[12rem] truncate">{{ shortModel(model) }}</span>
						<span class="lucide-chevron-down size-3" aria-hidden="true" />
					</button>
				</Dropdown>
			</div>
		</div>
	</aside>
</template>
