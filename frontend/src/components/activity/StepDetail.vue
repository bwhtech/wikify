<script setup>
import { computed, ref } from "vue";
import { Badge, Button } from "frappe-ui";
import { plural } from "@/utils/format";

const props = defineProps({ detail: { type: Object, required: true } });
const emit = defineEmits(["open-page"]);

const FIRST = 6;
const SHADES = [
	"bg-surface-gray-9",
	"bg-surface-gray-7",
	"bg-surface-gray-6",
	"bg-surface-gray-5",
	"bg-surface-gray-4",
	"bg-surface-gray-3",
];
const showAll = ref(false);

const total = computed(() =>
	(props.detail.types || []).reduce((sum, item) => sum + item.count, 0)
);
const shade = (index) => SHADES[Math.min(index, SHADES.length - 1)];
const shown = (rows) => (showAll.value ? rows : rows.slice(0, FIRST));
</script>

<template>
	<div class="rounded-5 border border-outline-gray-1 bg-surface-gray-1 p-3">
		<template v-if="detail.type === 'pages'">
			<p class="mb-2 text-sm text-ink-gray-6">
				{{ plural(detail.good, "page") }} read well.
				{{ detail.pages.length === 1 ? "This one needs" : "These need" }} a look.
			</p>
			<div class="divide-y divide-outline-gray-1">
				<div
					v-for="page in detail.pages"
					:key="page.page_no"
					class="flex items-center gap-3 py-1 text-sm"
				>
					<span class="w-16 shrink-0 tabular-nums text-ink-gray-8"
						>Page {{ page.page_no }}</span
					>
					<span class="min-w-0 flex-1 truncate text-ink-gray-5">{{ page.kind }}</span>
					<span
						class="tabular-nums"
						:class="page.quality < 75 ? 'text-ink-red-5' : 'text-ink-amber-6'"
						>{{ page.quality }}%</span
					>
					<Button
						variant="ghost"
						size="sm"
						icon="lucide-arrow-up-right"
						:label="`Open page ${page.page_no} in review`"
						:tooltip="`Open page ${page.page_no} in review`"
						@click="emit('open-page', page.page_no)"
					/>
				</div>
			</div>
		</template>

		<template v-else-if="detail.type === 'improved'">
			<p class="mb-2 text-sm text-ink-gray-6">
				Wikify read each page a second time with a vision model and kept the better
				reading.
			</p>
			<div class="divide-y divide-outline-gray-1">
				<div
					v-for="page in shown(detail.pages)"
					:key="page.page_no"
					class="flex items-center gap-3 py-1.5 text-sm tabular-nums"
				>
					<span class="w-16 shrink-0 text-ink-gray-8">Page {{ page.page_no }}</span>
					<span class="min-w-0 flex-1 text-ink-gray-5"
						>{{ page.before }}% → {{ page.after }}%</span
					>
					<span v-if="page.after > page.before" class="text-ink-green-5"
						>+{{ page.after - page.before }}</span
					>
				</div>
			</div>
			<Button
				v-if="!showAll && detail.pages.length > FIRST"
				class="mt-1"
				variant="ghost"
				size="sm"
				:label="`Show all ${detail.pages.length} pages`"
				@click="showAll = true"
			/>
		</template>

		<div v-else-if="detail.type === 'types'" class="space-y-4">
			<div class="flex h-2 overflow-hidden rounded-full" aria-hidden="true">
				<span
					v-for="(item, index) in detail.types"
					:key="item.label"
					:class="shade(index)"
					:style="{ width: `${(item.count / total) * 100}%` }"
					:title="`${item.label} · ${item.count}`"
				/>
			</div>
			<div class="grid grid-cols-1 gap-x-6 gap-y-1.5 sm:grid-cols-2">
				<div
					v-for="(item, index) in detail.types"
					:key="item.label"
					class="flex items-center gap-2 text-sm"
				>
					<span
						class="size-2 shrink-0 rounded-full"
						:class="shade(index)"
						aria-hidden="true"
					/>
					<span class="min-w-0 flex-1 truncate text-ink-gray-7">{{ item.label }}</span>
					<span class="tabular-nums text-ink-gray-5">{{ item.count }}</span>
				</div>
			</div>
			<div v-if="detail.sections.length">
				<p class="mb-1 text-sm text-ink-gray-5">Sections</p>
				<div class="divide-y divide-outline-gray-1">
					<div
						v-for="(section, index) in shown(detail.sections)"
						:key="index"
						class="flex items-center gap-3 py-1.5"
					>
						<span
							class="min-w-0 flex-1 truncate text-sm text-ink-gray-8"
							:title="section.title"
							>{{ section.title }}</span
						>
						<Badge variant="subtle" theme="gray" size="sm" :label="section.type" />
					</div>
				</div>
				<Button
					v-if="!showAll && detail.sections.length > FIRST"
					class="mt-1"
					variant="ghost"
					size="sm"
					:label="`Show all ${detail.sections.length} sections`"
					@click="showAll = true"
				/>
			</div>
		</div>
	</div>
</template>
