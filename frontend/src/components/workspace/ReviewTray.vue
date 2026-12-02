<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { Button, TabButtons, dayjs, dialog, toast } from "frappe-ui";
import SpotActions from "@/components/workspace/SpotActions.vue";
import { reviewCall, submitCall } from "@/components/review/calls";
import { issueLocation } from "@/components/review/meta";
import { plural } from "@/utils/format";
import { useSocket } from "@/socket";

const props = defineProps({
	importName: { type: String, required: true },
	review: { type: Object, required: true },
	// Open spots in queue order.
	issues: { type: Array, required: true },
	selectedId: { type: String, default: null },
});
const emit = defineEmits(["select", "clear", "changed", "loaded", "hover", "choose"]);

const expanded = ref(true);
const filter = ref("open");
const filterOptions = computed(() => [
	{ label: `Open ${props.issues.length}`, value: "open" },
	{ label: `Done ${props.review.reviewed.length}`, value: "done" },
]);
const summary = computed(() => props.review.summary);
const headline = computed(() =>
	props.issues.length ? `${plural(props.issues.length, "spot")} to review` : "All reviewed"
);
const headlineDot = computed(() => {
	if (summary.value.blocks) return "bg-surface-red-6";
	return props.issues.length ? "bg-surface-amber-7" : "bg-surface-green-6";
});

const spotActions = ref(null);
const list = ref(null);

function select(id) {
	expanded.value = true;
	emit("select", id);
}

function onApplied(result) {
	emit("changed");
	toast.success(result.wiki ? "Fixed on the wiki" : result.outcome, {
		action: result.decision
			? { label: "Undo", onClick: () => undo(result.decision) }
			: undefined,
	});
	selectNext();
}

function onAccepted() {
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
		if (!wasOpen || ids.has(props.selectedId)) return;
		toast.success("This spot is fixed.");
		selectNext(before.filter((issue) => ids.has(issue.id) || issue.id === props.selectedId));
	}
);

const undoCall = reviewCall("undo");
const undoing = ref(null);

async function undo(decision) {
	undoing.value = decision;
	const done = await submitCall(undoCall, { import_name: props.importName, decision });
	undoing.value = null;
	if (!done) return;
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
		title: `Fix ${spots}?`,
		message: `Wikify applies the suggested fix to ${spots}.`,
		confirmLabel: "Fix all",
		async onConfirm() {
			await fixAllCall.submit({ import_name: props.importName });
			if (fixAllCall.error)
				throw new Error(fixAllCall.error.messages?.[0] || "Could not start Fix all");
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

function onFocusOut(event) {
	if (!event.currentTarget.contains(event.relatedTarget)) emit("hover", null);
}

function onListKeydown(event) {
	const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
	if (!step) return;
	const rows = [...list.value.querySelectorAll("[data-spot]")];
	const at = rows.indexOf(document.activeElement);
	const target = rows[Math.min(Math.max(at + step, 0), rows.length - 1)];
	if (!target) return;
	event.preventDefault();
	target.focus();
}

function onWindowKeydown(event) {
	if (event.key === "Enter" && (event.metaKey || event.ctrlKey) && props.selectedId) {
		event.preventDefault();
		spotActions.value?.apply();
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
</script>

<template>
	<section
		class="w-[min(40rem,calc(100%-1rem))] overflow-hidden rounded-xl border border-outline-gray-2 bg-surface-base shadow-xl"
		aria-label="Review spots"
		@keydown.esc="emit('clear')"
		@mouseleave="emit('hover', null)"
		@focusout="onFocusOut"
	>
		<div class="flex h-11 items-center gap-2 pr-1.5 pl-3">
			<span class="size-2 shrink-0 rounded-full" :class="headlineDot" aria-hidden="true" />
			<span class="truncate text-base font-medium text-ink-gray-8">{{ headline }}</span>
			<span v-if="fixing" class="truncate text-sm tabular-nums text-ink-gray-5">
				Fixing {{ fixing.done }} of {{ fixing.total }}
			</span>
			<div class="ml-auto flex shrink-0 items-center gap-1.5">
				<Button
					v-if="summary.fixable && !fixing"
					size="sm"
					icon-left="lucide-wand-sparkles"
					:label="`Fix all (${summary.fixable})`"
					:loading="fixAllCall.loading"
					@click="confirmFixAll"
				/>
				<TabButtons
					v-if="expanded"
					v-model="filter"
					class="hidden sm:flex"
					:buttons="filterOptions"
				/>
				<Button
					variant="ghost"
					size="sm"
					:icon="expanded ? 'lucide-chevron-down' : 'lucide-chevron-up'"
					:label="expanded ? 'Collapse spots' : 'Expand spots'"
					@click="expanded = !expanded"
				/>
			</div>
		</div>

		<template v-if="expanded">
			<div
				ref="list"
				class="max-h-44 overflow-y-auto border-t border-outline-gray-1 py-1"
				@keydown="onListKeydown"
			>
				<template v-if="filter === 'open'">
					<button
						v-for="issue in issues"
						:key="issue.id"
						data-spot
						class="flex w-full items-center gap-2.5 px-3 py-1.5 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-outline-gray-3"
						:class="
							issue.id === selectedId
								? 'bg-surface-gray-3'
								: 'hover:bg-surface-gray-2'
						"
						:aria-current="issue.id === selectedId ? 'true' : undefined"
						@click="select(issue.id)"
						@mouseenter="emit('hover', issue.id)"
						@focus="emit('hover', issue.id)"
					>
						<span
							class="size-2 shrink-0 rounded-full"
							:class="
								issue.severity === 'blocks'
									? 'bg-surface-red-6'
									: 'bg-surface-amber-7'
							"
							aria-hidden="true"
						/>
						<span class="min-w-0 flex-1 truncate text-base text-ink-gray-8">{{
							issue.title
						}}</span>
						<span class="max-w-[45%] shrink-0 truncate text-sm text-ink-gray-5">
							<template v-if="issue.target.section">
								{{ issue.target.section }} ·
							</template>
							{{ issueLocation(issue) }}
						</span>
					</button>
					<p v-if="!issues.length" class="px-3 py-2 text-sm text-ink-gray-5">
						Nothing left to review. Publish when you are ready.
					</p>
				</template>
				<template v-else>
					<div
						v-for="decision in review.reviewed"
						:key="decision.name"
						class="flex items-center gap-2.5 px-3 py-1.5"
						:class="decision.issue_id === selectedId && 'bg-surface-gray-3'"
					>
						<span
							class="lucide-circle-check size-4 shrink-0 text-ink-green-5"
							aria-hidden="true"
						/>
						<div class="min-w-0 flex-1">
							<button
								v-if="decision.exists"
								data-spot
								class="block max-w-full truncate text-left text-base text-ink-gray-8 hover:underline"
								@click="select(decision.issue_id)"
							>
								{{ decision.issue_title }}
							</button>
							<p v-else class="truncate text-base text-ink-gray-8">
								{{ decision.issue_title }}
							</p>
							<p class="truncate text-sm text-ink-gray-5">
								{{ decisionLabel(decision) }} ·
								{{ dayjs(decision.creation).fromNow() }}
								<span v-if="decision.changed" class="text-ink-amber-6">
									· Changed since you reviewed it</span
								>
							</p>
						</div>
						<Button
							v-if="decision.can_undo"
							size="sm"
							icon-left="lucide-undo-2"
							label="Undo"
							:loading="undoing === decision.name"
							@click="undo(decision.name)"
						/>
					</div>
					<p v-if="!review.reviewed.length" class="px-3 py-2 text-sm text-ink-gray-5">
						Spots you fix or mark as fine show up here.
					</p>
				</template>
			</div>
			<SpotActions
				v-if="selectedId"
				ref="spotActions"
				:key="selectedId"
				class="border-t border-outline-gray-1"
				:import-name="importName"
				:issue-id="selectedId"
				@close="emit('clear')"
				@changed="emit('changed')"
				@applied="onApplied"
				@accepted="onAccepted"
				@loaded="emit('loaded', $event)"
				@choose="emit('choose', $event)"
			/>
		</template>
	</section>
</template>
