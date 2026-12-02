<script setup>
import { computed, onMounted, onUnmounted, reactive, ref, watch } from "vue";
import {
	Alert,
	Badge,
	Button,
	FormControl,
	LoadingIndicator,
	dayjs,
	toast,
	useCall,
} from "frappe-ui";
import MarkdownPreview from "@/components/MarkdownPreview.vue";
import RereadPanel from "@/components/review/RereadPanel.vue";
import SuggestionCard from "@/components/review/SuggestionCard.vue";
import { CATEGORIES, issueLocation, severityBadge } from "@/components/review/meta";
import { setPage, setWikiPage } from "@/data/agentContext";
import { useSocket } from "@/socket";

const props = defineProps({
	importName: { type: String, required: true },
	issueId: { type: String, required: true },
	queue: { type: Array, default: () => [] },
});
const emit = defineEmits(["open", "close", "changed", "pages"]);

const detail = useCall({
	url: "/api/v2/method/wikify.api.review.get_issue",
	params: () => ({ import_name: props.importName, issue_id: props.issueId }),
	refetch: true,
});
const issue = computed(() => detail.data);
const editable = computed(
	() => issue.value && !issue.value.read_only && issue.value.status === "open"
);

const choice = ref(null);
const value = ref("");
const showCurrent = ref(false);
const reread = reactive({ running: false, error: "" });
const assistant = reactive({ instruction: "", running: false, error: "" });

watch(issue, (found, before) => {
	reread.running = Boolean(found?.reading);
	assistant.running = Boolean(found?.asking);
	if (found?.id !== before?.id) Object.assign(assistant, { instruction: "", error: "" });
	choice.value = reread.running
		? "reparse"
		: found?.suggestions.find((s) => s.recommended)?.id ?? null;
	reread.error = "";
	value.value = "";
	showCurrent.value = false;
	if (found) emit("pages", found.pages, found.regions || []);
	attachAgentContext(found);
});

const position = computed(() => props.queue.findIndex((i) => i.id === props.issueId));
const prevId = computed(() => props.queue[position.value - 1]?.id);
const nextId = computed(() => props.queue[position.value + 1]?.id);
const latest = computed(() => issue.value?.history[0]);
const settledTitle = computed(() => {
	if (!latest.value || latest.value.action === "accepted") return "Marked as fine";
	return `Fixed: ${latest.value.outcome}`;
});
const changedAfterFix = computed(
	() =>
		latest.value?.action === "applied" && latest.value.wiki_document && !latest.value.can_undo
);
const chosen = computed(() => issue.value?.suggestions.find((s) => s.id === choice.value));
const canApply = computed(
	() => chosen.value && !chosen.value.on_request && (!chosen.value.options || value.value)
);
const canAsk = computed(() => editable.value && issue.value.target.wiki_document);

const applyCall = reviewCall("apply");
const acceptCall = reviewCall("accept");
const reopenCall = reviewCall("reopen");
const undoCall = reviewCall("undo");
const previewCall = reviewCall("preview_reparse");
const askCall = reviewCall("ask");

async function ask() {
	assistant.error = "";
	assistant.running = true;
	if (!(await run(askCall, { instruction: assistant.instruction }))) assistant.running = false;
}

async function startReread(instruction) {
	reread.error = "";
	reread.running = true;
	await previewCall.submit({
		import_name: props.importName,
		page_no: issue.value.target.page_no,
		instruction,
	});
	if (previewCall.error) {
		reread.running = false;
		reread.error = previewCall.error.messages?.[0] || "Could not start the re-read";
	}
}

function onPreview(payload) {
	if (payload.import !== props.importName) return;
	if (payload.issue_id) return onAnswer(payload);
	const target = issue.value?.target;
	if (target?.doctype !== "Source Page") return;
	if (payload.page_no !== target.page_no) return;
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
	assistant.instruction = "";
	toast.success("The assistant's edit is ready. Check the change, then apply it.");
	detail.reload();
}

const socket = useSocket();
onMounted(() => socket?.on("wikify_review_preview", onPreview));
onUnmounted(() => socket?.off("wikify_review_preview", onPreview));

async function apply() {
	const result = await run(applyCall, {
		suggestion: choice.value,
		value: value.value,
		fingerprint: issue.value.fingerprint,
	});
	if (!result) return;
	emit("changed");
	toast.success(result.wiki ? "Fixed on the wiki" : result.outcome);
	goNext();
}

async function undo() {
	if (!(await run(undoCall, { decision: latest.value.name }))) return;
	toast.success("Fix undone");
	emit("changed");
	detail.reload();
}

async function accept() {
	if (!(await run(acceptCall))) return;
	emit("changed");
	goNext();
}

async function reopen() {
	if (!(await run(reopenCall))) return;
	emit("changed");
	detail.reload();
}

function goNext(queue = props.queue) {
	const at = queue.findIndex((i) => i.id === props.issueId);
	const next =
		queue.find((i, index) => index > at && i.id !== props.issueId) ||
		props.queue.find((i) => i.id !== props.issueId);
	if (next) emit("open", next.id);
	else emit("close");
}

// Applying here moves on before the queue reloads, so a vanished item was fixed elsewhere,
// such as by the agent.
watch(
	() => props.queue,
	(queue, before) => {
		const ids = new Set(queue.map((i) => i.id));
		if (ids.has(props.issueId) || !before?.some((i) => i.id === props.issueId)) return;
		toast.success("This spot is fixed.");
		goNext(before.filter((i) => ids.has(i.id) || i.id === props.issueId));
	}
);

async function run(call, params = {}) {
	await call.submit({ import_name: props.importName, issue_id: props.issueId, ...params });
	if (call.error) {
		toast.error(call.error.messages?.[0] || "Something went wrong");
		return null;
	}
	return call.data;
}

function reviewCall(method) {
	return useCall({
		url: `/api/v2/method/wikify.api.review.${method}`,
		method: "POST",
		immediate: false,
	});
}

function attachAgentContext(found) {
	if (!found) return;
	const { wiki_document, section, doctype, name, page_no } = found.target;
	if (wiki_document) setWikiPage({ name: wiki_document, label: section || "Wiki page" });
	else if (doctype === "Source Page") setPage({ name, label: `Page ${page_no}` });
}

function decisionText(decision) {
	const what =
		decision.action === "accepted" ? "Marked as fine" : decision.outcome || "Fix applied";
	const asked = decision.instruction ? ` (you asked: "${decision.instruction}")` : "";
	return `${what}${asked}, ${dayjs(decision.creation).fromNow()}`;
}
</script>

<template>
	<div class="flex min-h-0 flex-1 flex-col">
		<div
			class="flex shrink-0 items-center gap-1 border-b border-outline-gray-1 px-3 py-1.5 sm:px-5"
		>
			<Button
				variant="ghost"
				icon-left="lucide-arrow-left"
				label="All spots"
				@click="emit('close')"
			/>
			<span v-if="position >= 0" class="ml-auto mr-2 text-sm tabular-nums text-ink-gray-5">
				{{ position + 1 }} of {{ queue.length }} open
			</span>
			<Button
				:class="position < 0 && 'ml-auto'"
				variant="ghost"
				icon="lucide-chevron-left"
				label="Previous spot"
				:disabled="!prevId"
				@click="emit('open', prevId)"
			/>
			<Button
				variant="ghost"
				icon="lucide-chevron-right"
				label="Next spot"
				:disabled="!nextId"
				@click="emit('open', nextId)"
			/>
		</div>

		<div v-if="detail.loading && !issue" class="flex flex-1 items-center justify-center">
			<LoadingIndicator class="size-5 text-ink-gray-5" />
		</div>

		<div
			v-else-if="detail.error"
			class="flex flex-1 flex-col items-center justify-center gap-3 text-center"
		>
			<p class="text-base text-ink-gray-7">
				{{ detail.error.messages?.[0] || "Could not load this item" }}
			</p>
			<Button label="Back to all spots" @click="emit('close')" />
		</div>

		<div v-else-if="issue" class="flex min-h-0 flex-1 flex-col">
			<main class="flex min-h-0 flex-1 flex-col">
				<div class="min-h-0 flex-1 space-y-6 overflow-y-auto px-3 pt-5 pb-10 sm:px-6">
					<section class="space-y-3">
						<div class="flex flex-wrap items-center gap-2">
							<Badge
								:label="CATEGORIES[issue.category].label"
								theme="gray"
								variant="subtle"
							/>
							<Badge v-bind="severityBadge(issue)" variant="subtle" />
							<span class="text-sm text-ink-gray-5">
								{{ issueLocation(issue) }}
								<template v-if="issue.target.wiki_document">
									·
									<RouterLink
										:to="{
											name: 'ImportDetail',
											params: { name: importName, tab: 'wiki' },
											query: { page: issue.target.wiki_document },
										}"
										class="hover:text-ink-gray-7 hover:underline"
										>{{ issue.target.section }}</RouterLink
									>
								</template>
								<template v-else-if="issue.target.section">
									· {{ issue.target.section }}</template
								>
							</span>
						</div>
						<p v-if="issue.target.also_on?.length" class="text-sm text-ink-gray-5">
							Also on
							<template
								v-for="(other, index) in issue.target.also_on"
								:key="other.wiki_document"
							>
								<template v-if="index">, </template>
								<RouterLink
									:to="{
										name: 'ImportDetail',
										params: { name: importName, tab: 'wiki' },
										query: { page: other.wiki_document },
									}"
									class="hover:text-ink-gray-7 hover:underline"
									>{{ other.section }}</RouterLink
								>
							</template>
						</p>
						<h2 class="text-xl font-semibold text-ink-gray-9">{{ issue.title }}</h2>
						<p class="max-w-[640px] text-p-base text-ink-gray-7">{{ issue.reason }}</p>
						<div class="flex flex-wrap gap-x-5 gap-y-1.5">
							<div
								v-for="signal in issue.signals"
								:key="signal.label"
								class="text-sm"
							>
								<span class="text-ink-gray-5">{{ signal.label }}</span>
								<span
									class="ml-1.5 tabular-nums text-ink-gray-8"
									:class="signal.mono && 'font-mono'"
									>{{ signal.value }}</span
								>
							</div>
						</div>
						<div v-if="issue.content != null">
							<Button
								variant="ghost"
								size="sm"
								:icon-left="
									showCurrent ? 'lucide-chevron-down' : 'lucide-chevron-right'
								"
								label="The wiki page now"
								@click="showCurrent = !showCurrent"
							/>
							<div
								v-if="showCurrent"
								class="mt-2 max-h-80 overflow-auto rounded-md border border-outline-gray-1 p-3"
							>
								<MarkdownPreview :content="issue.content" />
							</div>
						</div>
						<ul v-if="issue.history.length" class="space-y-1">
							<li
								v-for="decision in issue.history"
								:key="decision.name"
								class="text-sm text-ink-gray-5"
							>
								Tried: {{ decisionText(decision) }}
							</li>
						</ul>
					</section>

					<Alert
						v-if="issue.read_only"
						theme="blue"
						:dismissible="false"
						title="Published. Edit pages in the Wiki app."
					/>
					<Alert
						v-else-if="issue.status === 'settled'"
						theme="green"
						:dismissible="false"
						:title="settledTitle"
						:description="changedAfterFix ? 'This page changed after the fix.' : ''"
					>
						<template #footer>
							<div class="flex gap-2">
								<Button
									v-if="latest?.can_undo"
									label="Undo"
									size="sm"
									icon-left="lucide-undo-2"
									:loading="undoCall.loading"
									@click="undo"
								/>
								<Button
									label="Reopen"
									size="sm"
									:loading="reopenCall.loading"
									@click="reopen"
								/>
							</div>
						</template>
					</Alert>

					<section class="space-y-3">
						<h3 class="text-lg font-semibold text-ink-gray-8">{{ issue.question }}</h3>
						<div role="radiogroup" :aria-label="issue.question" class="space-y-2">
							<SuggestionCard
								v-for="suggestion in issue.suggestions"
								:key="suggestion.id"
								v-model:value="value"
								:suggestion="suggestion"
								:selected="choice === suggestion.id"
								:disabled="!editable"
								@select="choice = suggestion.id"
							>
								<RereadPanel
									:running="reread.running"
									:error="reread.error"
									:disabled="!editable"
									@start="startReread"
								/>
							</SuggestionCard>
						</div>
						<p v-if="!issue.suggestions.length" class="text-p-sm text-ink-gray-5">
							We have no automatic fix for this one. Mark it as fine, or ask the
							assistant below.
						</p>
					</section>

					<section v-if="canAsk" class="space-y-3">
						<FormControl
							v-model="assistant.instruction"
							type="textarea"
							:rows="2"
							label="Tell the assistant what to change"
							description="It edits this wiki page only. You see the change before anything is written."
							:disabled="assistant.running"
						/>
						<div class="flex flex-wrap items-center gap-3">
							<Button
								icon-left="lucide-sparkles"
								label="Ask"
								:loading="assistant.running"
								:disabled="!assistant.instruction.trim()"
								@click="ask"
							/>
							<span v-if="assistant.running" class="text-sm text-ink-gray-5">
								The assistant is editing the page. This takes up to a minute.
							</span>
						</div>
						<Alert
							v-if="assistant.error"
							class="[overflow-wrap:anywhere]"
							theme="red"
							title="The assistant could not edit the page"
							:description="assistant.error"
						/>
					</section>
				</div>

				<footer
					v-if="editable"
					class="sticky bottom-0 flex shrink-0 flex-wrap items-center gap-2 border-t border-outline-gray-1 bg-surface-base px-3 py-3 sm:px-6"
				>
					<Button
						variant="ghost"
						label="Skip for now"
						:disabled="!nextId"
						@click="emit('open', nextId)"
					/>
					<Button
						variant="subtle"
						label="It is fine as is"
						:loading="acceptCall.loading"
						@click="accept"
					/>
					<Button
						class="ml-auto"
						variant="solid"
						theme="gray"
						icon-right="lucide-arrow-right"
						label="Apply and next"
						:disabled="!canApply"
						:loading="applyCall.loading"
						@click="apply"
					/>
				</footer>
			</main>
		</div>
	</div>
</template>
