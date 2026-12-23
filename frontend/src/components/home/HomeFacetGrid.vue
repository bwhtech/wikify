<script setup>
import { computed, h } from "vue";
import { Button, MultiSelect, Skeleton, dayjsLocal } from "frappe-ui";

const props = defineProps({
	facets: { type: Array, default: () => [] },
	activeBy: { type: String, default: "project" },
	filtered: { type: Boolean, default: false },
	loading: { type: Boolean, default: false },
});

const emit = defineEmits(["browse", "update", "clear"]);

const hierarchyFacets = computed(() => props.facets.filter((facet) => facet.kind === "hierarchy"));
const filterFacets = computed(() =>
	props.facets.filter(
		(facet) =>
			facet.kind === "filter" &&
			(props.loading || (facet.options && facet.options.length > 0))
	)
);
const mobileFilterFacets = computed(() =>
	props.facets.filter(
		(facet) =>
			facet.filterable && (props.loading || (facet.options && facet.options.length > 0))
	)
);

const chips = computed(() =>
	props.facets.flatMap((facet) =>
		(facet.selected || []).map((item) => ({
			facet,
			name: item.name,
			label: item.label,
		}))
	)
);

const format = (n) => new Intl.NumberFormat().format(n);

function selectOptions(facet) {
	return (facet.options || []).map((option) => ({
		label: option.label,
		value: option.name,
		slots: {
			suffix: () =>
				h("span", { class: "text-xs tabular-nums text-ink-gray-5" }, format(option.count)),
		},
	}));
}

function selectedValues(facet) {
	return (facet.selected || []).map((item) => item.name);
}

function isEmptyInactive(facet) {
	return (
		!props.loading &&
		facet.value === 0 &&
		!(facet.selected || []).length &&
		props.activeBy !== facet.key
	);
}

function countedLabel(facet) {
	return facet.value === 1 && !showFraction(facet) ? facet.label : facet.plural_label;
}

function showFraction(facet) {
	return props.filtered && facet.total != null && facet.value !== facet.total;
}

function hierarchySubtitle(facet) {
	if (facet.key === "pages") {
		if (facet.value === 0) return "No matching pages";
		return facet.latest_modified
			? `Updated ${dayjsLocal(facet.latest_modified).fromNow()}`
			: "";
	}
	if (!facet.preview?.length) {
		return facet.value === 0 ? "No matches" : "";
	}
	const base = facet.preview.join(", ");
	return facet.preview_more > 0 ? `${base} +${facet.preview_more}` : base;
}

function removeChip(chip) {
	const remaining = (chip.facet.selected || [])
		.map((item) => item.name)
		.filter((name) => name !== chip.name);
	emit("update", chip.facet.key, remaining);
}

function pinLeavingChip(el) {
	if (!chips.value.length) return;
	el.style.left = `${el.offsetLeft}px`;
	el.style.top = `${el.offsetTop}px`;
	el.style.width = `${el.offsetWidth}px`;
}

const LOADING_HIERARCHY = ["Projects", "Documents", "Pages"];
const LOADING_FILTERS = ["w-28", "w-24", "w-28", "w-32", "w-20"];
</script>

<template>
	<div class="space-y-2.5">
		<div class="space-y-2 sm:hidden">
			<div
				v-if="loading && !facets.length"
				class="grid grid-cols-3 gap-1 rounded-5 border border-outline-gray-1 bg-surface-gray-1/70 p-1"
				aria-hidden="true"
			>
				<div
					v-for="label in LOADING_HIERARCHY"
					:key="label"
					class="flex h-12 flex-col items-center justify-center gap-1 rounded"
				>
					<Skeleton class="h-4 w-8 rounded" />
					<Skeleton class="h-3 w-12 rounded" />
				</div>
			</div>

			<div
				v-else
				class="grid grid-cols-3 gap-1 rounded-5 border border-outline-gray-1 bg-surface-gray-1/70 p-1"
				role="group"
				aria-label="Browse level"
			>
				<button
					v-for="facet in hierarchyFacets"
					:key="facet.key"
					type="button"
					:aria-pressed="activeBy === facet.key"
					class="flex min-h-[48px] flex-col items-center justify-center gap-0.5 rounded px-1.5 py-1.5 text-center outline-none transition-[background-color,box-shadow,transform] duration-150 ease-out-strong active:scale-[0.98] motion-reduce:transform-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
					:class="
						activeBy === facet.key
							? 'bg-surface-base text-ink-gray-9 shadow-sm'
							: 'text-ink-gray-6 active:bg-surface-gray-2'
					"
					@click="emit('browse', facet.key)"
				>
					<Skeleton v-if="facet.value == null" class="h-4 w-7 rounded" />
					<span
						v-else
						class="text-base leading-tight"
						:class="
							activeBy === facet.key
								? 'font-semibold text-ink-gray-9'
								: 'font-medium text-ink-gray-6'
						"
					>
						{{ format(facet.value)
						}}<span
							v-if="showFraction(facet)"
							class="text-xs font-normal text-ink-gray-5"
							><span class="mx-px">/</span>{{ format(facet.total) }}</span
						>
					</span>
					<span
						class="truncate text-xs leading-tight"
						:class="
							activeBy === facet.key
								? 'font-medium text-ink-gray-8'
								: 'text-ink-gray-5'
						"
					>
						{{ countedLabel(facet) }}
					</span>
				</button>
			</div>

			<div class="relative -mx-3">
				<div
					class="flex items-center gap-1.5 overflow-x-auto px-3 py-0.5 pr-10 [scrollbar-width:none]"
				>
					<template v-if="loading && !facets.length">
						<Skeleton
							v-for="(w, idx) in LOADING_FILTERS"
							:key="idx"
							class="h-10 shrink-0 rounded-md"
							:class="w"
							aria-hidden="true"
						/>
					</template>
					<div
						v-for="facet in mobileFilterFacets"
						v-else
						:key="facet.key"
						class="shrink-0"
					>
						<MultiSelect
							size="sm"
							align="start"
							:placeholder="`Search ${facet.plural_label.toLowerCase()}`"
							:aria-label="`Filter by ${facet.label}`"
							:options="selectOptions(facet)"
							:hide-search="(facet.options || []).length < 8"
							:disabled="loading || isEmptyInactive(facet)"
							:model-value="selectedValues(facet)"
							@update:model-value="(values) => emit('update', facet.key, values)"
						>
							<template #trigger="{ open }">
								<button
									type="button"
									class="inline-flex min-h-[40px] items-center gap-1.5 rounded-md border px-2.5 text-xs font-medium outline-none transition-[background-color,border-color,transform] duration-150 ease-out-strong active:scale-[0.98] motion-reduce:transform-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
									:class="[
										(facet.selected || []).length ||
										(facet.kind === 'filter' && activeBy === facet.key)
											? 'border-outline-gray-3 bg-surface-gray-2 text-ink-gray-9'
											: 'border-outline-gray-1 bg-surface-base text-ink-gray-7',
										open ? 'border-outline-gray-3' : '',
										isEmptyInactive(facet) ? 'opacity-45' : '',
									]"
								>
									<span
										:class="facet.icon"
										class="size-3.5 shrink-0 text-ink-gray-5"
										aria-hidden="true"
									/>
									<span>{{ facet.label }}</span>
									<span
										v-if="(facet.selected || []).length"
										class="rounded-full border border-outline-gray-3 bg-surface-base px-1.5 py-px text-[11px] font-semibold leading-tight text-ink-gray-9"
									>
										{{ facet.selected.length }}
									</span>
									<span
										class="lucide-chevron-down size-3 shrink-0 text-ink-gray-4"
										aria-hidden="true"
									/>
								</button>
							</template>
							<template #footer="{ clearAll, selectedOptions }">
								<div
									v-if="
										(facet.kind === 'filter' && activeBy !== facet.key) ||
										selectedOptions.length
									"
									class="flex items-center justify-between gap-2 border-t border-outline-gray-1 px-2 py-1.5"
								>
									<Button
										v-if="facet.kind === 'filter' && activeBy !== facet.key"
										variant="ghost"
										size="sm"
										:label="`Browse ${facet.plural_label.toLowerCase()}`"
										@click="emit('browse', facet.key)"
									/>
									<Button
										v-if="selectedOptions.length"
										variant="ghost"
										size="sm"
										label="Clear"
										class="ml-auto"
										@click="clearAll"
									/>
								</div>
							</template>
						</MultiSelect>
					</div>
				</div>
				<div
					class="pointer-events-none absolute inset-y-0 right-0 w-10 bg-gradient-to-l from-surface-base via-surface-base/80 to-transparent"
					aria-hidden="true"
				/>
			</div>
		</div>

		<div class="hidden space-y-2.5 sm:block">
			<template v-if="loading && !facets.length">
				<div class="grid grid-cols-3 gap-2.5" aria-hidden="true">
					<div
						v-for="label in LOADING_HIERARCHY"
						:key="label"
						class="flex h-[58px] items-center justify-between rounded-5 border border-outline-gray-1 bg-surface-base px-3.5"
					>
						<div class="space-y-1.5">
							<Skeleton class="h-4 w-24 rounded" />
							<Skeleton class="h-3 w-32 rounded" />
						</div>
						<Skeleton v-if="label !== 'Pages'" class="h-4 w-4 rounded" />
					</div>
				</div>
				<div class="flex flex-wrap items-center gap-1.5" aria-hidden="true">
					<Skeleton
						v-for="(w, idx) in LOADING_FILTERS"
						:key="idx"
						class="h-8 rounded-md"
						:class="w"
					/>
				</div>
			</template>

			<template v-else>
				<div class="grid grid-cols-3 gap-2.5">
					<div
						v-for="facet in hierarchyFacets"
						:key="facet.key"
						class="flex h-[58px] min-w-0 items-stretch rounded-5 border transition-[border-color,background-color,box-shadow,opacity] duration-150"
						:class="[
							activeBy === facet.key
								? 'border-outline-gray-3 bg-surface-base shadow-sm ring-1 ring-outline-gray-3'
								: 'border-outline-gray-1 bg-surface-gray-1/35 hover:border-outline-gray-2 hover:bg-surface-base',
							isEmptyInactive(facet) ? 'opacity-50' : '',
						]"
					>
						<button
							type="button"
							class="flex min-w-0 flex-1 flex-col justify-center gap-0.5 px-3.5 text-left outline-none transition-colors duration-150 active:bg-surface-gray-2/70 focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-outline-gray-3"
							:class="facet.filterable ? 'rounded-l-5' : 'rounded-5'"
							:aria-pressed="activeBy === facet.key"
							@click="emit('browse', facet.key)"
						>
							<div class="flex min-w-0 items-baseline gap-1.5">
								<span
									:class="[
										facet.icon,
										activeBy === facet.key
											? 'text-ink-gray-9'
											: 'text-ink-gray-5',
									]"
									class="size-3.5 shrink-0 self-center transition-colors duration-150"
									aria-hidden="true"
								/>
								<Skeleton v-if="facet.value == null" class="h-4 w-8 rounded" />
								<span
									v-else
									class="shrink-0 text-base leading-tight"
									:class="
										activeBy === facet.key
											? 'font-semibold text-ink-gray-9'
											: 'font-semibold text-ink-gray-7'
									"
								>
									{{ format(facet.value)
									}}<span
										v-if="showFraction(facet)"
										class="text-xs font-normal text-ink-gray-5"
										><span class="mx-px">/</span
										>{{ format(facet.total) }}</span
									>
								</span>
								<span
									class="truncate text-sm leading-tight"
									:class="
										activeBy === facet.key
											? 'font-semibold text-ink-gray-9'
											: 'text-ink-gray-6'
									"
								>
									{{ countedLabel(facet) }}
								</span>
							</div>
							<Skeleton v-if="facet.value == null" class="mt-0.5 h-3 w-28 rounded" />
							<p
								v-else-if="hierarchySubtitle(facet)"
								class="truncate pl-5 text-xs text-ink-gray-5"
								:title="hierarchySubtitle(facet)"
							>
								{{ hierarchySubtitle(facet) }}
							</p>
						</button>

						<div
							v-if="facet.filterable"
							class="flex shrink-0 items-stretch border-l"
							:class="
								activeBy === facet.key
									? 'border-outline-gray-2'
									: 'border-outline-gray-1'
							"
						>
							<MultiSelect
								size="sm"
								align="end"
								:placeholder="`Search ${facet.plural_label.toLowerCase()}`"
								:aria-label="`Filter by ${facet.label}`"
								:options="selectOptions(facet)"
								:hide-search="(facet.options || []).length < 8"
								:disabled="loading"
								:model-value="selectedValues(facet)"
								@update:model-value="(values) => emit('update', facet.key, values)"
							>
								<template #trigger="{ open }">
									<button
										type="button"
										class="flex h-full min-w-[40px] items-center justify-center gap-1 rounded-r-5 px-2.5 text-xs font-medium outline-none transition-colors duration-150 hover:bg-surface-gray-1 active:bg-surface-gray-2 focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-outline-gray-3"
										:class="[
											(facet.selected || []).length
												? 'bg-surface-gray-1 text-ink-gray-9'
												: 'text-ink-gray-5 hover:text-ink-gray-9',
											open ? 'bg-surface-gray-2 text-ink-gray-9' : '',
										]"
										:aria-label="`Filter by ${facet.label}`"
										:title="`Filter by ${facet.label}`"
									>
										<span
											class="lucide-list-filter size-3.5 shrink-0"
											aria-hidden="true"
										/>
										<span
											v-if="(facet.selected || []).length"
											class="rounded-full border border-outline-gray-3 bg-surface-base px-1.5 py-px text-[11px] font-semibold leading-tight text-ink-gray-9"
										>
											{{ facet.selected.length }}
										</span>
									</button>
								</template>
								<template #footer="{ clearAll, selectedOptions }">
									<div
										v-if="selectedOptions.length"
										class="border-t border-outline-gray-1 px-2 py-1.5"
									>
										<Button
											variant="ghost"
											size="sm"
											label="Clear"
											@click="clearAll"
										/>
									</div>
								</template>
							</MultiSelect>
						</div>
					</div>
				</div>

				<div v-if="filterFacets.length" class="flex flex-wrap items-center gap-1.5">
					<div
						v-for="facet in filterFacets"
						:key="facet.key"
						class="inline-flex h-8 items-stretch rounded-md border transition-[border-color,background-color,box-shadow,opacity] duration-150"
						:class="[
							activeBy === facet.key
								? 'border-outline-gray-3 bg-surface-gray-2 text-ink-gray-9 shadow-xs'
								: (facet.selected || []).length
								? 'border-outline-gray-3 bg-surface-gray-1/70 text-ink-gray-9'
								: 'border-outline-gray-1 bg-surface-base text-ink-gray-7 hover:border-outline-gray-2',
							isEmptyInactive(facet) ? 'opacity-45' : '',
						]"
					>
						<button
							type="button"
							class="inline-flex items-center gap-1.5 rounded-l-md px-2.5 text-xs outline-none transition-colors duration-150 hover:bg-surface-gray-1 active:bg-surface-gray-2 disabled:cursor-default disabled:hover:bg-transparent focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-outline-gray-3"
							:class="
								activeBy === facet.key
									? 'font-semibold text-ink-gray-9'
									: 'text-ink-gray-7'
							"
							:aria-pressed="activeBy === facet.key"
							:disabled="isEmptyInactive(facet)"
							@click="emit('browse', facet.key)"
						>
							<span
								:class="[
									facet.icon,
									activeBy === facet.key ? 'text-ink-gray-8' : 'text-ink-gray-5',
								]"
								class="size-3.5 shrink-0"
								aria-hidden="true"
							/>
							<span>{{ facet.plural_label }}</span>
							<Skeleton v-if="facet.value == null" class="h-3 w-4 rounded" />
							<span
								v-else
								class="text-ink-gray-5"
								:class="{ 'font-medium text-ink-gray-8': activeBy === facet.key }"
							>
								{{ format(facet.value)
								}}<span v-if="showFraction(facet)" class="text-ink-gray-5"
									><span class="mx-px">/</span>{{ format(facet.total) }}</span
								>
							</span>
						</button>

						<div
							class="flex items-stretch border-l"
							:class="
								activeBy === facet.key
									? 'border-outline-gray-2'
									: 'border-outline-gray-1'
							"
						>
							<MultiSelect
								size="sm"
								align="end"
								:placeholder="`Search ${facet.plural_label.toLowerCase()}`"
								:aria-label="`Filter by ${facet.label}`"
								:options="selectOptions(facet)"
								:hide-search="(facet.options || []).length < 8"
								:disabled="loading || isEmptyInactive(facet)"
								:model-value="selectedValues(facet)"
								@update:model-value="(values) => emit('update', facet.key, values)"
							>
								<template #trigger="{ open }">
									<button
										type="button"
										class="inline-flex h-full items-center justify-center gap-1 rounded-r-md px-2 text-xs outline-none transition-colors duration-150 hover:bg-surface-gray-1 active:bg-surface-gray-2 disabled:cursor-default disabled:hover:bg-transparent focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-outline-gray-3"
										:class="[
											open
												? 'bg-surface-gray-2 text-ink-gray-9'
												: 'text-ink-gray-5 hover:text-ink-gray-9',
										]"
										:aria-label="`Filter by ${facet.label}`"
										:title="`Filter by ${facet.label}`"
										:disabled="loading || isEmptyInactive(facet)"
									>
										<span
											v-if="(facet.selected || []).length"
											class="rounded-full border border-outline-gray-3 bg-surface-base px-1.5 py-px text-[10px] font-semibold leading-tight text-ink-gray-9"
										>
											{{ facet.selected.length }}
										</span>
										<span
											class="lucide-chevron-down size-3 shrink-0 transition-transform duration-150 ease-out-strong motion-reduce:transform-none"
											:class="open && 'rotate-180'"
											aria-hidden="true"
										/>
									</button>
								</template>
								<template #footer="{ clearAll, selectedOptions }">
									<div
										v-if="selectedOptions.length"
										class="border-t border-outline-gray-1 px-2 py-1.5"
									>
										<Button
											variant="ghost"
											size="sm"
											label="Clear"
											@click="clearAll"
										/>
									</div>
								</template>
							</MultiSelect>
						</div>
					</div>
				</div>
			</template>
		</div>

		<div
			class="grid transition-[grid-template-rows,opacity,margin-top] duration-150 ease-out-strong motion-reduce:transition-none"
			:class="
				chips.length
					? 'mt-2.5 grid-rows-[1fr] opacity-100'
					: '!mt-0 grid-rows-[0fr] opacity-0 pointer-events-none'
			"
			:aria-hidden="!chips.length"
		>
			<div class="overflow-hidden">
				<TransitionGroup
					tag="div"
					class="relative flex items-center gap-1.5 overflow-x-auto py-0.5 [scrollbar-width:none] sm:flex-wrap sm:overflow-visible"
					enter-active-class="transition-[opacity,transform] duration-150 ease-out-strong motion-reduce:transition-none"
					enter-from-class="opacity-0 scale-95"
					:leave-active-class="
						chips.length
							? 'absolute pointer-events-none transition-[opacity,transform] duration-150 ease-out-strong motion-reduce:transition-none'
							: 'transition-[opacity,transform] duration-150 ease-out-strong motion-reduce:transition-none'
					"
					leave-to-class="opacity-0 scale-95"
					move-class="transition-transform duration-150 ease-out-strong motion-reduce:transition-none"
					@before-leave="pinLeavingChip"
				>
					<span
						v-for="chip in chips"
						:key="`${chip.facet.key}:${chip.name}`"
						class="inline-flex shrink-0"
					>
						<Button
							size="sm"
							variant="outline"
							class="max-w-[230px] sm:max-w-[340px] active:scale-[0.98] motion-reduce:transform-none"
							:label="`${chip.facet.label}: ${chip.label}`"
							:title="`Remove ${chip.facet.label}: ${chip.label}`"
							@click="removeChip(chip)"
						>
							<template #prefix>
								<span
									:class="chip.facet.icon"
									class="size-3.5 shrink-0"
									aria-hidden="true"
								/>
							</template>
							<template #suffix>
								<span class="lucide-x size-3.5 shrink-0" aria-hidden="true" />
							</template>
						</Button>
					</span>
					<span v-if="chips.length" key="__clear_all__" class="inline-flex shrink-0">
						<Button
							size="sm"
							variant="ghost"
							label="Clear all"
							@click="emit('clear')"
						/>
					</span>
				</TransitionGroup>
			</div>
		</div>
	</div>
</template>
