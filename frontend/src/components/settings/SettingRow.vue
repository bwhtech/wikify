<script setup>
import InfoTip from "@/components/settings/InfoTip.vue";

defineProps({
	title: { type: String, required: true },
	info: { type: String, default: "" },
	// The control's id, so clicking the title focuses it.
	labelFor: { type: String, default: undefined },
});
</script>

<!-- frappe-ui's SettingsRow, with the description moved into an info tip beside the title. -->
<template>
	<div class="flex min-h-12 items-center gap-3 py-2 sm:gap-6">
		<div class="flex min-w-0 flex-1 items-center gap-1">
			<component
				:is="labelFor ? 'label' : 'span'"
				:for="labelFor"
				class="truncate text-base-medium text-ink-gray-8 max-sm:whitespace-normal"
			>
				{{ title }}
			</component>
			<InfoTip v-if="info" :text="info" :label="title" />
		</div>
		<div class="flex shrink-0 items-center justify-end gap-2">
			<slot />
		</div>
	</div>
</template>
