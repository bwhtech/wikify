<script setup>
import { nextTick, ref, watch } from "vue";
import { Button, TextInput } from "frappe-ui";
import { isPageNumber } from "@/utils/pdfLayout";

const props = defineProps({
	current: { type: Number, required: true },
	count: { type: Number, required: true },
});
const emit = defineEmits(["jump"]);

const box = ref(null);
const typing = ref(false);
const typed = ref("");
const invalid = ref(false);
watch(typed, () => (invalid.value = false));

async function open() {
	typed.value = String(props.current);
	invalid.value = false;
	typing.value = true;
	await nextTick();
	box.value.querySelector("input").select();
}

async function close() {
	typing.value = false;
	await nextTick();
	box.value?.querySelector("button")?.focus({ preventScroll: true });
}

function jump() {
	invalid.value = !isPageNumber(typed.value, props.count);
	if (invalid.value) return;
	emit("jump", Number(typed.value));
	close();
}
</script>

<template>
	<div ref="box" class="relative">
		<TextInput
			v-if="typing"
			v-model="typed"
			class="w-16 touch:[&_input]:h-10"
			:class="{ 'rounded-4 ring-1 ring-outline-red-3': invalid }"
			size="sm"
			inputmode="numeric"
			aria-label="Go to page"
			:aria-invalid="invalid || undefined"
			:aria-describedby="invalid ? 'pdf-jump-error' : undefined"
			@keydown.enter.prevent="jump"
			@keydown.esc.stop="close"
			@blur="typing = false"
		/>
		<Button
			v-else
			variant="ghost"
			size="sm"
			class="min-w-16 tabular-nums touch:h-10"
			:label="`${current} of ${count}`"
			@click="open"
		/>
		<p
			v-if="typing && invalid"
			id="pdf-jump-error"
			role="alert"
			class="absolute left-1/2 top-full z-20 mt-1.5 -translate-x-1/2 whitespace-nowrap rounded-4 border border-outline-gray-2 bg-surface-elevation-2 px-2 py-1.5 text-sm text-ink-red-6 shadow-md"
		>
			Enter a page from 1 to {{ count }}.
		</p>
	</div>
</template>
