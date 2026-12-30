<script setup>
import { ref } from "vue";
import { Badge } from "frappe-ui";
import { issueLocation } from "@/components/review/meta";
import { useRowsBelow } from "@/composables/useRowsBelow";

defineProps({ spots: { type: Array, required: true } });

const list = ref(null);
const rowsBelow = useRowsBelow(list);
</script>

<template>
	<div class="overflow-hidden rounded-4 border border-outline-gray-2">
		<ul
			ref="list"
			class="relative max-h-[min(19.5rem,40dvh)] divide-y divide-outline-gray-1 overflow-y-auto overscroll-contain focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-outline-gray-3"
			:class="
				rowsBelow &&
				'[mask-image:linear-gradient(to_bottom,black_calc(100%-2.75rem),transparent_calc(100%-0.75rem))]'
			"
			tabindex="0"
			aria-label="Spots to fix"
		>
			<li v-for="spot in spots" :key="spot.id" class="flex items-start gap-3 px-3 py-2">
				<div class="min-w-0 flex-1 [overflow-wrap:anywhere]">
					<p class="text-p-sm text-ink-gray-8">{{ spot.title }}</p>
					<p
						class="flex flex-wrap items-center gap-x-2 gap-y-1 text-p-sm text-ink-gray-6"
					>
						{{ spot.fix }}
						<Badge
							v-if="spot.uses_ai"
							label="Uses AI"
							theme="gray"
							variant="subtle"
							size="sm"
						/>
					</p>
				</div>
				<span class="shrink-0 text-p-sm tabular-nums text-ink-gray-5">
					{{ issueLocation(spot) }}
				</span>
			</li>
		</ul>
	</div>
</template>
