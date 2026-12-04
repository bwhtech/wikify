<script setup>
import { computed, onMounted, onUnmounted, reactive, ref, watch } from "vue";
import {
	Badge,
	Button,
	FormControl,
	LoadingIndicator,
	TextInput,
	toast,
	useCall,
} from "frappe-ui";
import { reviewCall, submitCall } from "@/components/review/calls";
import { issueLocation } from "@/components/review/meta";
import { setPage, setWikiPage } from "@/data/agentContext";
import { askAgent } from "@/data/agentPanel";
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

watch(issue, (found, before) => {
	reread.running = Boolean(found?.reading);
	if (found?.id !== before?.id) reread.instruction = "";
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

// The chat picks up this spot's page from the context chips set in attachAgentContext.
function askAssistant() {
	askAgent(`Fix this spot: ${issue.value.title}. ${issue.value.reason}`);
}

function onPreview(payload) {
	if (payload.import !== props.importName || payload.issue_id) return;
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
				<div class="flex min-w-0 items-center gap-1.5 text-sm">
					<template v-if="editable">
						<span
							class="size-2 shrink-0 rounded-full"
							:class="
								issue.severity === 'blocks'
									? 'bg-surface-red-6'
									: 'bg-surface-amber-7'
							"
							aria-hidden="true"
						/>
						<span
							class="shrink-0"
							:class="
								issue.severity === 'blocks' ? 'text-ink-red-6' : 'text-ink-amber-6'
							"
							>{{
								issue.severity === "blocks" ? "Blocks publishing" : "Needs review"
							}}</span
						>
						<span class="text-ink-gray-4" aria-hidden="true">·</span>
					</template>
					<span class="min-w-0 truncate text-ink-gray-5">{{ location }}</span>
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
									: 'border-transparent hover:bg-surface-gray-2 active:bg-surface-gray-3'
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
									placeholder="What should change? (optional)"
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

				<div class="flex flex-wrap items-center gap-2">
					<Button
						variant="ghost"
						size="sm"
						icon-left="lucide-sparkles"
						label="Ask assistant"
						@click="askAssistant"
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
