<script setup>
import { computed, nextTick, ref, watch } from "vue";
import { Button, TextInput } from "frappe-ui";
import { useTreeDrag } from "@/composables/useTreeDrag";
import { plural } from "@/utils/plural";
import {
	countSpots,
	groupNames,
	keyAction,
	pathTo,
	rowIndent,
	rowSpots,
	treeRows,
} from "@/utils/wikiTree";

const props = defineProps({
	// Nested pages, as { name, title, children }.
	nodes: { type: Array, required: true },
	label: { type: String, default: "Wiki pages" },
	// The open page. Its row is revealed when it changes or moves.
	selected: { type: String, default: null },
	// A page highlighted for a moment instead of the open one. Closed groups stay closed for it.
	peek: { type: String, default: null },
	issues: { type: Array, default: () => [] },
	// Page name to a line under its title.
	captions: { type: Object, default: () => ({}) },
	// Height of the tray that can cover the end of the list, in pixels.
	bottomSpace: { type: Number, default: 0 },
	// Whether rows can be dragged, and moved with Alt and an arrow key.
	movable: { type: Boolean, default: false },
	// Whether a dragged page may go to the place of a move.
	canDrop: { type: Function, default: () => true },
});
// "move" has a move of utils/treeMoves.js, "step" a page name and -1 or 1.
const emit = defineEmits(["select", "move", "step"]);
const filter = defineModel("filter", { type: String, default: "" });
// Names of the closed groups, kept by the parent so they outlive a hidden tree.
const closed = defineModel("closed", { type: Set, default: () => new Set() });

const filtering = computed(() => Boolean(filter.value.trim()));
// A filter opens every group it keeps. Closing one then holds only until the text changes.
const closedInFilter = ref(new Set());
watch(filter, () => (closedInFilter.value = new Set()));

const rows = computed(() =>
	treeRows(props.nodes, {
		closed: filtering.value ? closedInFilter.value : closed.value,
		query: filter.value,
	})
);
const groups = computed(() => groupNames(props.nodes));
const allClosed = computed(() => groups.value.every((name) => closed.value.has(name)));
const spots = computed(() => countSpots(props.issues));
const current = computed(() => props.peek || props.selected);

function setClosed(name, close) {
	const names = filtering.value ? closedInFilter : closed;
	const next = new Set(names.value);
	if (close) next.add(name);
	else next.delete(name);
	names.value = next;
}

function toggle(row) {
	setClosed(row.name, row.expanded);
	focusRow(row.name);
}

function toggleAll() {
	closed.value = new Set(allClosed.value ? [] : groups.value);
}

function open(row) {
	if (row.hasChildren) setClosed(row.name, false);
	emit("select", row.name);
}

const list = ref(null);
const focused = ref(null);
const isVisible = (name) => rows.value.some((row) => row.name === name);
// The one row that Tab reaches: the last focused one, or the closed group that hides it.
const tabStop = computed(() => {
	const path = pathTo(props.nodes, focused.value || props.selected);
	return path.findLast(isVisible) || rows.value[0]?.name;
});

function onRowKeydown(event, row) {
	// Keys pressed in a control inside the row are its own.
	if (event.target !== event.currentTarget) return;
	const step = { ArrowUp: -1, ArrowDown: 1 }[event.key];
	if (step && event.altKey && canMove.value) {
		event.preventDefault();
		emit("step", row.name, step);
		return;
	}
	if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
	if (event.key === "Enter" || event.key === " ") {
		event.preventDefault();
		open(row);
		return;
	}
	const action = keyAction(rows.value, row.name, event.key);
	if (/^(Arrow|Home$|End$)/.test(event.key)) event.preventDefault();
	if (action?.toggle) toggle(row);
	else if (action) focusRow(action.focus);
}

async function focusRow(name) {
	focused.value = name;
	await nextTick();
	rowElement(name)?.focus({ preventScroll: true });
	scrollToRow(name);
}

function rowElement(name) {
	return name && list.value?.querySelector(`[data-page="${CSS.escape(name)}"]`);
}

function isInView(name) {
	const row = rowElement(name)?.getBoundingClientRect();
	const view = list.value?.getBoundingClientRect();
	return Boolean(row) && row.bottom > view.top && row.top < view.bottom;
}

// scrollIntoView would also move the clipped boxes around the tree.
function scrollToRow(name) {
	const row = rowElement(name)?.getBoundingClientRect();
	if (!row) return;
	const view = list.value.getBoundingClientRect();
	const bottom = view.bottom - Math.min(props.bottomSpace, view.height / 2);
	if (row.top < view.top) list.value.scrollTop += row.top - view.top;
	else if (row.bottom > bottom) list.value.scrollTop += row.bottom - bottom;
}

async function reveal(name) {
	const path = pathTo(props.nodes, name);
	if (!path.length) return;
	const above = path.slice(0, -1);
	if (above.some((group) => closed.value.has(group)))
		closed.value = new Set([...closed.value].filter((group) => !above.includes(group)));
	if (filtering.value && !isVisible(name)) filter.value = "";
	await nextTick();
	scrollToRow(name);
}

watch(
	() => pathTo(props.nodes, props.selected).join("/"),
	() => {
		focused.value = props.selected;
		reveal(props.selected);
	},
	{ immediate: true }
);
watch(current, async (name) => {
	await nextTick();
	scrollToRow(name);
});
// The tray can grow over the open page's row. A row the user scrolled away from stays away.
watch(
	() => props.bottomSpace,
	() => isInView(current.value) && scrollToRow(current.value),
	{ flush: "post" }
);

function onFilterKeydown(event) {
	if (event.key === "Escape" && filter.value) {
		event.stopPropagation();
		filter.value = "";
	} else if (event.key === "ArrowDown" && rows.value.length) {
		event.preventDefault();
		focusRow(filtering.value ? rows.value[0].name : tabStop.value);
	}
}

const filterBox = ref(null);
function clearFilter() {
	filter.value = "";
	filterBox.value?.focus();
}

function spotText({ count, blocks }) {
	return plural(count, "open spot") + (blocks ? `, ${blocks} blocking` : "");
}

const shownRows = computed(() =>
	rows.value.map((row) => {
		const found = rowSpots(row, spots.value);
		return { ...row, spots: found.count ? { ...found, text: spotText(found) } : null };
	})
);

// A filter hides the pages between two rows, so a place in it says too little.
const canMove = computed(() => props.movable && !filtering.value);
const ghost = ref(null);
const { dragged, target, onPointerDown } = useTreeDrag({
	list,
	ghost,
	rows,
	canDrag: () => canMove.value,
	canDrop: (move) => props.canDrop(move),
	openGroup: (name) => setClosed(name, false),
	onDrop: (move) => emit("move", move),
});
const CHEVRON = 24;
const titleStart = (level) => rowIndent(level) + (groups.value.length ? 2 : 8);

defineExpose({ reveal, focusRow });
</script>

<template>
	<div class="flex min-h-0 flex-1 flex-col">
		<p v-if="!nodes.length" class="px-4 py-8 text-center text-sm text-ink-gray-6">
			This wiki has no pages
		</p>
		<template v-else>
			<div class="flex shrink-0 items-center gap-1 px-2 pb-2">
				<TextInput
					ref="filterBox"
					v-model="filter"
					type="search"
					size="sm"
					class="min-w-0 flex-1 touch:[&_input]:h-10"
					placeholder="Filter pages"
					aria-label="Filter pages by title"
					@keydown="onFilterKeydown"
				>
					<template #prefix>
						<span class="lucide-search size-4 text-ink-gray-5" aria-hidden="true" />
					</template>
					<template v-if="filter" #suffix>
						<Button
							variant="ghost"
							size="xs"
							icon="lucide-x"
							class="touch:size-10"
							label="Clear filter"
							@click="clearFilter"
						/>
					</template>
				</TextInput>
				<Button
					v-if="groups.length"
					variant="ghost"
					size="sm"
					class="touch:size-10"
					:disabled="filtering"
					:icon="allClosed ? 'lucide-chevrons-up-down' : 'lucide-chevrons-down-up'"
					:label="allClosed ? 'Expand all' : 'Collapse all'"
					:tooltip="allClosed ? 'Expand all' : 'Collapse all'"
					@click="toggleAll"
				/>
			</div>
			<p class="sr-only" role="status">
				{{ filtering ? `${plural(rows.length, "page")} shown` : "" }}
			</p>
			<div
				v-if="!rows.length"
				class="flex flex-col items-center gap-2 px-4 py-6 text-center"
			>
				<p class="line-clamp-3 max-w-full break-words text-sm text-ink-gray-6">
					No page title has “{{ filter.trim() }}”
				</p>
				<Button size="sm" class="touch:h-10" label="Clear filter" @click="clearFilter" />
			</div>
			<div
				v-else
				ref="list"
				role="tree"
				:aria-label="label"
				class="min-h-0 flex-1 space-y-0.5 overflow-y-auto px-2 pt-0.5"
				:style="{ paddingBottom: `${Math.max(bottomSpace, 40)}px` }"
			>
				<div
					v-for="row in shownRows"
					:key="row.name"
					role="treeitem"
					:data-page="row.name"
					:aria-level="row.level"
					:aria-posinset="row.position"
					:aria-setsize="row.siblings"
					:aria-expanded="row.hasChildren ? row.expanded : undefined"
					:aria-selected="row.name === current"
					:aria-current="row.name === current ? 'page' : undefined"
					:aria-label="row.spots ? `${row.title}, ${row.spots.text}` : row.title"
					:aria-describedby="captions[row.name] ? `tree-tags-${row.name}` : undefined"
					:tabindex="row.name === tabStop ? 0 : -1"
					:aria-keyshortcuts="canMove ? 'Alt+ArrowUp Alt+ArrowDown' : undefined"
					class="group/row relative flex min-h-[44px] cursor-pointer touch-manipulation select-none items-center gap-1 rounded-4 py-1.5 pr-2 text-sm transition-colors lg:min-h-0"
					:class="[
						row.name === current
							? 'bg-surface-gray-3 text-ink-gray-9'
							: 'text-ink-gray-7 active:bg-surface-gray-3',
						dragged
							? '!cursor-grabbing'
							: row.name !== current &&
							  '[@media(hover:hover)]:hover:bg-surface-gray-2',
						dragged?.name === row.name && 'opacity-40',
						target?.edge === 'inside' &&
							target.row === row.name &&
							'ring-2 ring-inset ring-outline-blue-4',
					]"
					:style="{ paddingLeft: `${titleStart(row.level)}px` }"
					@click="open(row)"
					@focusin="focused = row.name"
					@pointerdown="onPointerDown($event, row)"
					@keydown="onRowKeydown($event, row)"
				>
					<slot name="row-start" :row="row" />
					<button
						v-if="row.hasChildren"
						type="button"
						tabindex="-1"
						class="-my-1.5 flex w-8 shrink-0 items-center justify-center self-stretch rounded-4 text-ink-gray-5 hover:text-ink-gray-8 lg:w-5"
						:aria-label="`${row.expanded ? 'Collapse' : 'Expand'} ${row.title}`"
						@click.stop="toggle(row)"
					>
						<span
							class="lucide-chevron-right size-3.5 transition-transform duration-150 ease-out-strong motion-reduce:transition-none"
							:class="{ 'rotate-90': row.expanded }"
							aria-hidden="true"
						/>
					</button>
					<span
						v-else-if="groups.length"
						class="w-8 shrink-0 lg:w-5"
						aria-hidden="true"
					/>
					<span class="flex min-w-0 flex-1 flex-col gap-0.5">
						<span class="line-clamp-2 break-words" :title="row.title">{{
							row.title
						}}</span>
						<span
							v-if="captions[row.name]"
							:id="`tree-tags-${row.name}`"
							class="truncate text-xs"
							:class="row.name === current ? 'text-ink-gray-7' : 'text-ink-gray-6'"
							:title="captions[row.name]"
							>{{ captions[row.name] }}</span
						>
					</span>
					<span
						v-if="row.spots"
						data-spots
						class="-my-0.5 min-w-[18px] shrink-0 rounded-full px-1.5 py-0.5 text-center text-xs-medium tabular-nums"
						:class="
							row.spots.blocks
								? 'bg-surface-red-2 text-ink-red-7'
								: 'bg-surface-amber-2 text-ink-amber-8'
						"
						:title="row.spots.text"
						>{{ row.spots.count }}</span
					>
					<slot
						v-if="!dragged"
						name="row-end"
						:row="row"
						:focusable="row.name === tabStop"
					/>
					<span
						v-if="target?.row === row.name && target.edge !== 'inside'"
						class="pointer-events-none absolute right-0 h-0.5 rounded-full bg-surface-blue-5"
						:class="target.edge === 'after' ? '-bottom-0.5' : '-top-0.5'"
						:style="{
							left: `${titleStart(target.level) + (groups.length ? CHEVRON : 0)}px`,
						}"
						aria-hidden="true"
					/>
				</div>
			</div>
			<Teleport to="body">
				<div
					v-if="dragged"
					ref="ghost"
					class="pointer-events-none fixed left-0 top-0 z-50 max-w-[220px] truncate rounded-4 border border-outline-gray-2 bg-surface-base px-2 py-1 text-sm text-ink-gray-8 shadow-lg"
					aria-hidden="true"
				>
					{{ dragged.title }}
				</div>
			</Teleport>
		</template>
	</div>
</template>
