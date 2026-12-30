<script setup>
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from "vue";
import {
	Alert,
	Badge,
	Button,
	Radio,
	RadioGroup,
	Skeleton,
	TextInput,
	toast,
	useCall,
} from "frappe-ui";
import { reviewCall, submitCall } from "@/components/review/calls";
import { aiWorkText, applyBlocker } from "@/components/review/copy";
import { issueLocation, severityLabel } from "@/components/review/meta";
import AskAssistantBox from "@/components/workspace/AskAssistantBox.vue";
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
const isOpen = computed(() => issue.value?.status === "open");
const editable = computed(() => isOpen.value && !issue.value.read_only);
// The spot is gone for good, so another try cannot load it.
const isGone = computed(() => detail.error?.type === "DoesNotExistError");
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
const blocker = computed(() =>
	reread.running
		? ""
		: applyBlocker({ issue: issue.value, fix: chosen.value, canAsk: canUseAssistant() })
);
const applyHint = /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘↵" : "Ctrl↵";

function fixDetail(fix) {
	const work = aiWorkText(fix.ai);
	return (fix.ai.pages ? [work, fix.detail] : [fix.detail, work]).filter(Boolean).join(" ");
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
	if (payload.import !== props.importName) return;
	const target = issue.value?.target;
	if (target?.doctype !== "Source Page" || payload.page_no !== target.page_no) return;
	reread.running = false;
	if (!payload.ok) {
		reread.error = payload.error;
		return;
	}
	toast.success(`Page re-read. The new version scores ${payload.score}.`);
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
</script>

<template>
	<div
		class="flex flex-col px-4 pt-3.5 pb-4 focus:outline-none"
		role="group"
		tabindex="-1"
		aria-label="Selected spot"
	>
		<div v-if="detail.loading && !issue" class="space-y-3" aria-busy="true">
			<div>
				<Skeleton class="h-3.5 w-2/3 rounded-4" />
				<Skeleton class="mt-3 h-5 w-1/2 rounded-4" />
				<Skeleton class="mt-2 h-3.5 w-full rounded-4" />
			</div>
			<div class="flex items-center gap-2">
				<Skeleton class="h-7 w-28 rounded-4" />
				<Skeleton class="ml-auto h-7 w-24 rounded-4" />
				<Skeleton class="h-7 w-24 rounded-4" />
			</div>
		</div>
		<div
			v-else-if="detail.error"
			class="flex flex-1 flex-col items-center justify-center gap-3 text-center"
		>
			<p class="text-p-sm text-ink-gray-7" role="alert">
				{{ errorText(detail.error, "Could not load this spot.") }}
			</p>
			<Button
				v-if="!isGone"
				size="sm"
				class="touch:h-10"
				label="Try again"
				icon-left="lucide-rotate-cw"
				:loading="detail.loading"
				@click="detail.reload()"
			/>
		</div>
		<div v-else-if="issue" class="flex flex-1 flex-col gap-3">
			<div>
				<p class="text-p-sm text-ink-gray-5 [overflow-wrap:anywhere]">
					<template v-if="isOpen">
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
								issue.severity === 'blocks' ? 'text-ink-red-7' : 'text-ink-amber-8'
							"
							>{{ severityLabel(issue) }}</span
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

			<Alert
				v-if="isOpen && issue.read_only"
				theme="gray"
				title="You can only read this spot"
				description="Changing it needs edit access to this document and its wiki. Ask someone who has it to fix the spot or mark it as fine."
				:dismissible="false"
			/>
			<template v-if="editable">
				<template v-if="fixes.length && !asking">
					<RadioGroup v-if="fixes.length > 1" v-model="choice" padded aria-label="Fix">
						<Radio
							v-for="fix in fixes"
							:key="fix.id"
							class="[&_[data-slot=description]]:text-ink-gray-7 touch:min-h-11"
							:value="fix.id"
							:description="fix.id === choice ? fixDetail(fix) : undefined"
						>
							<template #label>
								{{ fix.label }}
								<Badge
									v-if="fix.recommended"
									class="ml-1 align-middle"
									label="Suggested"
									theme="blue"
									variant="subtle"
									size="sm"
								/>
							</template>
						</Radio>
					</RadioGroup>
					<div v-else class="flex items-start gap-2">
						<span
							class="mt-0.5 lucide-wand-sparkles size-4 shrink-0 text-ink-gray-6"
							aria-hidden="true"
						/>
						<div class="min-w-0">
							<p class="text-base leading-normal text-ink-gray-8">
								{{ fixes[0].label }}
							</p>
							<p class="text-sm leading-normal text-ink-gray-7">
								{{ fixDetail(fixes[0]) }}
							</p>
						</div>
					</div>
					<p
						v-if="chosen?.warning"
						class="flex items-start gap-1.5 text-p-sm text-ink-gray-7"
					>
						<span
							class="lucide-triangle-alert mt-0.5 size-4 shrink-0 text-ink-amber-6"
							aria-hidden="true"
						/>
						{{ chosen.warning }}
					</p>
					<div v-if="chosen?.on_request" class="space-y-1.5">
						<div class="flex flex-wrap items-center gap-2">
							<TextInput
								v-model="reread.instruction"
								class="min-w-48 flex-1 touch:[&_input]:h-10"
								size="sm"
								placeholder="What should change?"
								aria-label="What should change (optional)"
								:disabled="reread.running"
								@keydown.enter.exact="startReread"
							/>
							<Button
								variant="solid"
								class="touch:h-10"
								icon-left="lucide-scan-text"
								label="Re-read page"
								:loading="reread.running"
								@click="startReread"
							/>
						</div>
						<p v-if="reread.running" class="text-sm text-ink-gray-5" role="status">
							Reading the page. This takes 10 to 30 seconds.
						</p>
						<p
							v-if="reread.error"
							class="text-sm text-ink-red-7 [overflow-wrap:anywhere]"
							role="alert"
						>
							{{ reread.error }}
						</p>
					</div>
				</template>

				<p v-if="blocker && !asking" id="apply-blocker" class="text-p-sm text-ink-gray-6">
					{{ blocker }}
				</p>
				<AskAssistantBox
					v-if="asking"
					ref="askBox"
					:import-name="importName"
					:issue="issue"
					@close="closeAsk"
				/>
				<div
					v-else
					class="sticky -bottom-4 -mx-4 mt-auto -mb-4 flex flex-wrap items-center gap-2 bg-surface-base px-4 pt-1 pb-4"
				>
					<Button
						v-if="canUseAssistant()"
						ref="askButton"
						variant="ghost"
						size="sm"
						class="touch:h-10"
						icon-left="lucide-sparkles"
						label="Ask assistant"
						@click="asking = true"
					/>
					<div class="ml-auto flex items-center gap-2">
						<Button
							variant="subtle"
							class="touch:h-10"
							label="Mark as fine"
							:loading="acceptCall.loading"
							@click="accept"
						/>
						<Button
							:variant="chosen?.on_request ? 'subtle' : 'solid'"
							label="Apply fix"
							class="touch:h-10"
							:disabled="!canApply"
							:aria-describedby="blocker ? 'apply-blocker' : undefined"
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
					class="lucide-circle-check size-4 shrink-0 text-ink-green-7"
					aria-hidden="true"
				/>
				<p class="min-w-0 flex-1 text-p-sm text-ink-gray-7 [overflow-wrap:anywhere]">
					{{ settledText }}
				</p>
				<Button
					v-if="!issue.read_only"
					size="sm"
					class="touch:h-10"
					label="Reopen"
					:loading="reopenCall.loading"
					@click="reopen"
				/>
			</div>
		</div>
	</div>
</template>
