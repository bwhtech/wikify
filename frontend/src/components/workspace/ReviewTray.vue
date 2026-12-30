<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { Badge, Button, LoadingIndicator, Tooltip, dayjsLocal, dialog, toast } from "frappe-ui";
import SpotActions from "@/components/workspace/SpotActions.vue";
import { reviewCall, submitCall } from "@/components/review/calls";
import { issueLocation } from "@/components/review/meta";
import { ago, errorText, plural } from "@/utils/format";
import { useSocket } from "@/socket";
import { send } from "@/utils/send";

const props = defineProps({
	importName: { type: String, required: true },
	review: { type: Object, required: true },
	// Open spots in queue order.
	issues: { type: Array, required: true },
	selectedId: { type: String, default: null },
});
const emit = defineEmits(["select", "clear", "changed", "loaded", "hover", "choose"]);

const expanded = ref(true);
const settling = ref(false);
const showDone = ref(false);
const readOnly = computed(() => Boolean(props.review.read_only));
const summary = computed(() => props.review.summary);
const done = computed(() => props.review.reviewed);
const total = computed(() => props.issues.length + done.value.length);
const allReviewed = computed(() => !props.issues.length && !props.selectedId && !showDone.value);
// Only the moment the last spot clears gets the settle, not a visit or a trip back from Done.
watch(
	() => !props.issues.length && !props.selectedId,
	(finished) => (settling.value = finished)
);
const position = computed(() => props.issues.findIndex((issue) => issue.id === props.selectedId));

const tray = ref(null);
const spotActions = ref(null);
const list = ref(null);

function select(id) {
	expanded.value = true;
	emit("select", id);
}

// A spot fixed from a chat opens with that chat, so Reopen stays at hand.
function openDone(decision) {
	if (decision.exists) select(decision.issue_id);
	if (decision.chat) window.flow.open({ session: decision.chat });
}

function step(by) {
	const next = props.issues[position.value + by];
	if (next) select(next.id);
}

let settled = null;

function onApplied(result) {
	settled = props.selectedId;
	emit("changed");
	toast.success(result.wiki ? "Fixed on the wiki" : result.outcome, {
		action: result.decision
			? { label: "Undo", onClick: () => undo(result.decision) }
			: undefined,
	});
	selectNext();
}

function onAccepted() {
	settled = props.selectedId;
	emit("changed");
	selectNext();
}

function selectNext(queue = props.issues) {
	const at = queue.findIndex((issue) => issue.id === props.selectedId);
	const next =
		queue.find((issue, index) => index > at && issue.id !== props.selectedId) ||
		props.issues.find((issue) => issue.id !== props.selectedId);
	if (next) emit("select", next.id);
	else emit("clear");
}

// A spot that leaves the queue without a click here was fixed elsewhere, such as by the agent.
watch(
	() => props.issues,
	(queue, before) => {
		const ids = new Set(queue.map((issue) => issue.id));
		const wasOpen = before?.some((issue) => issue.id === props.selectedId);
		const wasSettled = settled === props.selectedId;
		if (!ids.has(settled)) settled = null;
		if (!wasOpen || ids.has(props.selectedId)) return;
		// Unsaved text kept the user on a spot they settled here.
		if (wasSettled) return emit("clear");
		toast.success("This spot is fixed.");
		selectNext(before.filter((issue) => ids.has(issue.id) || issue.id === props.selectedId));
	}
);

const undoCall = reviewCall("undo");
const undoing = ref(null);

async function undo(decision) {
	undoing.value = decision;
	const undone = await submitCall(undoCall, { import_name: props.importName, decision });
	undoing.value = null;
	if (!undone) return;
	toast.success("Fix undone");
	emit("changed");
}

const fixAllCall = reviewCall("fix_all");
const fixing = ref(null);
watch(
	() => props.review.fixing,
	(running) => {
		if (running && !fixing.value) fixing.value = { done: 0, total: summary.value.fixable };
	},
	{ immediate: true }
);

function confirmFixAll() {
	const spots = plural(summary.value.fixable, "spot");
	dialog.confirm({
		title: `Auto-fix ${spots}?`,
		message: `Wikify applies the suggested fix to ${spots}. You can undo any of them from Done.`,
		confirmLabel: "Auto-fix",
		async onConfirm() {
			await send(fixAllCall, { import_name: props.importName });
			if (fixAllCall.error)
				throw new Error(errorText(fixAllCall.error, "Could not start Auto-fix"));
			fixing.value = { done: 0, total: fixAllCall.data.count };
		},
	});
}

function onFixProgress(payload) {
	if (payload.import !== props.importName) return;
	emit("changed");
	if (payload.done < payload.total) {
		fixing.value = { done: payload.done, total: payload.total };
		return;
	}
	fixing.value = null;
	toast.success(`Fixed ${payload.fixed} of ${payload.total} spots`);
}

function onEscape() {
	if (props.selectedId) emit("clear");
	else showDone.value = false;
}

function onFocusOut(event) {
	if (!event.currentTarget.contains(event.relatedTarget)) emit("hover", null);
}

function onListKeydown(event) {
	const by = { ArrowDown: 1, ArrowUp: -1 }[event.key];
	if (!by) return;
	const rows = [...list.value.querySelectorAll("[data-spot]")];
	const at = rows.indexOf(document.activeElement);
	const target = rows[Math.min(Math.max(at + by, 0), rows.length - 1)];
	if (!target) return;
	event.preventDefault();
	target.focus();
}

function onWindowKeydown(event) {
	// Flow's chat has its own use for this key.
	if (event.defaultPrevented || event.target.closest?.("flow-launcher")) return;
	// The PDF sheet covers the fix, so nobody can see what the key would apply.
	if (tray.value.closest("[inert]")) return;
	if (event.key === "Enter" && (event.metaKey || event.ctrlKey) && props.selectedId) {
		event.preventDefault();
		spotActions.value?.submit();
	}
}

const socket = useSocket();
onMounted(() => {
	socket?.on("wikify_review_fix_all", onFixProgress);
	window.addEventListener("keydown", onWindowKeydown);
});
onUnmounted(() => {
	socket?.off("wikify_review_fix_all", onFixProgress);
	window.removeEventListener("keydown", onWindowKeydown);
});

function decisionLabel(decision) {
	if (decision.action === "accepted") return "Marked as fine";
	return decision.outcome || "Fix applied";
}

// The title of a change made from chat or in bulk already is its outcome.
function titleSaysAll(decision) {
	return ["chat", "bulk"].includes(decision.issue_code);
}

const handle = "flex h-12 cursor-grab touch-none select-none items-center";
const grip = "lucide-grip-vertical size-4 shrink-0 text-ink-gray-4";
const rowFocus =
	"focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-outline-gray-3";
</script>

<template>
	<section
		ref="tray"
		class="relative max-w-full overflow-hidden border border-outline-gray-2 bg-surface-base shadow-xl"
		:class="[allReviewed ? 'rounded-full' : 'w-[36rem] rounded-6', settling && 'tray-settle']"
		aria-label="Review spots"
		@keydown.esc="onEscape"
		@mouseleave="emit('hover', null)"
		@focusout="onFocusOut"
		@animationend.self="settling = false"
	>
		<template v-if="selectedId">
			<div data-drag-handle :class="[handle, 'gap-1 pr-2 pl-1.5']">
				<span
					:class="grip"
					title="Drag to move. Double-click to dock."
					aria-hidden="true"
				/>
				<Button
					variant="ghost"
					size="sm"
					icon-left="lucide-arrow-left"
					label="All spots"
					@click="emit('clear')"
				/>
				<div v-if="position !== -1" class="ml-auto flex items-center gap-1">
					<span class="mr-1 text-sm tabular-nums text-ink-gray-5">
						{{ position + 1 }} of {{ issues.length }}
					</span>
					<Button
						variant="ghost"
						size="sm"
						icon="lucide-chevron-left"
						label="Previous spot"
						:disabled="position === 0"
						@click="step(-1)"
					/>
					<Button
						variant="ghost"
						size="sm"
						icon="lucide-chevron-right"
						label="Next spot"
						:disabled="position === issues.length - 1"
						@click="step(1)"
					/>
				</div>
			</div>
			<SpotActions
				ref="spotActions"
				:key="selectedId"
				class="max-h-[min(28rem,60vh)] overflow-y-auto border-t border-outline-gray-1"
				:import-name="importName"
				:issue-id="selectedId"
				:fingerprint="issues[position]?.fingerprint"
				@changed="emit('changed')"
				@applied="onApplied"
				@accepted="onAccepted"
				@loaded="emit('loaded', $event)"
				@choose="emit('choose', $event)"
			/>
		</template>

		<template v-else-if="showDone">
			<div data-drag-handle :class="[handle, 'gap-2 pr-2 pl-1.5']">
				<span
					:class="grip"
					title="Drag to move. Double-click to dock."
					aria-hidden="true"
				/>
				<Button
					variant="ghost"
					size="sm"
					icon="lucide-arrow-left"
					label="Back"
					tooltip="Back"
					@click="showDone = false"
				/>
				<h2 data-no-drag class="cursor-default text-base-semibold text-ink-gray-9">
					Done
				</h2>
				<span data-no-drag class="cursor-default text-sm tabular-nums text-ink-gray-5">{{
					done.length
				}}</span>
			</div>
			<div
				ref="list"
				class="max-h-[min(20rem,50vh)] overflow-y-auto border-t border-outline-gray-1 p-1.5"
				@keydown="onListKeydown"
			>
				<div
					v-for="decision in done"
					:key="decision.name"
					class="group flex h-9 items-center gap-2.5 rounded-4 px-2.5 hover:bg-surface-gray-1 has-[[data-spot]:active]:bg-surface-gray-2"
				>
					<span
						class="lucide-check size-3.5 shrink-0 text-ink-gray-4"
						aria-hidden="true"
					/>
					<button
						v-if="decision.exists || decision.chat"
						data-spot
						class="min-w-0 flex-1 truncate rounded-1 text-left text-base leading-5 text-ink-gray-6 hover:text-ink-gray-8"
						:class="rowFocus"
						:title="decision.issue_title"
						@click="openDone(decision)"
					>
						{{ decision.issue_title }}
						<span v-if="decision.chat" class="sr-only">Opens the chat.</span>
					</button>
					<span
						v-else
						class="min-w-0 flex-1 truncate text-base leading-5 text-ink-gray-6"
						:title="decision.issue_title"
					>
						{{ decision.issue_title }}
					</span>
					<span
						v-if="decision.chat"
						class="lucide-message-square size-3.5 shrink-0 text-ink-gray-4 [@media(hover:hover)]:opacity-0 group-hover:opacity-100 group-has-[[data-spot]:focus-visible]:opacity-100"
						aria-hidden="true"
					/>
					<Tooltip v-if="decision.changed" text="Changed since you reviewed it">
						<span
							class="lucide-triangle-alert size-3.5 shrink-0 text-ink-amber-4"
							role="img"
							aria-label="Changed since you reviewed it"
						/>
					</Tooltip>
					<span
						v-if="!titleSaysAll(decision)"
						class="hidden w-[38%] shrink-0 truncate text-sm leading-5 text-ink-gray-5 sm:block"
						:title="decisionLabel(decision)"
					>
						{{ decisionLabel(decision) }}
					</span>
					<span
						class="w-8 shrink-0 text-right text-sm tabular-nums text-ink-gray-4"
						:title="dayjsLocal(decision.creation).fromNow()"
					>
						{{ ago(decision.creation) }}
					</span>
					<div class="w-7 shrink-0">
						<Button
							v-if="decision.can_undo && !readOnly"
							variant="ghost"
							size="sm"
							icon="lucide-undo-2"
							label="Undo"
							class="[@media(hover:hover)]:opacity-0 focus-visible:opacity-100 group-hover:opacity-100"
							:class="
								undoing === decision.name && '[@media(hover:hover)]:opacity-100'
							"
							:loading="undoing === decision.name"
							@click="undo(decision.name)"
						/>
					</div>
				</div>
				<p v-if="!done.length" class="px-2.5 py-2 text-p-sm text-ink-gray-6">
					Spots you fix or mark as fine show up here.
				</p>
			</div>
		</template>

		<div
			v-else-if="allReviewed"
			data-drag-handle
			class="flex h-10 cursor-grab touch-none select-none items-center gap-2 pr-1.5 pl-1.5"
		>
			<span :class="grip" title="Drag to move. Double-click to dock." aria-hidden="true" />
			<span
				class="lucide-circle-check size-4 shrink-0 text-ink-green-4"
				aria-hidden="true"
			/>
			<h2 data-no-drag class="shrink-0 cursor-default text-base-semibold text-ink-gray-9">
				All reviewed
			</h2>
			<span
				v-if="!readOnly"
				data-no-drag
				class="hidden cursor-default truncate text-sm text-ink-gray-5 sm:inline"
				>Publish when ready</span
			>
			<Button
				class="ml-1"
				variant="ghost"
				size="sm"
				icon="lucide-history"
				:label="`Done ${done.length}`"
				tooltip="Done"
				@click="showDone = true"
			/>
		</div>

		<template v-else>
			<div data-drag-handle :class="[handle, 'relative gap-2 pr-2 pl-1.5']">
				<span
					:class="grip"
					title="Drag to move. Double-click to dock."
					aria-hidden="true"
				/>
				<h2
					data-no-drag
					class="flex shrink-0 cursor-default items-center gap-1.5 text-base-semibold text-ink-gray-9"
				>
					Review
					<Badge :label="String(issues.length)" theme="gray" variant="subtle" />
					<span class="sr-only">{{
						issues.length === 1 ? " open spot" : " open spots"
					}}</span>
				</h2>
				<p
					v-if="summary.blocks"
					data-no-drag
					class="min-w-0 cursor-default truncate text-sm text-ink-red-4"
				>
					{{ plural(summary.blocks, "blocker") }}
				</p>
				<div
					class="absolute inset-x-0 bottom-0 h-0.5 bg-surface-gray-2"
					role="progressbar"
					aria-valuemin="0"
					:aria-valuemax="total"
					:aria-valuenow="done.length"
					:aria-label="`${done.length} of ${total} done`"
					:title="`${done.length} of ${total} done`"
				>
					<div
						class="h-full origin-left bg-surface-green-5 transition-transform duration-300 ease-out-strong"
						:style="{ transform: `scaleX(${done.length / total})` }"
					/>
				</div>
				<div class="ml-auto flex shrink-0 items-center gap-1">
					<div
						v-if="fixing"
						class="flex items-center gap-1.5 px-2 text-sm tabular-nums text-ink-gray-6"
					>
						<LoadingIndicator class="size-3.5" />
						Fixing {{ fixing.done }} of {{ fixing.total }}
					</div>
					<Button
						v-else-if="summary.fixable && !readOnly"
						variant="ghost"
						size="sm"
						icon="lucide-wand-sparkles"
						:label="`Auto-fix ${plural(summary.fixable, 'spot')}`"
						tooltip="Auto-fix"
						:loading="fixAllCall.loading"
						@click="confirmFixAll"
					/>
					<Button
						variant="ghost"
						size="sm"
						icon="lucide-history"
						:label="`Done ${done.length}`"
						tooltip="Done"
						@click="showDone = true"
					/>
					<Button
						variant="ghost"
						size="sm"
						:icon="expanded ? 'lucide-chevron-down' : 'lucide-chevron-up'"
						:label="expanded ? 'Collapse spots' : 'Expand spots'"
						:aria-expanded="expanded"
						@click="expanded = !expanded"
					/>
				</div>
			</div>
			<div
				v-if="expanded"
				ref="list"
				class="max-h-[min(16rem,45vh)] overflow-y-auto border-t border-outline-gray-1 p-1.5"
				@keydown="onListKeydown"
			>
				<button
					v-for="issue in issues"
					:key="issue.id"
					data-spot
					class="flex h-9 w-full items-center gap-2.5 rounded-4 px-2.5 text-left hover:bg-surface-gray-2 active:bg-surface-gray-3"
					:class="rowFocus"
					@click="select(issue.id)"
					@mouseenter="emit('hover', issue.id)"
					@focus="emit('hover', issue.id)"
				>
					<span
						class="size-2 shrink-0 rounded-full"
						:class="
							issue.severity === 'blocks' ? 'bg-surface-red-6' : 'bg-surface-amber-7'
						"
						aria-hidden="true"
					/>
					<span v-if="issue.severity === 'blocks'" class="sr-only"
						>Blocks publishing:</span
					>
					<span class="min-w-0 flex-1 truncate text-base text-ink-gray-8">
						{{ issue.title }}
					</span>
					<template v-if="issue.fixable && !readOnly">
						<span
							class="lucide-wand-sparkles size-3.5 shrink-0 text-ink-gray-5"
							aria-hidden="true"
						/>
						<span class="sr-only">Auto-fix fixes this.</span>
					</template>
					<span class="w-16 shrink-0 text-right text-sm tabular-nums text-ink-gray-5">
						{{ issueLocation(issue) }}
					</span>
				</button>
			</div>
		</template>
	</section>
</template>

<style scoped>
@keyframes tray-settle {
	from {
		opacity: 0;
		transform: scale(0.96);
	}
}
@keyframes tray-fade {
	from {
		opacity: 0;
	}
}
.tray-settle {
	transform-origin: bottom center;
	animation: tray-settle 250ms theme("transitionTimingFunction.out-strong");
}
@media (prefers-reduced-motion: reduce) {
	.tray-settle {
		animation-name: tray-fade;
	}
}
</style>
