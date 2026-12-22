<script setup>
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from "vue";
import { Badge, Button, Skeleton, TextInput, toast, useCall } from "frappe-ui";
import { reviewCall, submitCall } from "@/components/review/calls";
import { issueLocation } from "@/components/review/meta";
import AskAssistantBox from "@/components/workspace/AskAssistantBox.vue";
import { setPage, setWikiPage } from "@/data/agentContext";
import { canUseAssistant } from "@/data/permissions";
import { useSocket } from "@/socket";
import { errorText } from "@/utils/format";

const props = defineProps({
	importName: { type: String, required: true },
	issueId: { type: String, required: true },
	// Of the spot in the queue. It changes when someone else edits the spot's page.
	fingerprint: { type: String, default: null },
});
const emit = defineEmits(["changed", "applied", "accepted", "loaded", "choose"]);

const detail = useCall({
	url: "/api/v2/method/wikify.api.review.get_issue",
	params: () => ({ import_name: props.importName, issue_id: props.issueId }),
	refetch: true,
});
const issue = computed(() => detail.data);
watch(
	() => props.fingerprint,
	(now) => now && issue.value && now !== issue.value.fingerprint && detail.reload()
);
const editable = computed(
	() => issue.value && !issue.value.read_only && issue.value.status === "open"
);
const location = computed(() =>
	[issue.value.target.section, issueLocation(issue.value)].filter(Boolean).join(" · ")
);

const choice = ref(null);
const reread = reactive({ instruction: "", running: false, error: "" });

watch(issue, (found, before) => {
	reread.running = Boolean(found?.reading);
	if (found?.id !== before?.id) reread.instruction = "";
	choice.value = reread.running
		? "reparse"
		: found?.suggestions.find((s) => s.recommended)?.id ?? null;
	reread.error = "";
	if (found) emit("loaded", found);
	attachAgentContext(found);
});

const fixes = computed(() => issue.value?.suggestions || []);
const chosen = computed(() => fixes.value.find((s) => s.id === choice.value));
watch(choice, (id) => emit("choose", id || ""));
const canApply = computed(() => editable.value && chosen.value && !chosen.value.on_request);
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

const asking = ref(false);
const askBox = ref(null);
const askButton = ref(null);

async function closeAsk() {
	const hadFocus = askBox.value?.$el.contains(document.activeElement);
	asking.value = false;
	await nextTick();
	if (hadFocus) askButton.value?.$el.focus();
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

function submit() {
	if (asking.value) askBox.value?.send();
	else apply();
}

defineExpose({ submit });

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
		<div v-if="detail.loading && !issue" class="space-y-3" aria-busy="true">
			<div>
				<Skeleton class="h-3.5 w-2/3 rounded" />
				<Skeleton class="mt-3 h-5 w-1/2 rounded" />
				<Skeleton class="mt-2 h-3.5 w-full rounded" />
			</div>
			<div class="flex items-center gap-2">
				<Skeleton class="h-7 w-28 rounded" />
				<Skeleton class="ml-auto h-7 w-24 rounded" />
				<Skeleton class="h-7 w-24 rounded" />
			</div>
		</div>
		<p v-else-if="detail.error" class="text-p-sm text-ink-gray-6">
			{{ errorText(detail.error, "Could not load this spot") }}
		</p>
		<div v-else-if="issue" class="space-y-3">
			<div>
				<p class="text-p-sm text-ink-gray-5 [overflow-wrap:anywhere]">
					<template v-if="editable">
						<span
							class="mr-1.5 inline-block size-2 rounded-full align-middle"
							:class="
								issue.severity === 'blocks'
									? 'bg-surface-red-6'
									: 'bg-surface-amber-7'
							"
							aria-hidden="true"
						/>
						<span
							:class="
								issue.severity === 'blocks' ? 'text-ink-red-6' : 'text-ink-amber-6'
							"
							>{{
								issue.severity === "blocks" ? "Blocks publishing" : "Needs review"
							}}</span
						>
						<span class="mx-1.5 text-ink-gray-4" aria-hidden="true">·</span>
					</template>
					<span>{{ location }}</span>
				</p>
				<h3 class="mt-2 text-lg font-semibold text-ink-gray-9">{{ issue.title }}</h3>
				<p class="mt-1 text-p-sm text-ink-gray-6 [overflow-wrap:anywhere]">
					{{ issue.reason }}
				</p>
			</div>

			<template v-if="editable">
				<div
					v-if="fixes.length && !asking"
					class="space-y-1"
					role="radiogroup"
					aria-label="Fix"
				>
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

				<AskAssistantBox
					v-if="asking"
					ref="askBox"
					:import-name="importName"
					:issue="issue"
					@close="closeAsk"
				/>
				<div v-else class="flex flex-wrap items-center gap-2">
					<Button
						v-if="canUseAssistant()"
						ref="askButton"
						variant="ghost"
						size="sm"
						icon-left="lucide-sparkles"
						label="Ask assistant"
						@click="asking = true"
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
				<Button
					v-if="!issue.read_only"
					size="sm"
					label="Reopen"
					:loading="reopenCall.loading"
					@click="reopen"
				/>
			</div>
		</div>
	</div>
</template>
