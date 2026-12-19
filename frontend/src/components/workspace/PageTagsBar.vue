<script setup>
import { computed, nextTick, onBeforeUnmount, reactive, ref, useId, watch } from "vue";
import { Combobox, LoadingIndicator, MultiSelect, toast } from "frappe-ui";
import { useIsMobile, useMediaQuery } from "@/composables/useMediaQuery";
import { pageFilters, sameValues, useCategoryFilters } from "@/data/categoryFilters";
import {
	addValueLabel,
	createCategoryValue,
	pluralLabel,
	promptCategoryValue,
	singularLabel,
} from "@/utils/addCategoryValue";
import { errorText } from "@/utils/format";

const props = defineProps({
	section: { type: String, required: true },
	tags: { type: Object, default: () => ({}) },
	canWrite: { type: Boolean, default: false },
	// Owned by WikiPane so queued saves survive page switches and track server-confirmed rollback.
	onSave: { type: Function, required: true },
});

const baseId = useId();
const filters = useCategoryFilters();
const isMobile = useIsMobile();
const isCoarse = useMediaQuery("(pointer: coarse)");
const useTouchSize = computed(() => isMobile.value || isCoarse.value);

const tagFilters = computed(() => pageFilters(filters.data));
const visibleFilters = computed(() => {
	if (props.canWrite) return tagFilters.value;
	return tagFilters.value.filter((filter) => pickedChips(filter).length > 0);
});
const showFilterLabel = computed(() => visibleFilters.value.length > 1);
const canAdd = Boolean(window.is_system_manager);

// Separate popover draft from committed/optimistic `props.tags` so toggling checkboxes inside
// the open menu never mutates the chip row or shifts the anchored popover.
const draft = reactive({});
const open = reactive({});
const openedWith = {};
const openedOrder = reactive({});
const firstValue = reactive({});
const creating = reactive({});
const groupEls = new Map();

function setGroupEl(filterName, el) {
	if (el) groupEls.set(filterName, el);
	else groupEls.delete(filterName);
}

function triggerId(filter) {
	return `${baseId}-${filter.name}`;
}

function knownIds(filter) {
	return new Set((filter.values || []).map((value) => value.name));
}

function currentIds(filter) {
	const valid = knownIds(filter);
	return (props.tags?.[filter.name] || []).filter((name) => valid.has(name));
}

function syncDrafts() {
	for (const filter of tagFilters.value) {
		if (open[filter.name]) continue;
		draft[filter.name] = currentIds(filter);
	}
}

watch([tagFilters, () => props.section, () => props.tags], syncDrafts, { immediate: true });

function restoreTriggerFocus(filter) {
	requestAnimationFrame(() => {
		if (!document.activeElement || document.activeElement === document.body) {
			document.getElementById(triggerId(filter))?.focus();
		}
	});
}

// Watch menu open/close transitions so even programmatic closes (e.g. clicking New tag
// and cancelling the dialog) still commit any picks made before opening the prompt,
// and restore focus to the trigger when frappe-ui's FocusScope leaves it on BODY.
watch(
	() => tagFilters.value.map((filter) => [filter.name, Boolean(open[filter.name])]),
	(entries, previous) => {
		const prevByName = Object.fromEntries(previous || []);
		for (const [name, isOpen] of entries) {
			const wasOpen = Boolean(prevByName[name]);
			if (isOpen === wasOpen) continue;
			const filter = tagFilters.value.find((f) => f.name === name);
			if (!filter) continue;
			if (isOpen) {
				const ids = currentIds(filter);
				draft[name] = [...ids];
				openedWith[name] = [...ids];
				openedOrder[name] = new Set(ids);
			} else {
				const picked = draft[name] || [];
				if (!sameValues(openedWith[name] || [], picked)) {
					saveValues(filter, picked);
				}
				restoreTriggerFocus(filter);
			}
		}
	}
);

// Support pressing Enter in the portaled search input when no tags match to create directly.
const activeOpenFilter = computed(
	() => tagFilters.value.find((filter) => open[filter.name] && filter.allow_multiple) || null
);

function onWindowKeydown(event) {
	const filter = activeOpenFilter.value;
	if (!filter || !canAdd || event.key !== "Enter" || creating[filter.name]) return;
	const input = document.activeElement?.closest?.('[data-slot="input"]');
	if (!input) return;
	const trimmed = (input.value || "").trim();
	if (!trimmed || hasMatchingOption(filter, trimmed)) return;
	event.preventDefault();
	event.stopPropagation();
	createTagDirect(filter, trimmed);
}

watch(
	activeOpenFilter,
	(filter) => {
		if (filter) window.addEventListener("keydown", onWindowKeydown, true);
		else window.removeEventListener("keydown", onWindowKeydown, true);
	},
	{ immediate: true }
);
onBeforeUnmount(() => window.removeEventListener("keydown", onWindowKeydown, true));

function optionsFor(filter) {
	return (filter.values || []).map((value) => ({ label: value.label, value: value.name }));
}

// Keep tags that were selected when the menu opened at the top so the popover opens at
// the top of the list instead of scrolled mid-way down.
function multiOptionsFor(filter) {
	const opts = optionsFor(filter);
	const pinned = openedOrder[filter.name];
	if (!pinned?.size) return opts;
	const top = [];
	const rest = [];
	for (const option of opts) {
		if (pinned.has(option.value)) top.push(option);
		else rest.push(option);
	}
	return [...top, ...rest];
}

function singleOptionsFor(filter) {
	const opts = optionsFor(filter);
	if (!opts.length) return [];
	const all = [{ label: filter.empty_label || "Not set", value: "" }, ...opts];
	const current = firstValue[filter.name] ?? "";
	const first = all.filter((option) => option.value === current);
	return [...first, ...all.filter((option) => option.value !== current)];
}

function onSingleOpen(filter, isOpen) {
	if (isOpen) firstValue[filter.name] = currentIds(filter)[0] ?? "";
	else restoreTriggerFocus(filter);
}

function chipsFor(filter, ids) {
	const byName = new Map((filter.values || []).map((value) => [value.name, value.label]));
	return (ids || [])
		.filter((name) => byName.has(name))
		.map((name) => ({ name, label: byName.get(name), filter: filter.name }));
}

function pickedChips(filter) {
	return chipsFor(filter, currentIds(filter));
}

function hasExactMatch(filter, query) {
	const needle = (query || "").trim().toLowerCase();
	if (!needle) return false;
	return (filter.values || []).some((value) => (value.label || "").trim().toLowerCase() === needle);
}

function hasMatchingOption(filter, query) {
	const needle = (query || "").trim().toLowerCase();
	if (!needle) return Boolean(filter.values?.length);
	return (filter.values || []).some((value) =>
		(value.label || "").toLowerCase().includes(needle)
	);
}

function showCreateAction(filter, query) {
	if (!canAdd) return false;
	const trimmed = (query || "").trim();
	if (!trimmed) return true;
	return !hasExactMatch(filter, trimmed);
}

function searchPlaceholder(filter) {
	const singular = singularLabel(filter);
	const article = /^[aeiou]/i.test(singular) ? "an" : "a";
	return `Find ${article} ${singular}`;
}

function createActionLabel(filter, query) {
	const trimmed = (query || "").trim();
	return trimmed ? `Create "${trimmed}"` : `New ${singularLabel(filter)}`;
}

function changeValueLabel(filter) {
	return `Change ${singularLabel(filter)}`;
}

function emptyText(filter) {
	const plural = pluralLabel(filter);
	if (filter.values?.length) return `No matching ${plural}`;
	return canAdd ? `No ${plural} yet` : `No ${plural} yet. Ask an admin to add one.`;
}

function saveValues(filter, rawValues) {
	const valid = knownIds(filter);
	const values = [...new Set((rawValues || []).filter((name) => valid.has(name)))];
	const chips = chipsFor(filter, values);
	return props.onSave(props.section, filter.name, values, chips);
}

async function removeChip(filter, categoryName, index) {
	const next = currentIds(filter).filter((name) => name !== categoryName);
	saveValues(filter, next);
	await nextTick();
	const container = groupEls.get(filter.name);
	const removeButtons = container
		? [...container.querySelectorAll(".page-tag-remove")].filter(
				(el) => el.offsetParent !== null
			)
		: [];
	if (removeButtons.length) {
		const target = removeButtons[Math.min(index, removeButtons.length - 1)];
		target?.focus();
	} else {
		document.getElementById(triggerId(filter))?.focus();
	}
}

function onChipTap(filter) {
	if (!isCoarse.value || !props.canWrite) return;
	if (filter.allow_multiple) {
		open[filter.name] = true;
	} else {
		document.getElementById(triggerId(filter))?.click();
	}
}

function onSingleSelect(filter, value) {
	if (value === null) return;
	const next = value ? [value] : [];
	if (!sameValues(next, currentIds(filter))) saveValues(filter, next);
}

async function createTagDirect(filter, label) {
	const trimmed = (label || "").trim();
	if (!trimmed || creating[filter.name]) return;
	const picked = filter.allow_multiple ? [...(draft[filter.name] || currentIds(filter))] : [];
	creating[filter.name] = true;
	open[filter.name] = false;
	document.getElementById(triggerId(filter))?.focus();
	try {
		const created = await createCategoryValue(filter, trimmed);
		await filters.reload();
		const fresh = tagFilters.value.find((item) => item.name === filter.name) || filter;
		await saveValues(fresh, [...picked, created.name]);
	} catch (error) {
		toast.error(errorText(error, `Could not create ${singularLabel(filter)}`));
	} finally {
		creating[filter.name] = false;
		await nextTick();
		restoreTriggerFocus(filter);
	}
}

function addTag(filter, query) {
	const trimmed = (query || "").trim();
	if (trimmed) {
		createTagDirect(filter, trimmed);
		return;
	}
	const picked = filter.allow_multiple ? [...(draft[filter.name] || currentIds(filter))] : [];
	open[filter.name] = false;
	document.getElementById(triggerId(filter))?.focus();
	promptCategoryValue({
		filter,
		label: "",
		onAdded: async (name) => {
			await filters.reload();
			const fresh = tagFilters.value.find((item) => item.name === filter.name) || filter;
			await saveValues(fresh, [...picked, name]);
		},
	});
}

// Pin leaving chips to their exact flex-wrap coordinates before `position: absolute` so
// non-first chips fade in place instead of snapping to (0, 0).
function onChipBeforeLeave(el) {
	el.style.left = `${el.offsetLeft}px`;
	el.style.top = `${el.offsetTop}px`;
	el.style.width = `${el.offsetWidth}px`;
}

const reservingHeight = computed(() => filters.loading && !filters.data && props.canWrite);
const hasVisibleContent = computed(() => visibleFilters.value.length > 0);
</script>

<template>
	<div v-if="reservingHeight" class="min-h-7 pt-1" aria-hidden="true" />
	<div v-else-if="hasVisibleContent" class="flex flex-col gap-1.5 pt-1">
		<div
			v-for="filter in visibleFilters"
			:key="filter.name"
			:ref="(el) => setGroupEl(filter.name, el)"
			role="group"
			:aria-label="filter.label"
			class="flex flex-wrap items-center gap-1.5"
		>
			<span
				v-if="showFilterLabel"
				class="inline-flex items-center gap-1 pr-1 text-xs font-medium text-ink-gray-6"
			>
				<span
					:class="filter.icon || 'lucide-tags'"
					class="size-3.5 shrink-0"
					aria-hidden="true"
				/>
				<span>{{ filter.label }}</span>
			</span>

			<template v-if="canWrite">
				<TransitionGroup
					tag="div"
					name="tag-chip"
					class="relative flex flex-wrap items-center gap-1.5"
					@before-leave="onChipBeforeLeave"
				>
					<span
						v-for="(chip, index) in pickedChips(filter)"
						:key="chip.name"
						class="page-tag-chip inline-flex h-6 max-w-full items-center gap-1 rounded-full bg-surface-gray-2 pl-2.5 pr-1 text-xs font-medium text-ink-gray-8"
						:class="isCoarse && 'cursor-pointer active:bg-surface-gray-3'"
						@click="onChipTap(filter)"
					>
						<span
							class="min-w-0 max-w-[220px] truncate sm:max-w-[260px]"
							:title="chip.label"
						>
							{{ chip.label }}
						</span>
						<button
							type="button"
							class="page-tag-remove inline-flex size-4 shrink-0 items-center justify-center rounded-full text-ink-gray-6 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3 active:bg-surface-gray-4"
							:aria-label="`Remove ${chip.label}`"
							:title="`Remove ${chip.label}`"
							@click.stop="removeChip(filter, chip.name, index)"
						>
							<span class="lucide-x size-3" aria-hidden="true" />
						</button>
					</span>

					<span
						key="__picker__"
						class="inline-flex h-6 items-center leading-none [&>*]:inline-flex [&>*]:items-center"
					>
						<MultiSelect
							v-if="filter.allow_multiple"
							:id="triggerId(filter)"
							v-model="draft[filter.name]"
							v-model:open="open[filter.name]"
							:size="useTouchSize ? 'lg' : 'sm'"
							:align="isMobile ? 'center' : 'start'"
							variant="ghost"
							:disabled="Boolean(creating[filter.name])"
							:options="multiOptionsFor(filter)"
							:placeholder="searchPlaceholder(filter)"
							:empty-text="emptyText(filter)"
						>
							<template #trigger="{ open: isMenuOpen }">
								<button
									:id="triggerId(filter)"
									type="button"
									aria-haspopup="listbox"
									:aria-expanded="isMenuOpen"
									:aria-busy="creating[filter.name] || undefined"
									:disabled="Boolean(creating[filter.name])"
									:aria-label="addValueLabel(filter)"
									:title="addValueLabel(filter)"
									class="page-tag-trigger relative inline-flex items-center justify-center rounded-full text-xs font-medium transition-[background-color,border-color,color,transform] duration-100 ease-out focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3 active:scale-[0.97] disabled:pointer-events-none disabled:opacity-60"
									:class="[
										pickedChips(filter).length
											? 'size-6'
											: 'h-6 gap-1 border border-outline-gray-2 bg-surface-base px-2.5 text-ink-gray-7',
										isMenuOpen
											? 'bg-surface-gray-3 text-ink-gray-9'
											: pickedChips(filter).length && isCoarse
												? 'bg-surface-gray-2 text-ink-gray-7'
												: pickedChips(filter).length
													? 'text-ink-gray-6'
													: '',
									]"
								>
									<LoadingIndicator
										v-if="creating[filter.name]"
										class="size-3.5 shrink-0"
									/>
									<span
										v-else
										class="lucide-plus size-3.5 shrink-0"
										aria-hidden="true"
									/>
									<span v-if="!pickedChips(filter).length">{{
										creating[filter.name]
											? `Adding ${singularLabel(filter)}...`
											: addValueLabel(filter)
									}}</span>
								</button>
							</template>
							<template #empty>
								<span class="text-ink-gray-6">{{ emptyText(filter) }}</span>
							</template>
							<template #footer="{ query }">
								<div v-if="showCreateAction(filter, query)" @keydown.enter.stop>
									<div class="border-t border-outline-gray-2 p-1">
										<button
											type="button"
											class="flex w-full items-center gap-2 rounded text-left text-ink-gray-7 transition-colors hover:bg-surface-gray-2 active:bg-surface-gray-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
											:class="
												useTouchSize
													? 'min-h-11 px-3 py-2 text-lg'
													: 'min-h-7 px-2 py-1.5 text-base'
											"
											@click="addTag(filter, query)"
										>
											<span
												class="lucide-plus size-3.5 shrink-0 text-ink-gray-6"
												aria-hidden="true"
											/>
											<span class="truncate">{{
												createActionLabel(filter, query)
											}}</span>
										</button>
									</div>
								</div>
								<span v-else class="hidden" />
							</template>
						</MultiSelect>

						<Combobox
							v-else
							:id="triggerId(filter)"
							trigger="button"
							:size="useTouchSize ? 'lg' : 'sm'"
							:align="isMobile ? 'center' : 'start'"
							variant="ghost"
							:disabled="Boolean(creating[filter.name])"
							:model-value="currentIds(filter)[0]"
							:options="singleOptionsFor(filter)"
							:placeholder="searchPlaceholder(filter)"
							:empty-text="emptyText(filter)"
							@update:open="onSingleOpen(filter, $event)"
							@update:model-value="onSingleSelect(filter, $event)"
						>
							<template #trigger="{ open: isMenuOpen }">
								<button
									:id="triggerId(filter)"
									type="button"
									aria-haspopup="listbox"
									:aria-expanded="isMenuOpen"
									:aria-busy="creating[filter.name] || undefined"
									:disabled="Boolean(creating[filter.name])"
									:aria-label="
										pickedChips(filter).length
											? changeValueLabel(filter)
											: addValueLabel(filter)
									"
									:title="
										pickedChips(filter).length
											? changeValueLabel(filter)
											: addValueLabel(filter)
									"
									class="page-tag-trigger relative inline-flex items-center justify-center rounded-full text-xs font-medium transition-[background-color,border-color,color,transform] duration-100 ease-out focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3 active:scale-[0.97] disabled:pointer-events-none disabled:opacity-60"
									:class="[
										pickedChips(filter).length
											? 'size-6'
											: 'h-6 gap-1 border border-outline-gray-2 bg-surface-base px-2.5 text-ink-gray-7',
										isMenuOpen
											? 'bg-surface-gray-3 text-ink-gray-9'
											: pickedChips(filter).length && isCoarse
												? 'bg-surface-gray-2 text-ink-gray-7'
												: pickedChips(filter).length
													? 'text-ink-gray-6'
													: '',
									]"
								>
									<LoadingIndicator
										v-if="creating[filter.name]"
										class="size-3.5 shrink-0"
									/>
									<span
										v-else
										:class="
											pickedChips(filter).length
												? 'lucide-chevrons-up-down size-3.5 shrink-0'
												: 'lucide-plus size-3.5 shrink-0'
										"
										aria-hidden="true"
									/>
									<span v-if="!pickedChips(filter).length">{{
										creating[filter.name]
											? `Adding ${singularLabel(filter)}...`
											: addValueLabel(filter)
									}}</span>
								</button>
							</template>
							<template #empty>
								<span class="text-ink-gray-6">{{ emptyText(filter) }}</span>
							</template>
							<template #footer="{ query, setOpen }">
								<div
									v-if="showCreateAction(filter, query)"
									class="min-w-[--reka-combobox-trigger-width]"
									@keydown.enter.stop
								>
									<div class="border-t border-outline-gray-2 p-1">
										<button
											type="button"
											class="flex w-full items-center gap-2 rounded text-left text-ink-gray-7 transition-colors hover:bg-surface-gray-2 active:bg-surface-gray-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
											:class="
												useTouchSize
													? 'min-h-11 px-3 py-2 text-lg'
													: 'min-h-7 px-2 py-1.5 text-base'
											"
											@click="
												setOpen(false);
												addTag(filter, query);
											"
										>
											<span
												class="lucide-plus size-3.5 shrink-0 text-ink-gray-6"
												aria-hidden="true"
											/>
											<span class="truncate">{{
												createActionLabel(filter, query)
											}}</span>
										</button>
									</div>
								</div>
								<span v-else class="hidden" />
							</template>
						</Combobox>
					</span>
				</TransitionGroup>
			</template>

			<div v-else class="relative flex flex-wrap items-center gap-1.5">
				<span
					v-for="chip in pickedChips(filter)"
					:key="chip.name"
					class="inline-flex h-6 max-w-full items-center rounded-full bg-surface-gray-2 px-2.5 text-xs font-medium text-ink-gray-8"
				>
					<span
						class="min-w-0 max-w-[220px] truncate sm:max-w-[260px]"
						:title="chip.label"
					>
						{{ chip.label }}
					</span>
				</span>
			</div>
		</div>
	</div>
</template>

<style scoped>
@media (hover: hover) {
	.page-tag-remove:hover {
		background-color: var(--surface-gray-4);
		color: var(--ink-gray-9);
	}
	.page-tag-trigger:hover {
		background-color: var(--surface-gray-2);
		color: var(--ink-gray-8);
	}
}

/* On touch screens, tapping any chip or + opens the picker so chips never carry tiny x targets,
   and expand the + trigger hit area to 44px without bloating the bar visually. */
@media (pointer: coarse) {
	.page-tag-chip {
		padding-right: 0.625rem;
	}
	.page-tag-remove {
		display: none;
	}
	.page-tag-trigger::after {
		content: "";
		position: absolute;
		inset: -10px;
	}
}

.tag-chip-enter-active {
	transition:
		opacity 150ms cubic-bezier(0.23, 1, 0.32, 1),
		transform 150ms cubic-bezier(0.23, 1, 0.32, 1);
}
.tag-chip-leave-active {
	position: absolute;
	pointer-events: none;
	transition: opacity 100ms ease-out !important;
}
.tag-chip-move {
	transition: transform 150ms cubic-bezier(0.23, 1, 0.32, 1);
}
.tag-chip-enter-from {
	opacity: 0;
	transform: scale(0.95);
}
.tag-chip-leave-to {
	opacity: 0;
}

@media (prefers-reduced-motion: reduce) {
	.tag-chip-enter-active,
	.tag-chip-leave-active {
		transition: opacity 100ms ease-out !important;
	}
	.tag-chip-move {
		transition: none;
	}
	.tag-chip-enter-from {
		transform: none;
	}
}
</style>

<style>
/* Phone viewport margins for portaled lg tag pickers (kept out of touch tablets so start-aligned pickers stay flush). */
@media (max-width: 639px) {
	[data-slot="content"][data-selection][data-size="lg"] {
		padding-inline: 1rem;
		box-sizing: border-box;
		max-width: 100vw;
	}
	[data-slot="content"][data-selection][data-size="lg"] [data-slot="content-body"] {
		max-width: calc(100vw - 2rem);
	}
}

/* Touch-friendly sizing and scroll cue for portaled lg tag pickers on phones/coarse screens. */
@media (max-width: 639px), (pointer: coarse) {
	[data-slot="content"][data-selection][data-size="lg"] [data-slot="input"] {
		font-size: 1rem;
		padding-top: 0.625rem;
		padding-bottom: 0.625rem;
	}
	[data-slot="content"][data-selection][data-size="lg"] [role="listbox"],
	[data-slot="content"][data-selection][data-size="lg"] [data-reka-combobox-viewport] {
		max-height: min(15.5rem, 40dvh);
	}
	[data-slot="content"][data-selection][data-size="lg"]
		[data-slot="item"]
		[data-slot="item-list-row"] {
		min-height: 2.75rem;
	}
}
</style>
