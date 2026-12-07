<script setup>
import { ref } from "vue";
import { Popover } from "frappe-ui";

defineProps({
	// What the setting does, in one or two short sentences.
	text: { type: String, required: true },
	// The setting's name, for the button's accessible name.
	label: { type: String, required: true },
});

// Hover shows the tip. A click pins it open, a second click or Escape closes it.
const open = ref(false);
const pinned = ref(false);
// The trigger's click closes a tip that hover just opened; a press pins it instead.
let pressed = false;

function onOpenChange(value) {
	const press = pressed;
	pressed = false;
	if (value) {
		open.value = true;
		pinned.value = press;
		return;
	}
	if (press && !pinned.value) {
		pinned.value = true;
		return;
	}
	pinned.value = false;
	open.value = false;
}

function onPointerEnter(event) {
	if (event.pointerType === "mouse") open.value = true;
}

function onPointerLeave(event) {
	if (event.pointerType === "mouse" && !pinned.value) open.value = false;
}
</script>

<template>
	<Popover :open="open" side="top" :offset="6" @update:open="onOpenChange">
		<template #trigger>
			<button
				type="button"
				class="grid size-5 shrink-0 place-items-center rounded-full text-ink-gray-4 hover:text-ink-gray-7 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
				:aria-label="`About ${label}`"
				@pointerdown="pressed = true"
				@pointerenter="onPointerEnter"
				@pointerleave="onPointerLeave"
			>
				<span class="lucide-info size-3.5" aria-hidden="true" />
			</button>
		</template>
		<p class="max-w-64 px-2.5 py-2 text-p-sm text-ink-gray-7">{{ text }}</p>
	</Popover>
</template>
