<script setup>
const emit = defineEmits(["move", "dock"]);

const STEP = 24;
const FAST_STEP = 120;
const DIRECTIONS = {
	ArrowLeft: [-1, 0],
	ArrowRight: [1, 0],
	ArrowUp: [0, -1],
	ArrowDown: [0, 1],
};

function onKeydown(event) {
	if (event.metaKey || event.ctrlKey || event.altKey) return;
	const direction = DIRECTIONS[event.key];
	if (!direction && event.key !== "Home") return;
	event.preventDefault();
	if (!direction) return emit("dock");
	const step = event.shiftKey ? FAST_STEP : STEP;
	emit("move", direction[0] * step, direction[1] * step);
}
</script>

<template>
	<button
		type="button"
		data-drag-grip
		class="grid h-7 w-5 shrink-0 cursor-grab place-items-center rounded-2 text-ink-gray-4 focus-visible:text-ink-gray-7 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
		aria-label="Move the tray. The arrow keys move it. Home docks it."
		title="Drag or use the arrow keys to move. Double-click or press Home to dock."
		@keydown="onKeydown"
	>
		<span class="lucide-grip-vertical size-4" aria-hidden="true" />
	</button>
</template>
