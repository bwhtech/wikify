<script setup>
import { ref } from "vue";
import { Badge, Button } from "frappe-ui";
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

		<template v-else-if="detail.type === 'categories'">
			<div class="divide-y divide-outline-gray-1">
				<div
					v-for="pick in detail.picks"
					:key="`${pick.filter}-${pick.value}`"
					class="py-1.5 text-sm"
				>
					<div class="flex items-center gap-2">
						<span class="text-ink-gray-5">{{ pick.filter }}</span>
						<span class="text-ink-gray-8">{{ pick.value }}</span>
						<Badge v-if="pick.is_new" theme="violet" label="New" />
					</div>
					<p class="mt-0.5 text-p-sm text-ink-gray-6">
						<span class="tabular-nums">p.{{ pick.page_no }}</span
						>: "{{ pick.evidence }}"
					</p>
				</div>
			</div>
			<p v-if="detail.skipped.length" class="mt-2 text-p-sm text-ink-gray-5">
				Not added, because only an admin adds values to these filters:
				{{ detail.skipped.map((skip) => `${skip.value} (${skip.filter})`).join(", ") }}
			</p>
		</template>
	</div>
</template>
