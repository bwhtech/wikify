<script setup>
import { onBeforeUnmount, ref } from "vue";
import { issueLocation } from "@/components/review/meta";
import { moveRowFocus } from "@/components/review/rowFocus";
import { useRowsBelow } from "@/composables/useRowsBelow";

defineProps({
	issues: { type: Array, required: true },
	readOnly: { type: Boolean, default: false },
});
const list = ref(null);
const rowsBelow = useRowsBelow(list);
const emit = defineEmits(["select", "hover"]);

let hovered = null;

// A list that scrolls under a still pointer also fires pointer events, and nobody asked for those.
function onPointerMove(event, id) {
	const moved = event.movementX || event.movementY;
	if (event.pointerType === "touch" || !moved || id === hovered) return;
	hovered = id;
	emit("hover", id);
}

function stopHover() {
	if (hovered == null) return;
	hovered = null;
	emit("hover", null);
}
onBeforeUnmount(stopHover);
</script>

<template>
	<div
		ref="list"
		class="relative overflow-y-auto overscroll-contain p-1.5"
		:class="
			rowsBelow &&
			'[mask-image:linear-gradient(to_bottom,black_calc(100%-2.75rem),transparent_calc(100%-0.75rem))]'
		"
		@keydown="moveRowFocus"
		@pointerleave="stopHover"
	>
		<button
			v-for="issue in issues"
			:key="issue.id"
			data-spot
			:data-spot-id="issue.id"
			class="flex min-h-9 w-full items-center gap-2.5 rounded-4 px-2.5 py-1.5 text-left hover:bg-surface-gray-2 active:bg-surface-gray-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-outline-gray-3 touch:min-h-11"
			@click="emit('select', issue.id)"
			@pointermove="onPointerMove($event, issue.id)"
		>
			<span
				class="size-2 shrink-0 rounded-full"
				:class="issue.severity === 'blocks' ? 'bg-surface-red-6' : 'bg-surface-amber-7'"
				aria-hidden="true"
			/>
			<span v-if="issue.severity === 'blocks'" class="sr-only">Blocks publishing:</span>
			<span
				class="min-w-0 flex-1 text-base leading-5 text-ink-gray-8 [overflow-wrap:anywhere]"
			>
				{{ issue.title }}
			</span>
			<template v-if="issue.fixable && !readOnly">
				<span
					class="lucide-wand-sparkles size-3.5 shrink-0 text-ink-gray-5"
					aria-hidden="true"
				/>
				<span class="sr-only">Auto-fix fixes this.</span>
			</template>
			<span
				class="min-w-16 shrink-0 whitespace-nowrap text-right text-sm tabular-nums text-ink-gray-5"
			>
				{{ issueLocation(issue) }}
			</span>
		</button>
	</div>
</template>
