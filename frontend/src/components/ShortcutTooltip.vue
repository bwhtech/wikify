<script setup>
import { KeyboardShortcut, Tooltip } from "frappe-ui";

defineProps({
	text: { type: String, required: true },
	combo: { type: String, required: true },
	side: { type: String, default: "top" },
});
</script>

<template>
	<Tooltip :side="side">
		<slot />
		<template #content>
			<span class="flex items-center gap-1.5">
				{{ text }}
				<KeyboardShortcut :combo="combo" class="!text-xs !text-ink-gray-4" />
			</span>
		</template>
	</Tooltip>
</template>
