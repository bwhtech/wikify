<script setup>
import { ref } from "vue";
import { Button } from "frappe-ui";
import { plural } from "@/utils/format";

defineProps({ detail: { type: Object, required: true } });
const emit = defineEmits(["open-page"]);

const FIRST = 6;
const showAll = ref(false);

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
		<template v-else-if="detail.type === 'tags'">
			<p class="mb-2.5 text-sm text-ink-gray-6">
				Tags applied to sections during import<template v-if="detail.created"
					>, including {{ plural(detail.created, "new tag") }}</template
				>.
			</p>
			<div class="flex flex-wrap gap-1.5">
				<span
					v-for="tag in detail.tags"
					:key="tag.label"
					class="inline-flex h-6 max-w-full items-center gap-1.5 rounded-full bg-surface-gray-2 px-2.5 text-xs font-medium text-ink-gray-8"
				>
					<span class="min-w-0 truncate">{{ tag.label }}</span>
					<span v-if="tag.count > 1" class="shrink-0 tabular-nums text-ink-gray-6">{{
						tag.count
					}}</span>
				</span>
			</div>
		</template>
	</div>
</template>
