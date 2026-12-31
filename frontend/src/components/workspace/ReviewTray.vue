<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from "vue";
import { useEventListener } from "@vueuse/core";
import { Badge, Button, LoadingIndicator, toast } from "frappe-ui";
import AutoFixDialog from "@/components/workspace/AutoFixDialog.vue";
import DoneList from "@/components/workspace/DoneList.vue";
import SpotActions from "@/components/workspace/SpotActions.vue";
import SpotFilters from "@/components/workspace/SpotFilters.vue";
import SpotList from "@/components/workspace/SpotList.vue";
import TrayGrip from "@/components/workspace/TrayGrip.vue";
import { reviewCall, submitCall } from "@/components/review/calls";
import { spotAnnouncement } from "@/components/review/copy";
import { ALL, matchesFilter, spotFilters } from "@/components/review/filters";
import { plural } from "@/utils/format";
import { useSocket } from "@/socket";

const props = defineProps({
	importName: { type: String, required: true },
	review: { type: Object, required: true },
	// Open spots in queue order.
	issues: { type: Array, required: true },
	selectedId: { type: String, default: null },
	// A sheet on the bottom edge that cannot move, for narrow screens.
	docked: { type: Boolean, default: false },
});
const emit = defineEmits([
	"select",
	"clear",
	"changed",
	"loaded",
	"hover",
	"choose",
	"move",
	"dock",
]);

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

const announcement = ref("");
const filterKey = ref(ALL);
const filters = computed(() => spotFilters(props.issues));
const filter = computed(() => filters.value.find(({ key }) => key === filterKey.value));
const shown = computed(() =>
	props.issues.filter((issue) => matchesFilter(issue, filterKey.value))
);
const position = computed(() => shown.value.findIndex((issue) => issue.id === props.selectedId));

function showOnly(key) {
	filterKey.value = key;
	announce(`${filter.value.label}: showing ${plural(filter.value.count, "spot")}.`);
}

watch(filters, (now, before) => {
	if (filterKey.value === ALL || filter.value) return;
	const { label } = before.find(({ key }) => key === filterKey.value);
	if (props.issues.length && !shown.value.length)
		announce(`${label}: no spots left. Showing all open spots.`);
	filterKey.value = ALL;
});
// A link, the PDF or Done can open a spot that the filter hides.
watch(
	() => [props.selectedId, props.issues],
	() => {
		if (props.issues.some(({ id }) => id === props.selectedId) && position.value === -1)
			filterKey.value = ALL;
	}
);

function announce(text) {
	announcement.value = text;
}

const tray = ref(null);
const spotActions = ref(null);

// A spot fixed from a chat opens with that chat, so Reopen stays at hand.
function openDone(decision) {
	if (decision.exists) emit("select", decision.issue_id);
	if (decision.chat) window.flow.open({ session: decision.chat });
}

function step(by) {
	const next = shown.value[position.value + by];
	if (next) emit("select", next.id);
}

let announcedId = null;
// From a fix until the queue reloads, its count still includes the spot that is gone.
let countIsStale = false;
watch(
	() => props.issues,
	() => (countIsStale = false)
);
function onLoaded(issue) {
	emit("loaded", issue);
	keepFocus();
	if (issue.id === announcedId) return;
	announcedId = issue.id;
	const place = countIsStale ? 0 : position.value + 1;
	announce(spotAnnouncement(issue, place, shown.value.length));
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
	countIsStale = true;
	selectNext();
}

function onAccepted() {
	settled = props.selectedId;
	emit("changed");
	countIsStale = true;
	selectNext();
}

function selectNext(queue = shown.value) {
	const at = queue.findIndex((issue) => issue.id === props.selectedId);
	const next =
		queue.find((issue, index) => index > at && issue.id !== props.selectedId) ||
		queue.find((issue) => issue.id !== props.selectedId);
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
		selectNext(
			before.filter(
				(issue) =>
					issue.id === props.selectedId ||
					(ids.has(issue.id) && matchesFilter(issue, filterKey.value))
			)
		);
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

const autoFix = ref(null);
// The button is disabled while the question loads, so the dialog cannot hand the focus back to it.
function onAutoFixClosed() {
	holdsFocus = true;
	const button = tray.value?.querySelector("[data-auto-fix]");
	if (button) button.focus();
	else keepFocus();
}
const fixing = ref(null);
watch(
	() => props.review.fixing,
	(running) => {
		if (running && !fixing.value) fixing.value = { done: 0, total: summary.value.fixable };
	},
	{ immediate: true }
);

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

function dock() {
	emit("dock");
	announce("The tray is back in its place.");
}

const showsSpot = computed(() => !props.docked || expanded.value);

// A view that goes away takes the focused control with it, and the focus would drop to the page.
let holdsFocus = false;
const trackFocus = (event) => (holdsFocus = Boolean(tray.value?.contains(event.target)));
useEventListener(document, "focusin", trackFocus);
useEventListener(document, "pointerdown", trackFocus);
watch(
	() => [props.selectedId, showDone.value, props.issues],
	async ([spot], [previousSpot]) => {
		if (spot !== previousSpot) expanded.value = true;
		if (!spot) announcedId = null;
		keepFocus(previousSpot);
	}
);

async function keepFocus(previousSpot) {
	await nextTick();
	const focused = document.activeElement;
	if (!holdsFocus || !tray.value || (tray.value.contains(focused) && !focused.disabled)) return;
	const spot = props.selectedId;
	const find = (selector) => tray.value.querySelector(selector);
	const target = spot
		? spotActions.value?.$el
		: (previousSpot && find(`[data-spot-id="${CSS.escape(previousSpot)}"]`)) ||
		  (!showDone.value && find("[data-spot]")) ||
		  find("button:not([data-drag-grip], [disabled])");
	target?.focus({ preventScroll: Boolean(spot) || !previousSpot });
}

function onWindowKeydown(event) {
	// Flow's chat has its own use for this key.
	if (event.defaultPrevented || event.target.closest?.("flow-launcher")) return;
	// The PDF sheet or a collapsed tray hides the fix, so nobody can see what the key would apply.
	if (tray.value.closest("[inert]") || !showsSpot.value) return;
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

const shape = computed(() => {
	if (props.docked) return "w-full rounded-t-6 border-t";
	return allReviewed.value
		? "max-w-full rounded-full border"
		: "w-[36rem] max-w-full rounded-6 border";
});
const handle = computed(() => [
	"flex h-12 items-center pr-2",
	props.docked ? "pl-4" : "cursor-grab touch-none select-none pl-1.5",
]);
// Every view has this height, so the buttons in the header stay where they are.
const body = computed(() => (props.docked ? "h-[min(24.5rem,50dvh)]" : "h-[min(21rem,60vh)]"));
const iconButton = { variant: "ghost", size: "sm", class: "touch:size-10" };
</script>

<template>
	<section
		ref="tray"
		class="relative overflow-hidden border-outline-gray-2 bg-surface-base shadow-xl"
		:class="[shape, settling && 'tray-settle']"
		aria-label="Review spots"
		@keydown.esc="onEscape"
		@animationend.self="settling = false"
	>
		<p class="sr-only" role="status">{{ announcement }}</p>
		<template v-if="selectedId">
			<div data-drag-handle :class="[handle, 'gap-1']">
				<TrayGrip v-if="!docked" @move="(x, y) => emit('move', x, y)" @dock="dock" />
				<Button
					variant="ghost"
					size="sm"
					class="touch:h-10"
					:class="docked && '-ml-2'"
					icon-left="lucide-arrow-left"
					:label="filterKey === ALL ? 'All spots' : filter?.label"
					:aria-label="filterKey === ALL ? undefined : `Back to ${filter?.label}`"
					@click="emit('clear')"
				/>
				<div class="ml-auto flex items-center gap-1">
					<template v-if="position !== -1">
						<span class="mr-1 text-sm tabular-nums text-ink-gray-5">
							{{ position + 1 }} of {{ shown.length }}
						</span>
						<Button
							v-bind="iconButton"
							icon="lucide-chevron-left"
							label="Previous spot"
							:disabled="position === 0"
							@click="step(-1)"
						/>
						<Button
							v-bind="iconButton"
							icon="lucide-chevron-right"
							label="Next spot"
							:disabled="position === shown.length - 1"
							@click="step(1)"
						/>
					</template>
					<Button
						v-if="docked"
						v-bind="iconButton"
						:icon="expanded ? 'lucide-chevron-down' : 'lucide-chevron-up'"
						:label="expanded ? 'Collapse spot' : 'Expand spot'"
						:aria-expanded="expanded"
						@click="expanded = !expanded"
					/>
				</div>
			</div>
			<SpotActions
				v-show="showsSpot"
				ref="spotActions"
				:key="selectedId"
				class="overflow-y-auto overscroll-contain border-t border-outline-gray-1"
				:class="docked ? body : 'max-h-[min(28rem,60vh)] min-h-[min(21rem,60vh)]'"
				:import-name="importName"
				:issue-id="selectedId"
				:fingerprint="issues.find(({ id }) => id === selectedId)?.fingerprint"
				@changed="emit('changed')"
				@applied="onApplied"
				@accepted="onAccepted"
				@loaded="onLoaded"
				@choose="emit('choose', $event)"
			/>
		</template>

		<template v-else-if="showDone">
			<div data-drag-handle :class="[handle, 'gap-2']">
				<TrayGrip v-if="!docked" @move="(x, y) => emit('move', x, y)" @dock="dock" />
				<Button
					v-bind="iconButton"
					:class="docked && '-ml-2'"
					icon="lucide-arrow-left"
					label="Back"
					@click="showDone = false"
				/>
				<h2 data-no-drag class="cursor-default text-base-semibold text-ink-gray-9">
					Done
				</h2>
				<span
					v-if="done.length"
					data-no-drag
					class="cursor-default text-sm tabular-nums text-ink-gray-5"
					>{{ done.length }}</span
				>
			</div>
			<DoneList
				class="border-t border-outline-gray-1"
				:class="body"
				:decisions="done"
				:read-only="readOnly"
				:undoing="undoing"
				@open="openDone"
				@undo="undo"
			/>
		</template>

		<div
			v-else-if="allReviewed"
			data-drag-handle
			:class="[handle, docked ? '' : '!h-10 !pr-1.5', 'gap-2']"
		>
			<TrayGrip v-if="!docked" @move="(x, y) => emit('move', x, y)" @dock="dock" />
			<span
				class="lucide-circle-check size-4 shrink-0 text-ink-green-7"
				aria-hidden="true"
			/>
			<h2 data-no-drag class="shrink-0 cursor-default text-base-semibold text-ink-gray-9">
				All reviewed
			</h2>
			<span
				v-if="!readOnly"
				data-no-drag
				class="cursor-default truncate text-sm text-ink-gray-5"
				>Publish when ready</span
			>
			<Button
				:class="docked ? 'ml-auto touch:size-10' : 'ml-1'"
				variant="ghost"
				size="sm"
				icon="lucide-history"
				:label="`Done ${done.length}`"
				tooltip="Done"
				@click="showDone = true"
			/>
		</div>

		<template v-else>
			<div data-drag-handle :class="[handle, 'relative gap-2']">
				<TrayGrip v-if="!docked" @move="(x, y) => emit('move', x, y)" @dock="dock" />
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
				<Badge v-if="readOnly" data-no-drag label="Read only" variant="outline" />
				<p
					v-if="summary.blocks && !(expanded && filters.length)"
					data-no-drag
					class="min-w-0 cursor-default truncate text-sm text-ink-red-7"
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
						class="h-full origin-left bg-surface-green-5 transition-transform duration-300 ease-out-strong motion-reduce:transition-none"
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
						data-auto-fix
						v-bind="iconButton"
						icon="lucide-wand-sparkles"
						:label="`Auto-fix ${plural(summary.fixable, 'spot')}`"
						tooltip="Auto-fix"
						:loading="autoFix?.loading"
						@click="autoFix.ask()"
					/>
					<Button
						v-bind="iconButton"
						icon="lucide-history"
						:label="`Done ${done.length}`"
						tooltip="Done"
						@click="showDone = true"
					/>
					<Button
						v-bind="iconButton"
						:icon="expanded ? 'lucide-chevron-down' : 'lucide-chevron-up'"
						:label="expanded ? 'Collapse spots' : 'Expand spots'"
						:aria-expanded="expanded"
						@click="expanded = !expanded"
					/>
				</div>
			</div>
			<div v-if="expanded" class="flex flex-col" :class="body">
				<SpotFilters
					v-if="filters.length"
					:model-value="filterKey"
					class="shrink-0 border-b border-outline-gray-1"
					:filters="filters"
					@update:model-value="showOnly"
				/>
				<SpotList
					:key="filterKey"
					class="min-h-0 flex-1"
					:issues="shown"
					:read-only="readOnly"
					@select="emit('select', $event)"
					@hover="emit('hover', $event)"
				/>
			</div>
		</template>
		<AutoFixDialog
			ref="autoFix"
			:import-name="importName"
			@started="fixing = { done: 0, total: $event }"
			@changed="emit('changed')"
			@closed="onAutoFixClosed"
		/>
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
