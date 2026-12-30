<script setup>
import { nextTick, onMounted, ref } from "vue";
import { Button, Textarea, useCall } from "frappe-ui";
import { submitCall } from "@/components/review/calls";

const props = defineProps({
	importName: { type: String, required: true },
	issue: { type: Object, required: true },
});
const emit = defineEmits(["close"]);

const message = ref(`Fix this spot: ${props.issue.title}. ${props.issue.reason}`);
const box = ref(null);
const field = ref(null);

const askCall = useCall({
	url: "/api/v2/method/wikify.api.assistant.ask_about_spot",
	method: "POST",
	immediate: false,
});

async function send() {
	if (askCall.loading || !message.value.trim()) return;
	const started = await submitCall(askCall, {
		import_name: props.importName,
		issue_id: props.issue.id,
		message: message.value,
	});
	if (!started) return;
	window.flow.open({ session: started.session });
	emit("close");
}

function onEnter(event) {
	// Enter also confirms a word in Japanese, Chinese and Korean keyboards.
	if (event.isComposing) return;
	event.preventDefault();
	send();
}

onMounted(async () => {
	await nextTick();
	const el = field.value.inputElement;
	el.focus();
	el.setSelectionRange(el.value.length, el.value.length);
	box.value.scrollIntoView({ block: "nearest" });
});

defineExpose({ send });
</script>

<template>
	<div ref="box" class="flex flex-1 flex-col gap-2" @keydown.esc.stop.prevent="emit('close')">
		<Textarea
			ref="field"
			v-model="message"
			label="Ask assistant"
			class="touch:[&_textarea]:!text-[16px] [&_textarea]:max-h-40 [&_textarea]:resize-none [&_textarea]:[field-sizing:content]"
			:rows="3"
			maxlength="2000"
			@keydown.enter.exact="onEnter"
		/>
		<div class="mt-auto flex justify-end gap-2">
			<Button variant="subtle" class="touch:h-10" label="Cancel" @click="emit('close')" />
			<Button
				variant="solid"
				class="touch:h-10"
				label="Send"
				:disabled="!message.trim()"
				:loading="askCall.loading"
				@click="send"
			/>
		</div>
	</div>
</template>
