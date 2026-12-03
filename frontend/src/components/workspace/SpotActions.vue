<script setup>
import { computed, onMounted, onUnmounted, reactive, ref, watch } from "vue";
import {
	Badge,
	Button,
	FormControl,
	LoadingIndicator,
	TextInput,
	focusDirective as vFocus,
	toast,
	useCall,
} from "frappe-ui";
import { reviewCall, submitCall } from "@/components/review/calls";
import { issueLocation } from "@/components/review/meta";
import { setPage, setWikiPage } from "@/data/agentContext";
import { useSocket } from "@/socket";

const props = defineProps({
	importName: { type: String, required: true },
	issueId: { type: String, required: true },
});
const emit = defineEmits(["changed", "applied", "accepted", "loaded", "choose"]);

const detail = useCall({
	url: "/api/v2/method/wikify.api.review.get_issue",
	params: () => ({ import_name: props.importName, issue_id: props.issueId }),
	refetch: true,
});
const issue = computed(() => detail.data);
const editable = computed(
	() => issue.value && !issue.value.read_only && issue.value.status === "open"
);
const location = computed(() =>
	[issue.value.target.section, issueLocation(issue.value)].filter(Boolean).join(" · ")
);

const choice = ref(null);
const value = ref("");
const reread = reactive({ instruction: "", running: false, error: "" });
const assistant = reactive({ open: false, instruction: "", running: false, error: "" });

watch(issue, (found, before) => {
	reread.running = Boolean(found?.reading);
	assistant.running = Boolean(found?.asking);
	if (found?.id !== before?.id) {
		Object.assign(assistant, { open: false, instruction: "", error: "" });
		reread.instruction = "";
	}
	if (assistant.running) assistant.open = true;
	choice.value = reread.running
		? "reparse"
		: found?.suggestions.find((s) => s.recommended)?.id ?? null;
	reread.error = "";
	value.value = "";
	if (found) emit("loaded", found);
	attachAgentContext(found);
});

const fixes = computed(() => issue.value?.suggestions || []);
const chosen = computed(() => fixes.value.find((s) => s.id === choice.value));
watch(choice, (id) => emit("choose", id || ""));
const canApply = computed(
	() => chosen.value && !chosen.value.on_request && (!chosen.value.options || value.value)
);
const canAsk = computed(() => editable.value && issue.value.target.wiki_document);
const latest = computed(() => issue.value?.history[0]);
const settledText = computed(() => {
	if (!latest.value || latest.value.action === "accepted") return "Marked as fine";
	return `Fixed: ${latest.value.outcome}`;
});
const applyHint = /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘↵" : "Ctrl↵";

function fixIcon(fix) {
	if (fixes.value.length === 1) return "lucide-wand-sparkles text-ink-gray-6";
	return fix.id === choice.value
		? "lucide-circle-dot text-ink-gray-9"
		: "lucide-circle text-ink-gray-4";
}

const applyCall = reviewCall("apply");
const acceptCall = reviewCall("accept");
const reopenCall = reviewCall("reopen");
const previewCall = reviewCall("preview_reparse");
const askCall = reviewCall("ask");

async function apply() {
	if (!canApply.value) return;
	const result = await run(applyCall, {
		suggestion: choice.value,
		value: value.value,
		fingerprint: issue.value.fingerprint,
	});
	if (result) emit("applied", result);
}

async function accept() {
	if (await run(acceptCall)) emit("accepted");
}

async function reopen() {
	if (!(await run(reopenCall))) return;
	emit("changed");
	detail.reload();
}

async function startReread() {
	reread.error = "";
	reread.running = true;
	const started = await submitCall(previewCall, {
		import_name: props.importName,
		page_no: issue.value.target.page_no,
		instruction: reread.instruction,
	});
	if (!started) reread.running = false;
}

async function ask() {
	if (!assistant.instruction.trim()) return;
	assistant.error = "";
	assistant.running = true;
	if (!(await run(askCall, { instruction: assistant.instruction }))) assistant.running = false;
}

function closeAssistant() {
	if (!assistant.running) assistant.open = false;
}

function onPreview(payload) {
	if (payload.import !== props.importName) return;
	if (payload.issue_id) return onAnswer(payload);
	const target = issue.value?.target;
	if (target?.doctype !== "Source Page" || payload.page_no !== target.page_no) return;
	reread.running = false;
	if (!payload.ok) {
		reread.error = payload.error;
		return;
	}
	toast.success(`Page re-read. The new version scores ${payload.composite.toFixed(2)}.`);
	detail.reload();
}

function onAnswer(payload) {
	if (payload.issue_id !== props.issueId) return;
	assistant.running = false;
	if (!payload.ok) {
		assistant.error = payload.error;
		return;
	}
	Object.assign(assistant, { open: false, instruction: "" });
	toast.success("The assistant's edit is ready. Check it, then apply it.");
	detail.reload();
}

const socket = useSocket();
onMounted(() => socket?.on("wikify_review_preview", onPreview));
onUnmounted(() => socket?.off("wikify_review_preview", onPreview));

defineExpose({ apply });

function run(call, params = {}) {
	return submitCall(call, { import_name: props.importName, issue_id: props.issueId, ...params });
}

function attachAgentContext(found) {
	if (!found) return;
	const { wiki_document, section, doctype, name, page_no } = found.target;
	if (wiki_document) setWikiPage({ name: wiki_document, label: section || "Wiki page" });
	else if (doctype === "Source Page") setPage({ name, label: `Page ${page_no}` });
}
</script>

<template>
	<div class="px-4 pt-3.5 pb-4" role="group" aria-label="Selected spot">
		<div v-if="detail.loading && !issue" class="flex justify-center py-4">
			<LoadingIndicator class="size-4 text-ink-gray-5" />
		</div>
		<p v-else-if="detail.error" class="text-p-sm text-ink-gray-6">
			{{ detail.error.messages?.[0] || "Could not load this spot" }}
		</p>
		<div v-else-if="issue" class="space-y-3">
			<div>
				<div class="flex items-center gap-2">
					<Badge
						v-if="editable"
						variant="subtle"
						size="sm"
						:theme="issue.severity === 'blocks' ? 'red' : 'amber'"
						:label="issue.severity === 'blocks' ? 'Blocks publishing' : 'Worth a look'"
					/>
					<span class="min-w-0 truncate text-sm text-ink-gray-5">{{ location }}</span>
				</div>
				<h3 class="mt-2 text-lg font-semibold text-ink-gray-9">{{ issue.title }}</h3>
				<p class="mt-1 text-p-sm text-ink-gray-6 [overflow-wrap:anywhere]">
					{{ issue.reason }}
				</p>
			</div>

			<template v-if="editable">
				<div v-if="fixes.length" class="space-y-1" role="radiogroup" aria-label="Fix">
					<template v-for="fix in fixes" :key="fix.id">
						<button
							type="button"
							role="radio"
							:aria-checked="fix.id === choice"
							class="flex min-h-9 w-full items-center gap-2.5 rounded-4 border px-2.5 py-1.5 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
							:class="
								fix.id === choice
									? 'border-outline-gray-3 bg-surface-base shadow-sm'
									: 'border-transparent hover:bg-surface-gray-2'
							"
							@click="choice = fix.id"
						>
							<span
								class="size-4 shrink-0"
								:class="fixIcon(fix)"
								aria-hidden="true"
							/>
							<span class="min-w-0 flex-1 text-base text-ink-gray-8">{{
								fix.label
							}}</span>
							<Badge
								v-if="fix.recommended && fixes.length > 1"
								label="Suggested"
								theme="blue"
								variant="subtle"
								size="sm"
							/>
						</button>
						<div v-if="fix.id === choice && fix.options" class="w-56 pt-1 pb-1 pl-7">
							<FormControl
								v-model="value"
								type="select"
								size="sm"
								label="Page type"
								placeholder="Choose a type"
								:options="fix.options.map((o) => ({ label: o, value: o }))"
							/>
						</div>
						<div
							v-if="fix.id === choice && fix.on_request"
							class="space-y-1.5 pt-1 pb-1 pl-7"
						>
							<div class="flex flex-wrap items-center gap-2">
								<TextInput
									v-model="reread.instruction"
									class="min-w-48 flex-1"
									size="sm"
									placeholder="Anything the model should do differently? (optional)"
									aria-label="Re-read instruction"
									:disabled="reread.running"
									@keydown.enter="startReread"
								/>
								<Button
									size="sm"
									icon-left="lucide-scan-text"
									label="Re-read page"
									:loading="reread.running"
									@click="startReread"
								/>
							</div>
							<p v-if="reread.running" class="text-sm text-ink-gray-5">
								Reading the page. This takes 10 to 30 seconds.
							</p>
							<p
								v-if="reread.error"
								class="text-sm text-ink-red-6 [overflow-wrap:anywhere]"
							>
								{{ reread.error }}
							</p>
						</div>
					</template>
				</div>
				<p v-else class="text-p-sm text-ink-gray-5">
					No automatic fix for this one. Mark it as fine, or ask the assistant.
				</p>

				<div v-if="assistant.open" class="space-y-1.5">
					<div v-focus class="flex items-center gap-2">
						<TextInput
							v-model="assistant.instruction"
							class="flex-1"
							size="sm"
							placeholder="Tell the assistant what to change"
							aria-label="Tell the assistant what to change"
							:disabled="assistant.running"
							@keydown.enter.exact="ask"
							@keydown.esc.stop="closeAssistant"
						/>
						<Button
							size="sm"
							label="Send"
							:loading="assistant.running"
							:disabled="!assistant.instruction.trim()"
							@click="ask"
						/>
					</div>
					<p v-if="assistant.running" class="text-sm text-ink-gray-5">
						The assistant is editing the page. This takes up to a minute.
					</p>
					<p
						v-if="assistant.error"
						class="text-sm text-ink-red-6 [overflow-wrap:anywhere]"
					>
						{{ assistant.error }}
					</p>
				</div>

				<div class="flex flex-wrap items-center gap-2">
					<Button
						v-if="canAsk && !assistant.open"
						variant="ghost"
						size="sm"
						icon-left="lucide-sparkles"
						label="Ask assistant"
						@click="assistant.open = true"
					/>
					<div class="ml-auto flex items-center gap-2">
						<Button
							variant="subtle"
							label="Mark as fine"
							:loading="acceptCall.loading"
							@click="accept"
						/>
						<Button
							variant="solid"
							label="Apply fix"
							:disabled="!canApply"
							:loading="applyCall.loading"
							@click="apply"
						>
							<template #suffix>
								<span
									class="ml-1 text-xs opacity-60 max-sm:hidden"
									aria-hidden="true"
								>
									{{ applyHint }}
								</span>
							</template>
						</Button>
					</div>
				</div>
			</template>

			<div v-else-if="issue.status === 'settled'" class="flex items-center gap-2">
				<span
					class="lucide-circle-check size-4 shrink-0 text-ink-green-5"
					aria-hidden="true"
				/>
				<p class="min-w-0 flex-1 truncate text-sm text-ink-gray-7">{{ settledText }}</p>
				<Button size="sm" label="Reopen" :loading="reopenCall.loading" @click="reopen" />
			</div>
		</div>
	</div>
</template>
