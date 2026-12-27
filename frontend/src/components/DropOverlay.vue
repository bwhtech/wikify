<script setup>
defineProps({
	show: { type: Boolean, required: true },
	label: { type: String, required: true },
});
</script>

<template>
	<Transition
		enter-active-class="transition-opacity duration-150 ease-out-strong"
		enter-from-class="opacity-0"
		leave-active-class="transition-opacity duration-100 ease-out-strong"
		leave-to-class="opacity-0"
	>
		<!-- Without pointer-events-none the overlay itself ends the drag over the target. -->
		<div v-if="show" class="pointer-events-none z-10">
			<!-- In a box too low for two lines, the label wraps to the side of the icon. -->
			<div
				class="flex size-full flex-col flex-wrap content-center items-center justify-center gap-2 rounded-lg border-2 border-dashed border-outline-gray-4 bg-surface-gray-1"
			>
				<span class="lucide-upload size-6 text-ink-gray-6" aria-hidden="true" />
				<p class="text-base-medium text-ink-gray-8">{{ label }}</p>
			</div>
		</div>
	</Transition>
</template>
