<script setup>
import { computed } from "vue";
import { Button, Dialog, toast, useCall } from "frappe-ui";
import { errorText, plural } from "@/utils/format";
import { send } from "@/utils/send";

const props = defineProps({
	importName: { type: String, required: true },
	summary: { type: Object, required: true },
});
const emit = defineEmits(["settled"]);
const open = defineModel("open", { type: Boolean, required: true });

const blocking = computed(() => props.summary.blocks.length);
const title = computed(() =>
	blocking.value
		? `Publish with ${plural(blocking.value, "spot")} still blocking?`
		: "Publish the wiki?"
);

const facts = computed(() => [
	{ label: "Wiki space", value: props.summary.space_name, note: `/${props.summary.route}` },
	{ label: "Who can read it", value: readers(props.summary.readers) },
	{ label: "Pages", value: props.summary.pages },
	{ label: "Open spots", value: openSpots(props.summary.open, blocking.value) },
]);

function readers({ audience, roles }) {
	if (audience === "public") return "Anyone with the link, no login needed";
	if (audience === "logged_in") return "Everyone who can log in to this site";
	if (!roles.length) return "Only site admins and Wiki managers";
	const anyRole = new Intl.ListFormat("en", { type: "disjunction" }).format(roles);
	return `Site admins, Wiki managers, and people with the role ${anyRole}`;
}

function openSpots(count, blocks) {
	return count ? `${count} (${blocks || "none"} blocking)` : "None";
}

const publishCall = useCall({
	url: "/api/v2/method/wikify.api.imports.publish",
	method: "POST",
	immediate: false,
});

function cancel() {
	if (!publishCall.loading) open.value = false;
}

async function publish() {
	await send(publishCall, {
		import_name: props.importName,
		accepted_blocks: props.summary.blocks,
	});
	open.value = false;
	emit("settled");
	if (publishCall.error) {
		toast.error(errorText(publishCall.error, "Could not publish the wiki"));
		return;
	}
	const wikiUrl = `/${props.summary.route}`;
	toast.success("Wiki published", {
		action: { label: "Open wiki", onClick: () => window.open(wikiUrl, "_blank", "noopener") },
	});
}
</script>

<template>
	<Dialog
		:open="open"
		:title="title"
		:icon="blocking ? 'lucide-triangle-alert' : undefined"
		theme="red"
		size="md"
		@update:open="cancel"
	>
		<div class="space-y-4">
			<p v-if="blocking" class="text-p-base text-ink-gray-7">
				Blocking spots render broken or lose content on the wiki. Readers will see them as
				they are.
			</p>
			<dl class="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-2 text-p-base">
				<template v-for="fact in facts" :key="fact.label">
					<dt class="text-ink-gray-5">{{ fact.label }}</dt>
					<dd class="break-words text-ink-gray-8">
						{{ fact.value }}
						<span v-if="fact.note" class="block text-p-sm text-ink-gray-5">{{
							fact.note
						}}</span>
					</dd>
				</template>
			</dl>
			<p class="text-p-base text-ink-gray-7">
				After publishing, edits happen in the Wiki app.
			</p>
		</div>
		<template #actions>
			<div class="flex flex-row-reverse gap-2">
				<Button
					variant="solid"
					:theme="blocking ? 'red' : 'gray'"
					:label="blocking ? 'Publish anyway' : 'Publish'"
					:loading="publishCall.loading"
					@click="publish"
				/>
				<Button
					variant="outline"
					label="Cancel"
					:disabled="publishCall.loading"
					@click="cancel"
				/>
			</div>
		</template>
	</Dialog>
</template>
