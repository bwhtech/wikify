<script setup>
import { Skeleton } from "frappe-ui";
</script>

<template>
	<div class="space-y-5" aria-busy="true">
		<div class="space-y-2">
			<div class="flex h-7 items-center">
				<Skeleton class="h-3.5 w-16 rounded-4" />
			</div>
			<Skeleton class="h-7 w-1/2 rounded-4" />
			<Skeleton class="h-6 w-20 rounded-4" />
		</div>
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
