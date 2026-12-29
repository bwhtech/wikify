<script setup>
import { computed, nextTick, onBeforeUnmount, reactive, ref, useId, watch } from "vue";
import {
	Button,
	Checkbox,
	Combobox,
	LoadingIndicator,
	MultiSelect,
	Tooltip,
	toast,
} from "frappe-ui";
import { useIsMobile, useMediaQuery } from "@/composables/useMediaQuery";
import { pageFilters, sameValues, useCategoryFilters } from "@/data/categoryFilters";
import { canManageFilters } from "@/data/permissions";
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
const canAdd = canManageFilters();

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

// Dynamic scroll-fade tracking: show the bottom fade mask on the tag picker viewport ONLY
// while more items sit below the fold, and remove it at the end of the list (or on short lists).
let trackedViewport = null;
function syncViewportFade() {
	if (!trackedViewport) return;
	const hasMoreBelow =
		trackedViewport.scrollHeight - trackedViewport.scrollTop - trackedViewport.clientHeight >
		4;
	if (hasMoreBelow) trackedViewport.setAttribute("data-can-scroll-down", "true");
	else trackedViewport.removeAttribute("data-can-scroll-down");
}
function detachViewportFade() {
	if (!trackedViewport) return;
	trackedViewport.removeEventListener("scroll", syncViewportFade);
	trackedViewport.removeAttribute("data-can-scroll-down");
	trackedViewport = null;
}
function attachViewportFade() {
	detachViewportFade();
	nextTick(() => {
		requestAnimationFrame(() => {
			const el = document.querySelector(
				'[data-slot="content"][data-selection]:has(.page-tag-popover) [data-reka-combobox-viewport], [data-slot="content"][data-selection]:has(.page-tag-popover) [role="listbox"]'
			);
			if (!el) return;
			trackedViewport = el;
			el.addEventListener("scroll", syncViewportFade, { passive: true });
			syncViewportFade();
		});
	});
}

// Support pressing Enter in the portaled search input when no tags match to create directly.
const activeOpenFilter = computed(
	() => tagFilters.value.find((filter) => open[filter.name] && filter.allow_multiple) || null
);
const anyOpenFilter = computed(() => tagFilters.value.find((filter) => open[filter.name]) || null);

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

function onWindowInput() {
	requestAnimationFrame(syncViewportFade);
}

watch(
	activeOpenFilter,
	(filter) => {
		if (filter) window.addEventListener("keydown", onWindowKeydown, true);
		else window.removeEventListener("keydown", onWindowKeydown, true);
	},
	{ immediate: true }
);
watch(
	anyOpenFilter,
	(filter) => {
		if (filter) {
			attachViewportFade();
			window.addEventListener("input", onWindowInput, true);
		} else {
			detachViewportFade();
			window.removeEventListener("input", onWindowInput, true);
		}
	},
	{ immediate: true }
);
onBeforeUnmount(() => {
	window.removeEventListener("keydown", onWindowKeydown, true);
	window.removeEventListener("input", onWindowInput, true);
	detachViewportFade();
});

function optionsFor(filter) {
	return (filter.values || []).map((value) => ({ label: value.label, value: value.name }));
}

// Group pinned selected tags cleanly above unselected tags when both exist.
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
	if (!top.length || !rest.length) return [...top, ...rest];
	return [
		{ key: "selected", group: "Selected", options: top },
		{ key: "all", group: `All ${pluralLabel(filter)}`, options: rest },
	];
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
	open[filter.name] = isOpen;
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
	return (filter.values || []).some(
		(value) => (value.label || "").trim().toLowerCase() === needle
	);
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

function isDirectCreatePrompt(filter, query) {
	const trimmed = (query || "").trim();
	return Boolean(canAdd && trimmed && !hasMatchingOption(filter, trimmed));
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
	if (!useTouchSize.value || !props.canWrite) return;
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
const loadFailed = computed(() => Boolean(filters.error && !filters.data && props.canWrite));
const hasVisibleContent = computed(() => visibleFilters.value.length > 0);
</script>

<template>
	<div v-if="reservingHeight" class="min-h-7 pt-1" aria-hidden="true" />
	<div
		v-else-if="loadFailed"
		class="flex min-h-7 items-center gap-2 pt-1 text-xs text-ink-gray-5"
		role="status"
	>
		<span>Could not load tags</span>
		<Button
			size="sm"
			variant="ghost"
			label="Try again"
			:loading="filters.loading"
			@click="filters.reload()"
		/>
	</div>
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
						class="page-tag-chip inline-flex h-6 max-w-full select-none items-center gap-1 rounded-full bg-surface-gray-2 pl-2.5 text-xs font-medium text-ink-gray-8"
						:class="
							useTouchSize
								? 'cursor-pointer pr-2.5 touch-manipulation active:bg-surface-gray-3'
								: 'pr-1'
						"
						@click="onChipTap(filter)"
					>
						<span class="min-w-0 max-w-[220px] truncate sm:max-w-[260px]">
							{{ chip.label }}
						</span>
						<button
							v-if="!useTouchSize"
							type="button"
							class="page-tag-remove relative inline-flex size-4 shrink-0 touch-manipulation items-center justify-center rounded-full text-ink-gray-6 transition-colors duration-100 after:absolute after:-inset-1 after:content-[''] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3 active:scale-[0.94] active:bg-surface-gray-4 [@media(hover:hover)_and_(pointer:fine)]:hover:bg-surface-gray-4 [@media(hover:hover)_and_(pointer:fine)]:hover:text-ink-gray-9"
							:aria-label="`Remove ${chip.label}`"
							@click.stop="removeChip(filter, chip.name, index)"
						>
							<span class="lucide-x size-3" aria-hidden="true" />
						</button>
					</span>

					<Tooltip
						key="__picker__"
						:text="
							filter.allow_multiple
								? addValueLabel(filter)
								: pickedChips(filter).length
								? changeValueLabel(filter)
								: addValueLabel(filter)
						"
						side="right"
						:disabled="
							Boolean(open[filter.name]) ||
							!pickedChips(filter).length ||
							useTouchSize
						"
					>
						<span
							class="inline-flex h-6 items-center leading-none [&>*]:inline-flex [&>*]:items-center"
						>
							<MultiSelect
								v-if="filter.allow_multiple"
								:id="triggerId(filter)"
								v-model="draft[filter.name]"
								v-model:open="open[filter.name]"
								:size="useTouchSize ? 'md' : 'sm'"
								:align="isMobile ? 'center' : 'start'"
								:offset="6"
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
										class="page-tag-trigger relative inline-flex touch-manipulation select-none items-center justify-center rounded-full text-xs font-medium transition-[background-color,border-color,color,transform] duration-150 ease-out focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3 active:scale-[0.97] disabled:pointer-events-none disabled:opacity-60"
										:class="[
											pickedChips(filter).length
												? 'size-6 border border-dashed border-outline-gray-3 bg-surface-base'
												: 'h-6 gap-1 border border-outline-gray-2 bg-surface-base px-2.5 text-ink-gray-7',
											isMenuOpen
												? 'border-solid border-outline-gray-4 bg-surface-gray-2 text-ink-gray-9'
												: pickedChips(filter).length && useTouchSize
												? 'bg-surface-gray-1 text-ink-gray-7'
												: pickedChips(filter).length
												? 'text-ink-gray-6 [@media(hover:hover)_and_(pointer:fine)]:hover:border-outline-gray-4 [@media(hover:hover)_and_(pointer:fine)]:hover:bg-surface-gray-2 [@media(hover:hover)_and_(pointer:fine)]:hover:text-ink-gray-9'
												: '[@media(hover:hover)_and_(pointer:fine)]:hover:border-outline-gray-3 [@media(hover:hover)_and_(pointer:fine)]:hover:bg-surface-gray-2 [@media(hover:hover)_and_(pointer:fine)]:hover:text-ink-gray-9',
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
								<template #item="{ item, selected }">
									<div
										class="page-tag-option flex w-full items-center gap-2 rounded-4 transition-colors duration-100"
										:class="[
											useTouchSize
												? 'min-h-11 px-2.5 py-2 text-sm'
												: 'min-h-7 px-2 py-1 text-sm',
											selected
												? 'font-medium text-ink-gray-9'
												: 'text-ink-gray-8',
										]"
									>
										<Checkbox
											:model-value="selected"
											size="sm"
											tabindex="-1"
											aria-hidden="true"
											class="page-tag-checkbox pointer-events-none shrink-0"
										/>
										<span class="min-w-0 flex-1 truncate">{{
											item.label
										}}</span>
									</div>
								</template>
								<template #empty="{ query }">
									<span
										v-if="!isDirectCreatePrompt(filter, query)"
										class="block px-1 py-0.5 text-xs text-ink-gray-5"
									>
										{{ emptyText(filter) }}
									</span>
									<span v-else class="page-tag-empty-hidden hidden" />
								</template>
								<template #footer="{ query }">
									<div
										v-if="showCreateAction(filter, query)"
										class="page-tag-popover"
										@keydown.enter.stop
									>
										<div
											class="p-1"
											:class="
												!isDirectCreatePrompt(filter, query) &&
												'border-t border-outline-gray-2'
											"
										>
											<button
												type="button"
												class="flex w-full touch-manipulation select-none items-center gap-2 rounded-4 text-left transition-colors duration-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3 active:scale-[0.99] active:bg-surface-gray-3"
												:class="[
													useTouchSize
														? 'min-h-11 px-2.5 py-2 text-sm'
														: 'min-h-7 px-2 py-1.5 text-sm',
													isDirectCreatePrompt(filter, query)
														? 'bg-surface-gray-2 font-medium text-ink-gray-9 [@media(hover:hover)_and_(pointer:fine)]:hover:bg-surface-gray-3'
														: 'text-ink-gray-8 [@media(hover:hover)_and_(pointer:fine)]:hover:bg-surface-gray-2 [@media(hover:hover)_and_(pointer:fine)]:hover:text-ink-gray-9',
												]"
												@click="addTag(filter, query)"
											>
												<span
													class="lucide-plus size-3.5 shrink-0 text-ink-gray-6"
													aria-hidden="true"
												/>
												<span class="min-w-0 flex-1 truncate">{{
													createActionLabel(filter, query)
												}}</span>
												<kbd
													v-if="
														isDirectCreatePrompt(filter, query) &&
														!useTouchSize
													"
													aria-label="Press Enter"
													class="inline-flex shrink-0 items-center justify-center rounded-4 border border-outline-gray-3 bg-surface-base px-1 py-0.5 text-ink-gray-6"
												>
													<span
														class="lucide-corner-down-left size-3"
														aria-hidden="true"
													/>
												</kbd>
											</button>
										</div>
									</div>
									<span
										v-else
										class="page-tag-popover hidden"
										aria-hidden="true"
									/>
								</template>
							</MultiSelect>

							<Combobox
								v-else
								:id="triggerId(filter)"
								trigger="button"
								:size="useTouchSize ? 'md' : 'sm'"
								:align="isMobile ? 'center' : 'start'"
								:offset="6"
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
										class="page-tag-trigger relative inline-flex touch-manipulation select-none items-center justify-center rounded-full text-xs font-medium transition-[background-color,border-color,color,transform] duration-150 ease-out focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3 active:scale-[0.97] disabled:pointer-events-none disabled:opacity-60"
										:class="[
											pickedChips(filter).length
												? 'size-6 border border-dashed border-outline-gray-3 bg-surface-base'
												: 'h-6 gap-1 border border-outline-gray-2 bg-surface-base px-2.5 text-ink-gray-7',
											isMenuOpen
												? 'border-solid border-outline-gray-4 bg-surface-gray-2 text-ink-gray-9'
												: pickedChips(filter).length && useTouchSize
												? 'bg-surface-gray-1 text-ink-gray-7'
												: pickedChips(filter).length
												? 'text-ink-gray-6 [@media(hover:hover)_and_(pointer:fine)]:hover:border-outline-gray-4 [@media(hover:hover)_and_(pointer:fine)]:hover:bg-surface-gray-2 [@media(hover:hover)_and_(pointer:fine)]:hover:text-ink-gray-9'
												: '[@media(hover:hover)_and_(pointer:fine)]:hover:border-outline-gray-3 [@media(hover:hover)_and_(pointer:fine)]:hover:bg-surface-gray-2 [@media(hover:hover)_and_(pointer:fine)]:hover:text-ink-gray-9',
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
								<template #empty="{ query }">
									<span
										v-if="!isDirectCreatePrompt(filter, query)"
										class="block px-1 py-0.5 text-xs text-ink-gray-5"
									>
										{{ emptyText(filter) }}
									</span>
									<span v-else class="page-tag-empty-hidden hidden" />
								</template>
								<template #footer="{ query, setOpen }">
									<div
										v-if="showCreateAction(filter, query)"
										class="page-tag-popover min-w-[--reka-combobox-trigger-width]"
										@keydown.enter.stop
									>
										<div
											class="p-1"
											:class="
												!isDirectCreatePrompt(filter, query) &&
												'border-t border-outline-gray-2'
											"
										>
											<button
												type="button"
												class="flex w-full touch-manipulation select-none items-center gap-2 rounded-4 text-left transition-colors duration-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3 active:scale-[0.99] active:bg-surface-gray-3"
												:class="[
													useTouchSize
														? 'min-h-11 px-2.5 py-2 text-sm'
														: 'min-h-7 px-2 py-1.5 text-sm',
													isDirectCreatePrompt(filter, query)
														? 'bg-surface-gray-2 font-medium text-ink-gray-9 [@media(hover:hover)_and_(pointer:fine)]:hover:bg-surface-gray-3'
														: 'text-ink-gray-8 [@media(hover:hover)_and_(pointer:fine)]:hover:bg-surface-gray-2 [@media(hover:hover)_and_(pointer:fine)]:hover:text-ink-gray-9',
												]"
												@click="
													setOpen(false);
													addTag(filter, query);
												"
											>
												<span
													class="lucide-plus size-3.5 shrink-0 text-ink-gray-6"
													aria-hidden="true"
												/>
												<span class="min-w-0 flex-1 truncate">{{
													createActionLabel(filter, query)
												}}</span>
											</button>
										</div>
									</div>
									<span
										v-else
										class="page-tag-popover hidden"
										aria-hidden="true"
									/>
								</template>
							</Combobox>
						</span>
					</Tooltip>
				</TransitionGroup>
			</template>

			<div v-else class="relative flex flex-wrap items-center gap-1.5">
				<span
					v-for="chip in pickedChips(filter)"
					:key="chip.name"
					class="inline-flex h-6 max-w-full items-center rounded-full bg-surface-gray-2 px-2.5 text-xs font-medium text-ink-gray-8"
				>
					<span class="min-w-0 max-w-[220px] truncate sm:max-w-[260px]">
						{{ chip.label }}
					</span>
				</span>
			</div>
		</div>
	</div>
</template>

<style scoped>
/* Expand the + trigger hit area to 44px on touch screens without bloating the bar visually. */
@media (pointer: coarse), (max-width: 639px) {
	.page-tag-trigger::after {
		content: "";
		position: absolute;
		inset: -10px;
	}
}

.tag-chip-enter-active {
	transition: opacity 150ms cubic-bezier(0.23, 1, 0.32, 1),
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
/* Anchor all tag-picker rules on `.page-tag-popover` (always mounted in #footer) so width,
   direct-create spacing, and mobile 16px input rules never drop when 0 options match. */
[data-slot="content"][data-selection]:has(.page-tag-popover) [data-slot="content-body"] {
	width: 16.5rem;
	max-width: calc(100vw - 2rem);
}

/* Decouple checked state from hover/keyboard highlight: checkbox + Selected group convey
   selection cleanly while highlight stays reserved for the active row. */
[data-slot="content"][data-selection]:has(.page-tag-popover)
	[data-slot="item"][data-state="checked"] {
	background-color: transparent;
}
[data-slot="content"][data-selection]:has(.page-tag-popover) [data-slot="item"][data-highlighted],
[data-slot="content"][data-selection]:has(.page-tag-popover)
	[data-slot="item"][data-state="checked"][data-highlighted] {
	background-color: var(--surface-gray-2);
}

/* Collapse the empty viewport completely during direct-create so zero blank gap appears above
   the "Create ..." button. */
[data-slot="content"][data-selection]:has(.page-tag-popover)
	[data-slot="empty"]:has(.page-tag-empty-hidden) {
	display: none;
}
[data-slot="content"][data-selection]:has(.page-tag-popover)
	[data-reka-combobox-viewport]:has(.page-tag-empty-hidden),
[data-slot="content"][data-selection]:has(.page-tag-popover)
	[role="listbox"]:has(.page-tag-empty-hidden) {
	display: none;
	padding: 0;
}

[data-slot="content"][data-selection]:has(.page-tag-popover) [role="listbox"],
[data-slot="content"][data-selection]:has(.page-tag-popover) [data-reka-combobox-viewport] {
	max-height: 14.5rem;
	padding-bottom: 0.375rem;
	scroll-padding-block: 0.25rem;
	overscroll-behavior: contain;
}

/* Show subtle bottom fade ONLY while more tags sit below the viewport fold. */
[data-slot="content"][data-selection]:has(.page-tag-popover) [data-can-scroll-down="true"] {
	-webkit-mask-image: linear-gradient(to bottom, #000 calc(100% - 16px), transparent 100%);
	mask-image: linear-gradient(to bottom, #000 calc(100% - 16px), transparent 100%);
}

[data-slot="content"][data-selection]:has(.page-tag-popover)
	[data-slot="group"]
	+ [data-slot="group"] {
	margin-top: 0.25rem;
	padding-top: 0.25rem;
	border-top: 1px solid var(--outline-gray-1);
}

/* Crisp dark-mode contrast for active highlight, dividers, and unchecked checkboxes (>= 3:1). */
[data-theme="dark"]
	[data-slot="content"][data-selection]:has(.page-tag-popover)
	[data-slot="item"][data-highlighted],
[data-theme="dark"]
	[data-slot="content"][data-selection]:has(.page-tag-popover)
	[data-slot="item"][data-state="checked"][data-highlighted],
.dark
	[data-slot="content"][data-selection]:has(.page-tag-popover)
	[data-slot="item"][data-highlighted],
.dark
	[data-slot="content"][data-selection]:has(.page-tag-popover)
	[data-slot="item"][data-state="checked"][data-highlighted] {
	background-color: var(--surface-gray-3);
}
[data-theme="dark"]
	[data-slot="content"][data-selection]:has(.page-tag-popover)
	.page-tag-checkbox
	input[type="checkbox"]:not(:checked),
.dark
	[data-slot="content"][data-selection]:has(.page-tag-popover)
	.page-tag-checkbox
	input[type="checkbox"]:not(:checked) {
	border-color: var(--outline-gray-5);
}
[data-theme="dark"]
	[data-slot="content"][data-selection]:has(.page-tag-popover)
	[data-slot="item"][data-highlighted]
	.page-tag-checkbox
	input[type="checkbox"]:not(:checked),
.dark
	[data-slot="content"][data-selection]:has(.page-tag-popover)
	[data-slot="item"][data-highlighted]
	.page-tag-checkbox
	input[type="checkbox"]:not(:checked) {
	border-color: var(--outline-gray-6);
}
[data-theme="dark"]
	[data-slot="content"][data-selection]:has(.page-tag-popover)
	[data-slot="content-body"],
.dark [data-slot="content"][data-selection]:has(.page-tag-popover) [data-slot="content-body"] {
	border-color: var(--outline-gray-2);
}
[data-theme="dark"]
	[data-slot="content"][data-selection]:has(.page-tag-popover)
	[data-slot="group"]
	+ [data-slot="group"],
.dark
	[data-slot="content"][data-selection]:has(.page-tag-popover)
	[data-slot="group"]
	+ [data-slot="group"] {
	border-top-color: var(--outline-gray-2);
}
[data-theme="dark"]
	[data-slot="content"][data-selection]:has(.page-tag-popover)
	[data-slot="input-wrapper"],
[data-theme="dark"]
	[data-slot="content"][data-selection]:has(.page-tag-popover)
	[data-slot="search"],
.dark [data-slot="content"][data-selection]:has(.page-tag-popover) [data-slot="input-wrapper"],
.dark [data-slot="content"][data-selection]:has(.page-tag-popover) [data-slot="search"] {
	border-bottom-color: var(--outline-gray-2);
}

/* Phone viewport sizing: centered near-full-width popover with deliberate compact height,
   readable 14px items, 44px touch rows, and 16px search input so iOS Safari never auto-zooms. */
@media (max-width: 639px) {
	[data-slot="content"][data-selection]:has(.page-tag-popover) {
		width: 100vw;
		padding-inline: 1rem;
		box-sizing: border-box;
		display: flex;
		justify-content: center;
	}
	[data-slot="content"][data-selection]:has(.page-tag-popover) [data-slot="content-body"] {
		width: calc(100vw - 2rem);
		max-width: 24rem;
		box-shadow: 0 12px 32px -4px rgb(0 0 0 / 0.14), 0 4px 12px -2px rgb(0 0 0 / 0.06);
	}
}

@media (max-width: 639px), (pointer: coarse) {
	[data-slot="content"][data-selection]:has(.page-tag-popover) [data-slot="input"] {
		font-size: 1rem;
		padding-top: 0.625rem;
		padding-bottom: 0.625rem;
	}
	[data-slot="content"][data-selection]:has(.page-tag-popover) [role="listbox"],
	[data-slot="content"][data-selection]:has(.page-tag-popover) [data-reka-combobox-viewport] {
		max-height: min(17.75rem, 42dvh);
	}
}
</style>
