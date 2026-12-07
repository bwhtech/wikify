<script setup>
import { PageHeader } from "frappe-ui";
import { useIsMobile } from "@/composables/useMediaQuery";

const isMobile = useIsMobile();
</script>

<template>
	<PageHeader>
		<template v-if="isMobile">
			<slot />
			<slot name="actions" />
		</template>
		<div v-else class="flex w-full items-center gap-3">
			<div class="flex min-w-0 flex-1 items-center">
				<slot />
			</div>
			<div class="flex shrink-0 items-center justify-end gap-2">
				<slot name="actions" />
			</div>
		</div>
	</PageHeader>
</template>
