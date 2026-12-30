<script setup>
import { Skeleton } from "frappe-ui";
</script>

<template>
	<div class="space-y-5" aria-busy="true">
		<Skeleton class="h-8 w-1/2 rounded-4" />
		<div class="space-y-3">
			<Skeleton
				v-for="i in 7"
				:key="i"
				class="h-4 rounded-4"
				:class="i % 4 ? 'w-full' : 'w-2/3'"
			/>
		</div>
	</div>
</template>
